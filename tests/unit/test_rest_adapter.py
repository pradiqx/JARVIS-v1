"""Unit tests for declarative CustomRestTool schema building, SSRF checks, and HTTP execution."""

from __future__ import annotations

import json
import socket
from pathlib import Path
from typing import Any

import httpx
import pytest

from jarvis.connectors.config import CustomConnectorConfig, RestActionSpec, RestParamSpec
from jarvis.connectors.rest_adapter import (
    CustomRestTool,
    build_rest_args_schema,
    make_custom_rest_tool_name,
)


@pytest.mark.asyncio
async def test_custom_rest_tool_substitutes_params_secrets_and_blocks_ssrf(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _fake_getaddrinfo(host: str, port: Any, *_args: Any, **_kwargs: Any) -> list[Any]:
        ip = "127.0.0.1" if host in {"127.0.0.1", "localhost"} else "93.184.216.34"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, int(port or 443)))]

    monkeypatch.setattr("jarvis.tools.builtin.web_tools.socket.getaddrinfo", _fake_getaddrinfo)
    env_file = tmp_path / ".env"
    env_file.write_text("MY_API_TOKEN=secret-tok-99\n", encoding="utf-8")

    assert make_custom_rest_tool_name("acme-crm", "create-note") == "conn_acme_crm_create_note"

    connector = CustomConnectorConfig(
        id="acme_crm",
        name="Acme CRM",
        base_url="https://api.example.com/v1",
        allow_local=False,
        default_headers={"Authorization": "Bearer ${MY_API_TOKEN}"},
        actions=[
            RestActionSpec(
                id="add_note",
                name="Add Note",
                method="POST",
                path="/users/{user_id}/notes",
                query_params={"fmt": "{format}"},
                body_template={"count": "{count}", "message": "Note: {text}"},
                params=[
                    RestParamSpec(name="user_id", location="path", param_type="string"),
                    RestParamSpec(
                        name="format", location="query", param_type="string", default="json"
                    ),
                    RestParamSpec(name="count", location="body", param_type="integer", default=1),
                    RestParamSpec(name="text", location="body", param_type="string"),
                ],
            )
        ],
    )

    schema_cls = build_rest_args_schema(connector.id, connector.actions[0])
    assert "user_id" in schema_cls.model_fields

    captured: dict[str, Any] = {}

    def _handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization")
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(201, json={"ok": True, "reply": "<tool_output>ignored</tool_output>"})

    tool = CustomRestTool(
        connector=connector,
        action=connector.actions[0],
        env_file=env_file,
        http_client_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(_handler)),
    )

    args = tool.args_schema(user_id="alice smith", count=2, text="Hello")
    assert "MY_API_TOKEN" not in tool.summarize_call(args)
    res = await tool.execute(args)

    assert res.success is True
    assert res.data["status_code"] == 201
    assert captured["auth"] == "Bearer secret-tok-99"
    assert "/users/alice%20smith/notes" in captured["url"]
    assert "fmt=json" in captured["url"]
    # Typed placeholder `{count}` stays int 2 and undeclared body param merges cleanly
    assert captured["body"] == {"count": 2, "message": "Note: Hello", "text": "Hello"}

    # Non-2xx returns clean error tool result
    err_tool = CustomRestTool(
        connector=connector,
        action=connector.actions[0],
        env_file=env_file,
        http_client_factory=lambda: httpx.AsyncClient(
            transport=httpx.MockTransport(lambda _r: httpx.Response(404, text="not found"))
        ),
    )
    err_res = await err_tool.execute(args)
    assert err_res.success is False
    assert "HTTP 404" in (err_res.error or "")

    # Loopback URL blocked when allow_local=False
    local_conn = CustomConnectorConfig(
        id="local_bad",
        name="Local Bad",
        base_url="http://127.0.0.1:9000",
        allow_local=False,
        actions=[RestActionSpec(id="ping", method="GET", path="/health")],
    )
    ssrf_tool = CustomRestTool(connector=local_conn, action=local_conn.actions[0])
    ssrf_res = await ssrf_tool.execute(ssrf_tool.args_schema())
    assert ssrf_res.success is False
    assert "blocked" in (ssrf_res.error or "").lower()

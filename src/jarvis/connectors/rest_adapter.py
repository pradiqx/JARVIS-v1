"""Custom REST / Webhook declarative tool generator with SSRF & DPAPI guards."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import quote, urljoin

import httpx
import structlog
from pydantic import BaseModel, Field, create_model

from jarvis.connectors.config import CustomConnectorConfig, RestActionSpec, slugify_connector_id
from jarvis.mcp_client.config import expand_env_placeholders, load_env_lookup
from jarvis.tools.base import BaseTool, ToolResult
from jarvis.tools.builtin.web_tools import (
    sanitize_bounded_text as sanitize_untrusted_text,
)
from jarvis.tools.builtin.web_tools import (
    verify_http_url_safety,
)

logger = structlog.get_logger(__name__)

_PY_TYPE_MAP: dict[str, type[Any]] = {
    "string": str,
    "integer": int,
    "number": float,
    "boolean": bool,
}
_RUNTIME_VAR_RE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")


def make_custom_rest_tool_name(connector_id: str, action_id: str) -> str:
    """Build deterministic JARVIS tool name `conn_<connector>_<action>`."""
    c_slug = slugify_connector_id(connector_id).replace("-", "_")
    a_slug = slugify_connector_id(action_id).replace("-", "_")
    return f"conn_{c_slug}_{a_slug}"[:60]


def build_rest_args_schema(
    connector_id: str,
    action: RestActionSpec,
) -> type[BaseModel]:
    """Build a strict Pydantic args_schema dynamically from RestParamSpec definitions."""
    fields: dict[str, Any] = {}
    for p in action.params:
        py_t = _PY_TYPE_MAP.get(p.param_type, str)
        if p.required and p.default is None:
            fields[p.name] = (py_t, Field(..., description=p.description or p.name))
        else:
            default_val = p.default
            annotation = py_t | None if default_val is None else py_t
            fields[p.name] = (
                annotation,
                Field(default=default_val, description=p.description or p.name),
            )
    model_name = f"RestArgs_{slugify_connector_id(connector_id)}_{slugify_connector_id(action.id)}"
    return create_model(model_name, **fields)


def _substitute_runtime_str(
    template: str,
    runtime_values: dict[str, Any],
    *,
    url_encode: bool = False,
) -> str:
    def _repl(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in runtime_values:
            raise ValueError(f"Missing runtime parameter '{key}'.")
        raw = str(runtime_values[key])
        return quote(raw, safe="") if url_encode else raw

    return _RUNTIME_VAR_RE.sub(_repl, template)


def _resolve_value(
    value: Any,
    lookup: dict[str, str],
    runtime_values: dict[str, Any],
) -> Any:
    if isinstance(value, str):
        # Single placeholder preserves typed JSON values inside body templates.
        full_match = _RUNTIME_VAR_RE.fullmatch(value.strip())
        if full_match:
            key = full_match.group(1)
            if key in runtime_values:
                return runtime_values[key]
        expanded = expand_env_placeholders(value, lookup)
        return _substitute_runtime_str(expanded, runtime_values, url_encode=False)
    if isinstance(value, dict):
        return {
            _resolve_value(k, lookup, runtime_values): _resolve_value(v, lookup, runtime_values)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_resolve_value(item, lookup, runtime_values) for item in value]
    return value


def _sanitize_payload(value: Any, *, depth: int = 0) -> Any:
    if depth > 6:
        return "[truncated]"
    if isinstance(value, str):
        return sanitize_untrusted_text(value, max_len=2000)
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for idx, (k, v) in enumerate(value.items()):
            if idx >= 60:
                out["_truncated"] = True
                break
            out[sanitize_untrusted_text(str(k), max_len=120)] = _sanitize_payload(
                v, depth=depth + 1
            )
        return out
    if isinstance(value, list):
        items = [_sanitize_payload(item, depth=depth + 1) for item in value[:50]]
        return items
    return value


class CustomRestTool(BaseTool):
    """Dynamic `BaseTool` wrapper around a declarative `RestActionSpec`."""

    untrusted_external_output = True

    def __init__(
        self,
        *,
        connector: CustomConnectorConfig,
        action: RestActionSpec,
        env_file: Path | None = None,
        dpapi_path: Path | None = None,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
    ) -> None:
        self._connector = connector
        self._action = action
        self._env_file = env_file
        self._dpapi_path = dpapi_path
        self._http_client_factory = http_client_factory

        self.name = make_custom_rest_tool_name(connector.id, action.id)
        tier = connector.risk_tier or action.effective_risk_tier
        self.risk_tier = tier
        desc_parts = [
            f"[{connector.name} REST {action.method}]",
            action.description or action.name,
            f"(Tier {tier.value})",
        ]
        self.description = " ".join(part for part in desc_parts if part)
        self.args_schema = build_rest_args_schema(connector.id, action)

    def summarize_call(self, args: BaseModel) -> str:
        safe_keys = sorted(args.model_dump().keys())
        return (
            f"{self.name}({self._action.method} {self._connector.base_url}{self._action.path}, "
            f"params={safe_keys})"
        )

    async def execute(self, args: BaseModel) -> ToolResult:
        try:
            lookup = load_env_lookup(self._env_file, dpapi_path=self._dpapi_path)
            raw_args = args.model_dump(exclude_none=True)

            # Separate values by param location while keeping all args for templates.
            all_runtime: dict[str, Any] = dict(raw_args)
            query_extra: dict[str, Any] = {}
            header_extra: dict[str, str] = {}
            body_extra: dict[str, Any] = {}

            declared_locations = {p.name: p.location for p in self._action.params}
            for k, v in raw_args.items():
                loc = declared_locations.get(k, "body")
                if loc == "query":
                    query_extra[k] = v
                elif loc == "header":
                    header_extra[k] = str(v)
                elif loc == "body":
                    body_extra[k] = v

            base_expanded = expand_env_placeholders(self._connector.base_url, lookup).rstrip("/")
            path_expanded = expand_env_placeholders(self._action.path, lookup)
            path_rendered = _substitute_runtime_str(path_expanded, all_runtime, url_encode=True)

            if not path_rendered or path_rendered == "/":
                full_url = base_expanded if not path_rendered else f"{base_expanded}/"
            elif path_rendered.startswith("/"):
                full_url = f"{base_expanded}{path_rendered}"
            else:
                full_url = urljoin(f"{base_expanded}/", path_rendered)

            url_err = await verify_http_url_safety(
                full_url, allow_local=self._connector.allow_local
            )
            if url_err is not None:
                return ToolResult(success=False, error=url_err)

            headers: dict[str, str] = {}
            for k, v in self._connector.default_headers.items():
                headers[str(k)] = _resolve_value(v, lookup, all_runtime)
            for k, v in self._action.headers.items():
                headers[str(k)] = _resolve_value(v, lookup, all_runtime)
            headers.update(header_extra)

            query_params: dict[str, Any] = {}
            for k, v in self._action.query_params.items():
                query_params[str(k)] = _resolve_value(v, lookup, all_runtime)
            query_params.update(query_extra)

            json_body: Any = None
            text_body: str | None = None
            if self._action.method in {"POST", "PUT", "PATCH", "DELETE"}:
                if self._action.body_template is not None:
                    resolved_body = _resolve_value(self._action.body_template, lookup, all_runtime)
                    if isinstance(resolved_body, dict):
                        json_body = {
                            **resolved_body,
                            **{k: v for k, v in body_extra.items() if k not in resolved_body},
                        }
                    elif isinstance(resolved_body, str):
                        text_body = resolved_body
                    else:
                        json_body = resolved_body
                elif body_extra:
                    json_body = body_extra

            factory = self._http_client_factory or (
                lambda: httpx.AsyncClient(
                    timeout=self._action.timeout_seconds,
                    follow_redirects=False,
                )
            )
            async with factory() as client:
                resp = await client.request(
                    self._action.method,
                    full_url,
                    headers=headers or None,
                    params=query_params or None,
                    json=json_body,
                    content=text_body,
                )

            content_type = resp.headers.get("content-type", "").lower()
            parsed_body: Any
            if "json" in content_type:
                try:
                    parsed_body = _sanitize_payload(resp.json())
                except Exception:
                    parsed_body = sanitize_untrusted_text(resp.text, max_len=6000)
            else:
                text = resp.text.strip()
                if text.startswith("{") or text.startswith("["):
                    try:
                        parsed_body = _sanitize_payload(json.loads(text))
                    except Exception:
                        parsed_body = sanitize_untrusted_text(text, max_len=6000)
                else:
                    parsed_body = sanitize_untrusted_text(text, max_len=6000)

            ok = 200 <= resp.status_code < 400
            if not ok:
                return ToolResult(
                    success=False,
                    error=f"HTTP {resp.status_code} from '{self._connector.name}'",
                    data={"status_code": resp.status_code, "response": parsed_body},
                )
            return ToolResult(
                success=True,
                data={
                    "connector": self._connector.id,
                    "action": self._action.id,
                    "status_code": resp.status_code,
                    "response": parsed_body,
                },
            )
        except Exception as exc:
            return ToolResult(success=False, error=str(exc))


__all__ = [
    "CustomRestTool",
    "build_rest_args_schema",
    "make_custom_rest_tool_name",
]

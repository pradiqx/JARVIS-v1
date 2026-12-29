"""Tools, plugins, MCP servers, app gallery, and REST connector CLI handlers."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from jarvis.cli.formatters import render_kv, render_table
from jarvis.cli.handlers._base import DispatcherMixinBase
from jarvis.cli.prompts import parse_key_value_pairs, prompt_tool_args


class ExtensionsHandlersMixin(DispatcherMixinBase):
    """Handles `tool`, `plugins`, `mcp`, `gallery`, and `rest` command groups."""

    async def _cmd_tool(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        if act == "list":
            res = await self._client.get_tools(q=ns.q)
            tools = list(res.get("tools") or [])
            self._emit(
                ns,
                res,
                lambda _d: render_table(
                    ["Tool", "Tier", "Category", "Description"],
                    [
                        [
                            t.get("name"),
                            t.get("effective_tier"),
                            t.get("category"),
                            t.get("description"),
                        ]
                        for t in tools
                    ],
                    title=f"REGISTERED TOOLS ({len(tools)})",
                ),
            )
            return
        if act == "info":
            spec = await self._find_tool_spec(ns.tool_name)
            schema = dict(spec.get("schema") or spec.get("parameters") or {})
            props = dict(schema.get("properties") or {})
            req = set(schema.get("required") or [])

            def _fmt_info(d: dict[str, Any]) -> str:
                head = render_kv(
                    [
                        ("Name", d.get("name")),
                        ("Category", d.get("category")),
                        ("Default Tier", d.get("default_tier")),
                        ("Effective Tier", d.get("effective_tier")),
                        ("Description", d.get("description")),
                    ],
                    title=f"TOOL INFO: {d.get('name')}",
                )
                if not props:
                    return f"{head}\nParameters: (none)"
                tbl = render_table(
                    ["Param", "Type", "Required", "Default", "Description"],
                    [
                        [
                            k,
                            v.get("type", "string"),
                            "yes" if k in req else "no",
                            v.get("default", ""),
                            v.get("description", ""),
                        ]
                        for k, v in props.items()
                        if isinstance(v, dict)
                    ],
                    title="PARAMETERS",
                )
                return f"{head}\n\n{tbl}"

            self._emit(ns, spec, _fmt_info)
            return
        if act == "run":
            spec = await self._find_tool_spec(ns.tool_name)
            schema = dict(spec.get("schema") or spec.get("parameters") or {})
            props = dict(schema.get("properties") or {})
            req_fields = list(schema.get("required") or [])
            if ns.args_json:
                loaded = json.loads(ns.args_json)
                if not isinstance(loaded, dict):
                    raise ValueError("--args-json must be a JSON object.")
                args_dict = loaded
            elif ns.kv_args:
                args_dict = parse_key_value_pairs(ns.kv_args, properties=props)
            elif props and (req_fields or (sys.stdin is not None and sys.stdin.isatty())):
                args_dict = prompt_tool_args(spec, input_fn=self._input_fn, printer=self._printer)
            else:
                args_dict = {}

            res = await self._client.execute_tool(ns.tool_name, args_dict)
            self._emit(
                ns,
                res,
                lambda d: render_kv(
                    [("Tool", d.get("tool_name")), ("Response", d.get("response"))],
                    title="TOOL EXECUTION",
                ),
            )

    async def _find_tool_spec(self, tool_name: str) -> dict[str, Any]:
        res = await self._client.get_tools(q=tool_name)
        tools = list(res.get("tools") or [])
        exact = next(
            (t for t in tools if str(t.get("name", "")).lower() == tool_name.lower()), None
        )
        if exact is None:
            raise KeyError(f"Tool '{tool_name}' not found.")
        return exact

    async def _cmd_plugins(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        if act == "list":
            res = await self._client.get_plugins()
            rows = list(res.get("plugins") or [])
            self._emit(
                ns,
                res,
                lambda _d: render_table(
                    ["ID", "Version", "Status", "Tier", "Tools", "Error"],
                    [
                        [
                            p.get("id"),
                            p.get("version"),
                            p.get("status"),
                            p.get("effective_tier"),
                            ", ".join(
                                str(t.get("name") if isinstance(t, dict) else t)
                                for t in (p.get("tools") or [])
                            ),
                            p.get("error", ""),
                        ]
                        for p in rows
                    ],
                    title="LOCAL PLUGINS",
                ),
            )
            return
        if act in {"enable", "disable", "reload"}:
            res = await self._client.plugin_action(act, getattr(ns, "plugin_id", ""))
        else:
            res = await self._client.plugin_action("tier", ns.plugin_id, tier=ns.tier)
        self._emit(ns, res, lambda d: render_kv(list(d.items()), title=f"PLUGIN {act.upper()}"))

    async def _cmd_mcp(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        if act == "list":
            res = await self._client.get_mcp()
            srvs = list(res.get("servers") or [])
            self._emit(
                ns,
                res,
                lambda _d: render_table(
                    ["ID", "Transport", "Status", "Tier", "Tools", "Target", "Error"],
                    [
                        [
                            s.get("id"),
                            s.get("transport"),
                            s.get("status"),
                            s.get("risk_tier"),
                            s.get("tool_count"),
                            s.get("target"),
                            s.get("error", ""),
                        ]
                        for s in srvs
                    ],
                    title="MCP SERVERS",
                ),
            )
            return
        if act in {"add", "add-stdio", "add-http"}:
            if act == "add-stdio":
                cfg: dict[str, Any] = {
                    "id": ns.server_id,
                    "transport": "stdio",
                    "command": ns.command,
                    "args": list(ns.extra_args),
                    "enabled": True,
                }
            elif act == "add-http":
                cfg = {
                    "id": ns.server_id,
                    "transport": "streamable-http",
                    "url": ns.url,
                    "enabled": True,
                }
            else:
                tr = "stdio" if ns.transport == "stdio" else "streamable-http"
                cfg = {"id": ns.server_id, "transport": tr, "enabled": True}
                if tr == "stdio":
                    cfg["command"] = ns.target
                    cfg["args"] = list(ns.extra_args)
                else:
                    cfg["url"] = ns.target
            res = await self._client.save_mcp(cfg)
            self._emit(ns, res, lambda d: render_kv(list(d.items()), title="MCP SERVER ADDED"))
            return
        if act == "reload":
            srvs = list((await self._client.get_mcp()).get("servers") or [])
            results = [
                await self._client.mcp_action(str(s.get("id")), "reconnect") for s in srvs
            ]
            res = {"reloaded": len(results), "results": results}
            self._emit(ns, res, lambda d: f"Reconnected {d['reloaded']} MCP server(s).")
            return
        if act == "remove":
            res = await self._client.mcp_action(ns.server_id, "delete")
        elif act == "tier":
            res = await self._client.mcp_action(ns.server_id, "tier", tier=ns.tier)
        else:
            res = await self._client.mcp_action(ns.server_id, act)
        self._emit(ns, res, lambda d: render_kv(list(d.items()), title=f"MCP {act.upper()}"))

    async def _cmd_gallery(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        if act == "list":
            res = await self._client.get_extensions()
            rows = list(res.get("gallery") or [])
            self._emit(
                ns,
                {"gallery": rows},
                lambda _d: render_table(
                    ["ID", "Kind", "Enabled", "Configured", "Tools", "Name"],
                    [
                        [
                            g.get("id"),
                            g.get("kind"),
                            g.get("enabled"),
                            g.get("configured"),
                            g.get("tool_count"),
                            g.get("name"),
                        ]
                        for g in rows
                    ],
                    title="APP CONNECTOR GALLERY",
                ),
            )
            return
        if act in {"enable", "disable"}:
            res = await self._client.gallery_action(ns.preset_id, "toggle", enabled=act == "enable")
        else:
            res = await self._client.gallery_action(ns.preset_id, "install_mcp")
        self._emit(ns, res, lambda d: render_kv(list(d.items()), title=f"GALLERY {act.upper()}"))

    async def _cmd_rest(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        if act == "list":
            res = await self._client.get_extensions()
            rows = list(res.get("rest_connectors") or [])
            self._emit(
                ns,
                {"rest_connectors": rows},
                lambda _d: render_table(
                    ["ID", "Status", "Base URL", "Tools", "Error"],
                    [
                        [
                            r.get("id"),
                            r.get("status"),
                            r.get("base_url"),
                            r.get("tools"),
                            r.get("error", ""),
                        ]
                        for r in rows
                    ],
                    title="CUSTOM REST CONNECTORS",
                ),
            )
            return
        if act == "add":
            if ns.json_file:
                cfg_path = Path(ns.json_file)
                raw_cfg = json.loads(await asyncio.to_thread(cfg_path.read_text, encoding="utf-8"))
            else:
                if not ns.connector_id or not ns.base_url:
                    raise ValueError("Provide `--json-file` or `--id` + `--base-url`.")
                raw_cfg = {
                    "id": ns.connector_id,
                    "name": ns.name or ns.connector_id,
                    "base_url": ns.base_url,
                    "enabled": True,
                    "actions": [
                        {
                            "name": ns.action_name,
                            "description": f"{ns.method} {ns.endpoint}",
                            "method": ns.method,
                            "path": ns.endpoint,
                        }
                    ],
                }
            res = await self._client.save_rest_connector(raw_cfg)
            self._emit(ns, res, lambda d: render_kv(list(d.items()), title="REST CONNECTOR SAVED"))
            return
        if act == "toggle":
            en = ns.state in {"on", "enable", "true"}
            res = await self._client.rest_connector_action(ns.connector_id, enabled=en)
            self._emit(
                ns, res, lambda d: render_kv(list(d.items()), title="REST CONNECTOR TOGGLED")
            )
            return
        res = await self._client.rest_connector_action(ns.connector_id, delete=True)
        self._emit(ns, res, lambda d: render_kv(list(d.items()), title="REST CONNECTOR REMOVED"))

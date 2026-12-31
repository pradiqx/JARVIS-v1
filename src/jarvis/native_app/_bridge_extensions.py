"""Tools, Gallery, Plugins, MCP Servers, and Custom REST slots for NativeBridge."""

from __future__ import annotations

import json
import shlex
from typing import TYPE_CHECKING, Any

from PySide6 import QtCore

from jarvis.connectors.config import CustomConnectorConfig, RestActionSpec, slugify_connector_id
from jarvis.mcp_client.config import MCPServerConfig
from jarvis.native_app._collectors import (
    build_action_tier_groups,
    format_gallery_rows,
    format_mcp_rows,
    format_plugin_rows,
    format_rest_rows,
    format_tool_rows,
)
from jarvis.security.tiers import RiskTier

if TYPE_CHECKING:
    from jarvis.brain.session_manager import SessionManager


class _BridgeExtensionsMixin:
    """Tab 4 (Extensions, MCP Servers, Plugins, REST & Tool Runner) QML slots."""

    @QtCore.Slot()
    def refreshExtensions(self: Any) -> None:
        mgr = self._manager
        if mgr is None:
            return
        self._gallery_model.set_items(
            format_gallery_rows(mgr.connector_manager.list_gallery_statuses())
        )
        self._plugins_model.set_items(format_plugin_rows(mgr.plugin_manager.list_plugins()))
        self._mcp_servers_model.set_items(format_mcp_rows(mgr.mcp_manager.list_servers()))
        self._rest_connectors_model.set_items(
            format_rest_rows(mgr.connector_manager.list_custom_connectors())
        )
        tools = mgr.tool_registry.list_tools()
        all_rows = format_tool_rows(tools, mgr.policy_engine)
        self._all_tools_cache = list(all_rows)
        self._tools_model.set_items(all_rows)
        groups, custom_count, summary = build_action_tier_groups(
            tools,
            mgr.policy_engine,
            query=self._action_tier_query,
            tier_filter=self._action_tier_filter,
        )
        self._action_tier_groups = groups
        self._custom_tier_override_count = custom_count
        self._action_tier_summary = summary
        self.extensionsChanged.emit()
        self.securityMemoryChanged.emit()

    @QtCore.Slot(str)
    def searchTools(self: Any, query: str) -> None:
        mgr = self._manager
        if mgr is None:
            return
        self._tools_model.set_items(
            format_tool_rows(mgr.tool_registry.list_tools(), mgr.policy_engine, query=query)
        )

    @QtCore.Slot(str, str, bool)
    def configureGallerySecrets(
        self: Any, preset_id: str, secrets_json: str, enable_after: bool
    ) -> None:
        try:
            payload = json.loads(secrets_json or "{}")
            if not isinstance(payload, dict):
                raise ValueError("Invalid secrets object.")
        except Exception as exc:
            self._set_banner(f"Invalid input: {exc}", "error")
            return

        async def _op(mgr: SessionManager) -> None:
            await mgr.connector_manager.configure_gallery_secrets(
                preset_id,
                {str(k): str(v) for k, v in payload.items()},
                enable=bool(enable_after),
            )

        def _ok(_res: Any) -> None:
            self.formCleared.emit("gallery_setup")
            self.refreshExtensions()
            self.refreshWorkspaceStatus()
            self.refreshSecurityAndMemory()
            self._set_banner(f"Saved configuration for {preset_id}.", "success")

        self._run_bg(_op, on_success=_ok, error_prefix="Connector setup failed")

    @QtCore.Slot(str, bool)
    def toggleGalleryPreset(self: Any, preset_id: str, enabled: bool) -> None:
        async def _op(mgr: SessionManager) -> None:
            await mgr.connector_manager.toggle_gallery_preset(preset_id, bool(enabled))

        def _ok(_res: Any) -> None:
            self.refreshExtensions()

        self._run_bg(_op, on_success=_ok, error_prefix="Connector toggle failed")

    @QtCore.Slot(str)
    def installMcpPreset(self: Any, preset_id: str) -> None:
        async def _op(mgr: SessionManager) -> None:
            await mgr.connector_manager.install_mcp_preset(preset_id, enable=True)

        def _ok(_res: Any) -> None:
            self.refreshExtensions()
            self._set_banner(f"Installed MCP integration '{preset_id}'.", "success")

        self._run_bg(_op, on_success=_ok, error_prefix="MCP preset install failed")

    @QtCore.Slot(str, bool)
    def togglePlugin(self: Any, plugin_id: str, enabled: bool) -> None:
        async def _op(mgr: SessionManager) -> None:
            if enabled:
                await mgr.plugin_manager.enable_plugin(plugin_id)
            else:
                await mgr.plugin_manager.disable_plugin(plugin_id)

        def _ok(_res: Any) -> None:
            self.refreshExtensions()

        self._run_bg(_op, on_success=_ok, error_prefix="Plugin update failed")

    @QtCore.Slot(str)
    def reloadPlugin(self: Any, plugin_id: str) -> None:
        async def _op(mgr: SessionManager) -> None:
            await mgr.plugin_manager.reload_plugin(plugin_id)

        def _ok(_res: Any) -> None:
            self.refreshExtensions()
            self._set_banner(f"Reloaded plugin '{plugin_id}'.", "success")

        self._run_bg(_op, on_success=_ok, error_prefix="Plugin reload failed")

    @QtCore.Slot(str, str)
    def setPluginTier(self: Any, plugin_id: str, tier: str) -> None:
        async def _op(mgr: SessionManager) -> None:
            await mgr.plugin_manager.set_tier_override(plugin_id, tier or None)

        def _ok(_res: Any) -> None:
            self.refreshExtensions()

        self._run_bg(_op, on_success=_ok, error_prefix="Plugin permission update failed")

    @QtCore.Slot(str, str, str, str, str, str, str)
    def addOrUpdateMcpServer(
        self: Any,
        server_id: str,
        name: str,
        transport: str,
        command_or_url: str,
        args_space_sep: str,
        prefix: str,
        risk_tier: str,
    ) -> None:
        try:
            tr = "streamable-http" if transport == "streamable-http" else "stdio"
            tier = (
                RiskTier(risk_tier)
                if risk_tier in {"safe", "confirm", "restricted"}
                else RiskTier.CONFIRM
            )
            args_list = (
                [a.strip('"') for a in shlex.split(args_space_sep.strip(), posix=False)]
                if tr == "stdio" and args_space_sep.strip()
                else []
            )
            cfg = MCPServerConfig(
                id=server_id.strip().lower(),
                name=name.strip() or server_id.strip(),
                transport=tr,
                enabled=True,
                risk_tier=tier,
                tool_prefix=prefix.strip() or None,
                command=command_or_url.strip() if tr == "stdio" else None,
                args=args_list,
                url=command_or_url.strip() if tr == "streamable-http" else None,
            )
        except Exception as exc:
            self._set_banner(f"Invalid MCP config: {exc}", "error")
            return

        async def _op(mgr: SessionManager) -> None:
            await mgr.mcp_manager.add_or_update_server(cfg)

        def _ok(_res: Any) -> None:
            self.formCleared.emit("mcp_form")
            self.refreshExtensions()
            self._set_banner(f"Saved MCP server '{cfg.id}'.", "success")

        self._run_bg(_op, on_success=_ok, error_prefix="MCP save failed")

    @QtCore.Slot(str, bool)
    def toggleMcpServer(self: Any, server_id: str, enabled: bool) -> None:
        async def _op(mgr: SessionManager) -> None:
            if enabled:
                await mgr.mcp_manager.enable_server(server_id)
            else:
                await mgr.mcp_manager.disable_server(server_id)

        def _ok(_res: Any) -> None:
            self.refreshExtensions()

        self._run_bg(_op, on_success=_ok, error_prefix="MCP toggle failed")

    @QtCore.Slot(str)
    def reconnectMcpServer(self: Any, server_id: str) -> None:
        async def _op(mgr: SessionManager) -> None:
            await mgr.mcp_manager.reconnect_server(server_id)

        def _ok(_res: Any) -> None:
            self.refreshExtensions()
            self._set_banner(f"Reconnected '{server_id}'.", "success")

        self._run_bg(_op, on_success=_ok, error_prefix="MCP reconnect failed")

    @QtCore.Slot(str)
    def removeMcpServer(self: Any, server_id: str) -> None:
        async def _op(mgr: SessionManager) -> None:
            await mgr.mcp_manager.remove_server(server_id)

        def _ok(_res: Any) -> None:
            self.refreshExtensions()

        self._run_bg(_op, on_success=_ok, error_prefix="MCP removal failed")

    @QtCore.Slot(str, bool)
    def toggleRestConnector(self: Any, connector_id: str, enabled: bool) -> None:
        async def _op(mgr: SessionManager) -> None:
            await mgr.connector_manager.toggle_custom_connector(connector_id, bool(enabled))

        def _ok(_res: Any) -> None:
            self.refreshExtensions()

        self._run_bg(_op, on_success=_ok, error_prefix="Connector toggle failed")

    @QtCore.Slot(str)
    def removeRestConnector(self: Any, connector_id: str) -> None:
        async def _op(mgr: SessionManager) -> None:
            await mgr.connector_manager.remove_custom_connector(connector_id)

        def _ok(_res: Any) -> None:
            self.refreshExtensions()

        self._run_bg(_op, on_success=_ok, error_prefix="Connector removal failed")

    @QtCore.Slot(str, str, str, str, str, str, str, bool)
    def addSimpleRestConnector(
        self: Any,
        cid: str,
        name: str,
        base_url: str,
        action_id: str,
        method: str,
        path: str,
        description: str,
        allow_local: bool,
    ) -> None:
        try:
            slug_c = slugify_connector_id(cid or name)
            slug_a = slugify_connector_id(action_id or "call")
            cfg = CustomConnectorConfig(
                id=slug_c,
                name=name.strip(),
                description=description.strip(),
                base_url=base_url.strip(),
                enabled=True,
                allow_local=bool(allow_local),
                actions=[
                    RestActionSpec(
                        id=slug_a,
                        name=action_id.strip() or "Run Action",
                        method=method.strip().upper() or "GET",  # type: ignore[arg-type]
                        path=path.strip() or "/",
                        description=description.strip(),
                    )
                ],
            )
        except Exception as exc:
            self._set_banner(f"Invalid REST connector: {exc}", "error")
            return

        async def _op(mgr: SessionManager) -> None:
            await mgr.connector_manager.add_or_update_custom_connector(cfg)

        def _ok(_res: Any) -> None:
            self.refreshExtensions()
            self._set_banner(f"Created REST connector '{cfg.name}'.", "success")

        self._run_bg(_op, on_success=_ok, error_prefix="REST connector save failed")

    @QtCore.Slot(str, str)
    def runToolFromForm(self: Any, tool_name: str, args_json: str) -> None:
        try:
            parsed = json.loads(args_json or "{}")
            if not isinstance(parsed, dict):
                raise ValueError("Arguments must be a JSON object.")
        except Exception as exc:
            self._set_banner(f"Invalid tool inputs: {exc}", "error")
            return

        async def _op(mgr: SessionManager) -> dict[str, Any]:
            return await self._run_tool_on_loop(mgr, tool_name, parsed)

        def _ok(res: dict[str, Any]) -> None:
            self._last_tool_result_title = (
                f"{tool_name} — {'Succeeded' if res.get('success', False) else 'Stopped'}"
            )
            self._last_tool_result_json = json.dumps(res, indent=2, ensure_ascii=False)
            self.extensionsChanged.emit()

        self._run_bg(_op, on_success=_ok, error_prefix=f"Tool '{tool_name}' failed")

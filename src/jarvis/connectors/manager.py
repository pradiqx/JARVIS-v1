"""Lifecycle manager for App Connector Gallery presets and Custom REST connectors."""

from __future__ import annotations

import asyncio
import contextlib
import inspect
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal

import httpx
import structlog

from jarvis.config.settings import JarvisSettings
from jarvis.connectors.builtin_adapters import build_native_gallery_tools
from jarvis.connectors.config import (
    ConnectorConfigStore,
    ConnectorStateFile,
    ConnectorStateStore,
    CustomConnectorConfig,
)
from jarvis.connectors.gallery import (
    GalleryPresetSpec,
    build_mcp_server_config_for_preset,
    get_gallery_preset,
    list_gallery_presets,
)
from jarvis.connectors.oauth import GoogleOAuthManager
from jarvis.connectors.rest_adapter import CustomRestTool
from jarvis.core.event_bus import EventBus
from jarvis.core.events import ConnectorsUpdatedEvent, SystemAlertEvent
from jarvis.mcp_client.client_manager import MCPClientManager
from jarvis.mcp_client.config import load_env_lookup
from jarvis.security.dpapi_secrets import DPAPISecretStore
from jarvis.tools.registry import ToolRegistry

logger = structlog.get_logger(__name__)

ToolsChangedHook = Callable[[], Awaitable[Any] | Any]


@dataclass(frozen=True)
class CustomConnectorRecord:
    """Snapshot of one custom declarative REST/Webhook connector."""

    id: str
    name: str
    description: str
    base_url: str
    enabled: bool
    allow_local: bool
    risk_tier: str | None
    secret_keys: tuple[str, ...]
    missing_secrets: tuple[str, ...]
    actions_count: int
    tool_names: tuple[str, ...]
    error: str | None
    config: CustomConnectorConfig

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "base_url": self.base_url,
            "enabled": self.enabled,
            "allow_local": self.allow_local,
            "risk_tier": self.risk_tier,
            "secret_keys": list(self.secret_keys),
            "missing_secrets": list(self.missing_secrets),
            "actions_count": self.actions_count,
            "tool_names": list(self.tool_names),
            "error": self.error,
        }


class ConnectorLifecycleManager:
    """Coordinates Gallery presets, Google OAuth2, custom REST APIs, and ToolRegistry hot-reload."""

    def __init__(
        self,
        *,
        settings: JarvisSettings,
        registry: ToolRegistry,
        event_bus: EventBus,
        mcp_manager: MCPClientManager | None = None,
        secret_store: DPAPISecretStore | None = None,
        config_store: ConnectorConfigStore | None = None,
        state_store: ConnectorStateStore | None = None,
        oauth_manager: GoogleOAuthManager | None = None,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
        on_tools_changed: ToolsChangedHook | None = None,
    ) -> None:
        self._settings = settings
        self._registry = registry
        self._bus = event_bus
        self._mcp_manager = mcp_manager
        self._secrets = secret_store or DPAPISecretStore(settings.secrets_dpapi_path)
        self._config_store = config_store or ConnectorConfigStore(settings.connectors_config_path)
        self._state_store = state_store or ConnectorStateStore(settings.connectors_state_path)
        self._http_client_factory = http_client_factory
        self._oauth = oauth_manager or GoogleOAuthManager(
            secret_store=self._secrets,
            env_file=settings.env_file_path,
            http_client_factory=http_client_factory,
        )
        self._on_tools_changed = on_tools_changed

        self._configs: dict[str, CustomConnectorConfig] = self._config_store.load()
        self._state: ConnectorStateFile = self._state_store.load()
        self._gallery_tools: dict[str, list[str]] = {}
        self._rest_tools: dict[str, list[str]] = {}
        self._gallery_errors: dict[str, str] = {}
        self._rest_errors: dict[str, str] = {}
        self._lock = asyncio.Lock()

    @property
    def oauth_manager(self) -> GoogleOAuthManager:
        return self._oauth

    def set_on_tools_changed(self, callback: ToolsChangedHook | None) -> None:
        """Attach or update hook invoked when active connector tools change."""
        self._on_tools_changed = callback

    def registered_tool_names(self) -> list[str]:
        """Return sorted names of all currently registered connector tools."""
        names: set[str] = set()
        for items in self._gallery_tools.values():
            names.update(items)
        for items in self._rest_tools.values():
            names.update(items)
        return sorted(names)

    def _current_lookup(self) -> dict[str, str]:
        return load_env_lookup(
            self._settings.env_file_path,
            dpapi_path=self._secrets.path,
        )

    def _resolve_field_value(self, preset: GalleryPresetSpec, key: str) -> str | None:
        if key in self._secrets.list_keys():
            sec = self._secrets.get_secret(key)
            if sec:
                return sec
        stored = (self._state.gallery_settings.get(preset.id) or {}).get(key)
        if stored and stored.strip():
            return stored.strip()
        env_val = self._current_lookup().get(key)
        return env_val.strip() if env_val and env_val.strip() else None

    async def startup_load(self) -> dict[str, Any]:
        """Load persisted Gallery enablement and Custom REST configs into ToolRegistry."""
        async with self._lock:
            self._state = self._state_store.load()
            self._configs = self._config_store.load()

            for preset_id in list(self._state.enabled_gallery_ids):
                with contextlib.suppress(KeyError):
                    preset = get_gallery_preset(preset_id)
                    if preset.kind == "native":
                        self._register_native_preset_unlocked(preset_id)

            for _cid, cfg in sorted(self._configs.items()):
                if cfg.enabled:
                    self._register_custom_connector_unlocked(cfg)

            await self._notify_tools_changed()
            await self._emit_updated("scan", None, None)
            return {
                "enabled_gallery_count": len(self._gallery_tools),
                "rest_connector_count": len(self._configs),
                "registered_tools": len(self.registered_tool_names()),
            }

    def list_gallery_statuses(self) -> list[dict[str, Any]]:
        """Build HUD/CLI snapshots for every curated Gallery preset without leaking secrets."""
        enabled_set = set(self._state.enabled_gallery_ids)
        mcp_map = (
            {rec.server_id: rec for rec in self._mcp_manager.list_servers()}
            if self._mcp_manager is not None
            else {}
        )

        rows: list[dict[str, Any]] = []
        for preset in list_gallery_presets():
            field_entries: list[dict[str, Any]] = []
            missing: list[str] = []
            for f in preset.secret_fields:
                val = self._resolve_field_value(preset, f.key)
                has_val = bool(val)
                if f.required and not has_val:
                    missing.append(f.key)
                field_entries.append(
                    {
                        "key": f.key,
                        "label": f.label,
                        "required": f.required,
                        "is_secret": f.is_secret,
                        "placeholder": f.placeholder,
                        "has_value": has_val,
                        "value": "" if f.is_secret else (val or f.default_value),
                    }
                )

            if preset.kind == "native":
                is_enabled = preset.id in enabled_set
                auth_status = self._oauth.get_auth_status() if preset.supports_oauth else {}
                oauth_connected = bool(auth_status.get("oauth_connected", False))
                configured = (
                    bool(
                        auth_status.get("oauth_connected")
                        or auth_status.get("app_password_configured")
                    )
                    if preset.supports_oauth
                    else (len(missing) == 0)
                )
                active_tools = list(self._gallery_tools.get(preset.id, ()))
                rows.append(
                    {
                        "id": preset.id,
                        "name": preset.name,
                        "kind": preset.kind,
                        "category": preset.category,
                        "description": preset.description,
                        "docs_hint": preset.docs_hint,
                        "enabled": is_enabled,
                        "configured": configured,
                        "missing_secrets": missing,
                        "secret_fields": field_entries,
                        "supports_oauth": preset.supports_oauth,
                        "oauth_connected": oauth_connected,
                        "auth_status": auth_status,
                        "tools": active_tools or list(preset.tool_names),
                        "tool_count": len(active_tools) if is_enabled else 0,
                        "mcp_server_id": "",
                        "mcp_installed": False,
                        "mcp_status": "",
                        "error": self._gallery_errors.get(preset.id),
                    }
                )
            else:
                if preset.mcp_template is None:
                    raise RuntimeError(f"MCP preset '{preset.id}' is missing mcp_template.")
                rec = mcp_map.get(preset.mcp_template.server_id)
                mcp_installed = rec is not None
                mcp_status = rec.status if rec is not None else "not_installed"
                is_enabled = bool(rec.enabled) if rec is not None else False
                active_tools = [t["name"] for t in rec.tools] if rec is not None else []
                rows.append(
                    {
                        "id": preset.id,
                        "name": preset.name,
                        "kind": preset.kind,
                        "category": preset.category,
                        "description": preset.description,
                        "docs_hint": preset.docs_hint,
                        "enabled": is_enabled,
                        "configured": mcp_installed or len(missing) == 0,
                        "missing_secrets": missing,
                        "secret_fields": field_entries,
                        "supports_oauth": False,
                        "oauth_connected": False,
                        "tools": active_tools,
                        "tool_count": len(active_tools),
                        "mcp_server_id": preset.mcp_template.server_id,
                        "mcp_installed": mcp_installed,
                        "mcp_status": mcp_status,
                        "error": rec.error
                        if rec is not None
                        else self._gallery_errors.get(preset.id),
                    }
                )
        return rows

    async def configure_gallery_secrets(
        self,
        preset_id: str,
        values: dict[str, str],
        *,
        enable: bool = True,
    ) -> dict[str, Any]:
        """Persist credentials securely (DPAPI for secrets) and optionally enable preset."""
        preset = get_gallery_preset(preset_id)
        async with self._lock:
            fields_by_key = {f.key: f for f in preset.secret_fields}
            gallery_settings = dict(self._state.gallery_settings)
            preset_opts = dict(gallery_settings.get(preset_id) or {})

            for raw_k, raw_v in values.items():
                key = raw_k.strip()
                val = raw_v.strip()
                field = fields_by_key.get(key)
                if field is not None and not field.is_secret:
                    if val:
                        preset_opts[key] = val
                        if key in {"GOOGLE_OAUTH_CLIENT_ID", "TELEGRAM_CHAT_ID", "GMAIL_ADDRESS"}:
                            self._secrets.set_secret(key, val)
                    else:
                        preset_opts.pop(key, None)
                        self._secrets.delete_secret(key)
                else:
                    if val:
                        self._secrets.set_secret(key, val)
                    else:
                        self._secrets.delete_secret(key)

            gallery_settings[preset_id] = preset_opts
            enabled_list = list(self._state.enabled_gallery_ids)
            if preset.kind == "native" and enable and preset_id not in enabled_list:
                enabled_list.append(preset_id)

            self._state = self._state.model_copy(
                update={"enabled_gallery_ids": enabled_list, "gallery_settings": gallery_settings}
            )
            self._state_store.save(self._state)

            if preset.kind == "native" and preset_id in self._state.enabled_gallery_ids:
                self._register_native_preset_unlocked(preset_id)
                await self._notify_tools_changed()

            await self._emit_updated("update", preset_id, None)
            return self._find_gallery_row(preset_id)

    async def toggle_gallery_preset(self, preset_id: str, enabled: bool) -> dict[str, Any]:
        """Enable or disable a Gallery preset and hot-reload tools immediately."""
        preset = get_gallery_preset(preset_id)
        if preset.kind == "mcp":
            if self._mcp_manager is None:
                raise RuntimeError("MCPClientManager is unavailable for MCP gallery preset.")
            if preset.mcp_template is None:
                raise RuntimeError(f"MCP preset '{preset.id}' is missing mcp_template.")
            sid = preset.mcp_template.server_id
            if self._mcp_manager.get_server(sid) is None:
                if enabled:
                    return await self.install_mcp_preset(preset_id)
                return self._find_gallery_row(preset_id)
            op: Literal["enable", "disable"] = "enable" if enabled else "disable"
            if enabled:
                await self._mcp_manager.enable_server(sid)
            else:
                await self._mcp_manager.disable_server(sid)
            await self._emit_updated(op, preset_id, None)
            return self._find_gallery_row(preset_id)

        async with self._lock:
            enabled_list = [pid for pid in self._state.enabled_gallery_ids if pid != preset_id]
            if enabled:
                enabled_list.append(preset_id)
                self._register_native_preset_unlocked(preset_id)
            else:
                self._unregister_native_preset_unlocked(preset_id)

            self._state = self._state.model_copy(update={"enabled_gallery_ids": enabled_list})
            self._state_store.save(self._state)
            await self._notify_tools_changed()
            await self._emit_updated(
                "enable" if enabled else "disable",
                preset_id,
                self._gallery_errors.get(preset_id),
            )
            return self._find_gallery_row(preset_id)

    async def start_google_oauth(
        self,
        *,
        client_id: str | None = None,
        client_secret: str | None = None,
        open_browser: bool = True,
    ) -> dict[str, Any]:
        """Run Google PKCE loopback flow, save DPAPI tokens, and enable Google Workspace."""
        res = await self._oauth.start_pkce_flow(
            client_id=client_id,
            client_secret=client_secret,
            open_browser=open_browser,
        )
        await self.toggle_gallery_preset("google_workspace", True)
        await self._emit_updated("oauth", "google_workspace", None)
        return res

    async def disconnect_google_workspace(self) -> dict[str, Any]:
        """Revoke local Google OAuth & App Password credentials and refresh tools."""
        self._oauth.disconnect_all()
        gallery_settings = dict(self._state.gallery_settings)
        opts = dict(gallery_settings.get("google_workspace") or {})
        opts.pop("GMAIL_ADDRESS", None)
        gallery_settings["google_workspace"] = opts
        self._state = self._state.model_copy(update={"gallery_settings": gallery_settings})
        self._state_store.save(self._state)
        row = await self.toggle_gallery_preset("google_workspace", False)
        await self._emit_updated("disable", "google_workspace", None)
        return {**row, "disconnected": True}

    async def install_mcp_preset(
        self,
        preset_id: str,
        params: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Install & start a 1-click curated MCP server preset into MCPClientManager."""
        if self._mcp_manager is None:
            raise RuntimeError("MCPClientManager is unavailable.")
        preset = get_gallery_preset(preset_id)
        if preset.kind != "mcp":
            raise ValueError(f"Gallery preset '{preset_id}' is not an MCP preset.")

        merged_params: dict[str, str] = {}
        saved_opts = self._state.gallery_settings.get(preset_id) or {}
        for f in preset.secret_fields:
            raw = (params or {}).get(f.key)
            if raw and raw.strip():
                merged_params[f.key] = raw.strip()
            else:
                existing = self._resolve_field_value(preset, f.key) or saved_opts.get(f.key, "")
                if existing:
                    merged_params[f.key] = existing

        if merged_params:
            await self.configure_gallery_secrets(preset_id, merged_params, enable=False)

        cfg = build_mcp_server_config_for_preset(
            preset_id,
            settings=self._settings,
            params=merged_params,
        )
        rec = await self._mcp_manager.add_or_update_server(cfg)
        await self._emit_updated("add", preset_id, rec.error)
        return self._find_gallery_row(preset_id)

    def list_custom_connectors(self) -> list[CustomConnectorRecord]:
        """Return snapshots of all configured custom REST/Webhook connectors."""
        lookup = self._current_lookup()
        records: list[CustomConnectorRecord] = []
        for cid in sorted(self._configs):
            cfg = self._configs[cid]
            missing = tuple(k for k in cfg.secret_keys if not lookup.get(k))
            tools = tuple(self._rest_tools.get(cid, ()))
            records.append(
                CustomConnectorRecord(
                    id=cfg.id,
                    name=cfg.name,
                    description=cfg.description,
                    base_url=cfg.base_url,
                    enabled=cfg.enabled,
                    allow_local=cfg.allow_local,
                    risk_tier=cfg.risk_tier.value if cfg.risk_tier else None,
                    secret_keys=tuple(cfg.secret_keys),
                    missing_secrets=missing,
                    actions_count=len(cfg.actions),
                    tool_names=tools,
                    error=self._rest_errors.get(cid),
                    config=cfg,
                )
            )
        return records

    def get_custom_connector(self, connector_id: str) -> CustomConnectorConfig | None:
        return self._configs.get(connector_id)

    async def add_or_update_custom_connector(
        self,
        cfg: CustomConnectorConfig,
        *,
        secrets: dict[str, str] | None = None,
    ) -> CustomConnectorRecord:
        """Persist a custom REST connector to `data/connectors.json` and hot-reload tools."""
        async with self._lock:
            is_new = cfg.id not in self._configs
            if secrets:
                for sk, sv in secrets.items():
                    if sv.strip():
                        self._secrets.set_secret(sk.strip(), sv.strip())

            self._unregister_custom_connector_unlocked(cfg.id)
            self._configs[cfg.id] = cfg
            self._config_store.save(self._configs)

            if cfg.enabled:
                self._register_custom_connector_unlocked(cfg)

            await self._notify_tools_changed()
            rec = self._build_custom_record(cfg)
            op: Literal["add", "update"] = "add" if is_new else "update"
            await self._emit_updated(op, cfg.id, rec.error)
            return rec

    async def toggle_custom_connector(
        self, connector_id: str, enabled: bool
    ) -> CustomConnectorRecord:
        """Enable or disable a custom REST connector and refresh ToolRegistry live."""
        async with self._lock:
            cfg = self._configs.get(connector_id)
            if cfg is None:
                raise KeyError(f"Custom connector '{connector_id}' does not exist.")
            updated = cfg.model_copy(update={"enabled": enabled})
            self._configs[connector_id] = updated
            self._config_store.save(self._configs)
            self._unregister_custom_connector_unlocked(connector_id)
            if enabled:
                self._register_custom_connector_unlocked(updated)
            await self._notify_tools_changed()
            rec = self._build_custom_record(updated)
            await self._emit_updated("enable" if enabled else "disable", connector_id, rec.error)
            return rec

    async def remove_custom_connector(self, connector_id: str) -> bool:
        """Delete a custom REST connector and unregister all of its generated tools."""
        async with self._lock:
            if connector_id not in self._configs:
                return False
            self._unregister_custom_connector_unlocked(connector_id)
            self._configs.pop(connector_id, None)
            self._rest_errors.pop(connector_id, None)
            self._config_store.save(self._configs)
            await self._notify_tools_changed()
            await self._emit_updated("remove", connector_id, None)
            return True

    def _register_native_preset_unlocked(self, preset_id: str) -> None:
        self._unregister_native_preset_unlocked(preset_id)
        try:
            tools = build_native_gallery_tools(
                preset_id,
                settings=self._settings,
                oauth_manager=self._oauth,
                http_client_factory=self._http_client_factory,
            )
            registered: list[str] = []
            for tool in tools:
                self._registry.register(tool, replace=True)
                registered.append(tool.name)
            self._gallery_tools[preset_id] = registered
            self._gallery_errors.pop(preset_id, None)
        except Exception as exc:
            self._gallery_errors[preset_id] = str(exc)
            logger.warning("gallery_preset_register_failed", preset_id=preset_id, error=str(exc))

    def _unregister_native_preset_unlocked(self, preset_id: str) -> None:
        for name in self._gallery_tools.pop(preset_id, []):
            self._registry.unregister(name)
        self._gallery_errors.pop(preset_id, None)

    def _register_custom_connector_unlocked(self, cfg: CustomConnectorConfig) -> None:
        self._unregister_custom_connector_unlocked(cfg.id)
        try:
            registered: list[str] = []
            for action in cfg.actions:
                tool = CustomRestTool(
                    connector=cfg,
                    action=action,
                    env_file=self._settings.env_file_path,
                    dpapi_path=self._secrets.path,
                    http_client_factory=self._http_client_factory,
                )
                self._registry.register(tool, replace=True)
                registered.append(tool.name)
            self._rest_tools[cfg.id] = registered
            self._rest_errors.pop(cfg.id, None)
        except Exception as exc:
            self._rest_errors[cfg.id] = str(exc)
            logger.warning("custom_rest_register_failed", connector_id=cfg.id, error=str(exc))

    def _unregister_custom_connector_unlocked(self, connector_id: str) -> None:
        for name in self._rest_tools.pop(connector_id, []):
            self._registry.unregister(name)
        self._rest_errors.pop(connector_id, None)

    def _build_custom_record(self, cfg: CustomConnectorConfig) -> CustomConnectorRecord:
        lookup = self._current_lookup()
        missing = tuple(k for k in cfg.secret_keys if not lookup.get(k))
        tools = tuple(self._rest_tools.get(cfg.id, ()))
        return CustomConnectorRecord(
            id=cfg.id,
            name=cfg.name,
            description=cfg.description,
            base_url=cfg.base_url,
            enabled=cfg.enabled,
            allow_local=cfg.allow_local,
            risk_tier=cfg.risk_tier.value if cfg.risk_tier else None,
            secret_keys=tuple(cfg.secret_keys),
            missing_secrets=missing,
            actions_count=len(cfg.actions),
            tool_names=tools,
            error=self._rest_errors.get(cfg.id),
            config=cfg,
        )

    def _find_gallery_row(self, preset_id: str) -> dict[str, Any]:
        for row in self.list_gallery_statuses():
            if row["id"] == preset_id:
                return row
        raise KeyError(f"Gallery preset '{preset_id}' not found.")

    async def _notify_tools_changed(self) -> None:
        if self._on_tools_changed is None:
            return
        res = self._on_tools_changed()
        if inspect.isawaitable(res):
            await res

    async def _emit_updated(
        self,
        operation: Literal[
            "scan",
            "enable",
            "disable",
            "add",
            "update",
            "remove",
            "oauth",
            "error",
        ],
        connector_id: str | None,
        error: str | None,
    ) -> None:
        if error:
            await self._bus.publish(
                SystemAlertEvent(
                    level="error",
                    message=f"Connector '{connector_id or 'system'}' error: {error}",
                    source="connectors.manager",
                )
            )
        await self._bus.publish(
            ConnectorsUpdatedEvent(
                operation=operation,
                connector_id=connector_id,
                active_count=len(self._gallery_tools)
                + sum(1 for c in self._configs.values() if c.enabled),
                tool_count=len(self.registered_tool_names()),
                error=error,
                source="connectors.manager",
            )
        )


__all__ = ["ConnectorLifecycleManager", "CustomConnectorRecord"]

"""Rollback-safe plugin lifecycle, state persistence, and hot-reload manager."""

from __future__ import annotations

import asyncio
import inspect
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from jarvis.config.logging_setup import get_logger
from jarvis.config.settings import JarvisSettings
from jarvis.core.event_bus import EventBus
from jarvis.core.events import PluginsUpdatedEvent, SystemAlertEvent
from jarvis.plugins.loader import DiscoveredPlugin, PluginLoader
from jarvis.plugins.manifest import (
    PluginBoundTool,
    PluginContext,
    max_risk_tier,
    resolve_effective_tier,
)
from jarvis.security.tiers import RiskTier
from jarvis.tools.base import BaseTool
from jarvis.tools.registry import ToolRegistry

logger = get_logger("jarvis.plugins.lifecycle")

PluginStatus = Literal["disabled", "loaded", "error", "invalid"]
ToolsChangedHook = Callable[[], Awaitable[None] | None]


class PluginStateEntry(BaseModel):
    """Persisted enablement and trust override state for a single plugin."""

    enabled: bool = False
    tier_override: RiskTier | None = None


class PluginStateFile(BaseModel):
    """Root JSON structure persisted in data/plugins_state.json."""

    version: int = 1
    plugins: dict[str, PluginStateEntry] = Field(default_factory=dict)


class PluginStateStore:
    """Atomic reader/writer for gitignored data/plugins_state.json."""

    def __init__(self, state_path: Path) -> None:
        self._path = state_path

    @property
    def path(self) -> Path:
        """Path to persisted plugin state JSON."""
        return self._path

    def load(self) -> dict[str, PluginStateEntry]:
        """Read plugin states safely, returning empty mapping on missing or corrupt JSON."""
        if not self._path.exists():
            return {}
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            parsed = PluginStateFile.model_validate(raw)
            return dict(parsed.plugins)
        except Exception as exc:
            logger.warning("plugin_state_load_failed", path=str(self._path), error=str(exc))
            return {}

    def save(self, entries: dict[str, PluginStateEntry]) -> None:
        """Atomically persist plugin states to disk."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload = PluginStateFile(plugins=entries).model_dump(mode="json")
        tmp_path = self._path.with_name(f".{self._path.name}.tmp")
        tmp_path.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        tmp_path.replace(self._path)


@dataclass(frozen=True)
class PluginRecord:
    """Immutable plugin summary exposed to Command Center HUD, CLI, and tests."""

    plugin_id: str
    name: str
    version: str
    description: str
    author: str
    enabled: bool
    status: PluginStatus
    requested_tier: str
    tier_override: str
    effective_tier: str
    permissions: tuple[str, ...]
    tools: tuple[dict[str, str], ...]
    error: str | None
    plugin_dir: str


class PluginLifecycleManager:
    """Coordinates discovery, security tier binding, rollback-safe reload, and hot-swap."""

    def __init__(
        self,
        *,
        settings: JarvisSettings,
        registry: ToolRegistry,
        event_bus: EventBus,
        loader: PluginLoader | None = None,
        state_store: PluginStateStore | None = None,
        on_tools_changed: ToolsChangedHook | None = None,
        builtin_tool_names: frozenset[str] | None = None,
    ) -> None:
        self._settings = settings
        self._registry = registry
        self._bus = event_bus
        self._loader = loader or PluginLoader(settings.plugins_path)
        self._state_store = state_store or PluginStateStore(settings.plugins_state_path)
        self._on_tools_changed = on_tools_changed
        self._builtin_tool_names: frozenset[str] = (
            builtin_tool_names
            if builtin_tool_names is not None
            else frozenset(registry.tool_names())
        )
        self._default_floor = RiskTier(settings.plugins.default_risk_tier)
        self._states: dict[str, PluginStateEntry] = self._state_store.load()
        self._records: dict[str, PluginRecord] = {}
        self._plugin_tools: dict[str, list[str]] = {}
        self._lock = asyncio.Lock()

    @property
    def builtin_tool_names(self) -> frozenset[str]:
        """Protected built-in tool names that plugins may never overwrite."""
        return self._builtin_tool_names

    @property
    def plugins_dir(self) -> Path:
        """Directory scanned for local plugins."""
        return self._loader.plugins_dir

    def set_on_tools_changed(self, callback: ToolsChangedHook | None) -> None:
        """Attach or update async hook notified after active ToolRegistry changes."""
        self._on_tools_changed = callback

    def list_plugins(self) -> list[PluginRecord]:
        """Return discovered plugin snapshots ordered by plugin_id."""
        return [self._records[key] for key in sorted(self._records)]

    def get_plugin(self, plugin_id: str) -> PluginRecord | None:
        """Return latest snapshot for a plugin_id if discovered."""
        return self._records.get(plugin_id)

    def loaded_count(self) -> int:
        """Count currently active loaded plugins."""
        return sum(1 for rec in self._records.values() if rec.status == "loaded")

    async def startup_load(self) -> list[PluginRecord]:
        """Discover plugins on startup and load any previously enabled plugins."""
        async with self._lock:
            self._states = self._state_store.load()
            discovered_list = self._loader.discover()
            discovered_ids = {item.plugin_id for item in discovered_list}

            # Clear records for folders that no longer exist
            for stale_id in list(self._records):
                if stale_id not in discovered_ids:
                    self._unregister_plugin_tools_unlocked(stale_id)
                    self._records.pop(stale_id, None)

            for item in discovered_list:
                entry = self._states.get(item.plugin_id, PluginStateEntry())
                if entry.enabled:
                    await self._load_and_register_unlocked(item, entry)
                else:
                    self._records[item.plugin_id] = self._build_inactive_record(item, entry)

            await self._emit_updated("scan", None, None)
            return self.list_plugins()

    async def scan(self) -> list[PluginRecord]:
        """Refresh plugin discovery metadata from disk without unloading active tools."""
        async with self._lock:
            discovered_list = self._loader.discover()
            discovered_map = {item.plugin_id: item for item in discovered_list}

            for stale_id in list(self._records):
                if stale_id not in discovered_map:
                    self._unregister_plugin_tools_unlocked(stale_id)
                    self._records.pop(stale_id, None)

            for item in discovered_list:
                entry = self._states.get(item.plugin_id, PluginStateEntry())
                existing = self._records.get(item.plugin_id)
                if entry.enabled and existing is not None and existing.status == "loaded":
                    continue
                if entry.enabled and existing is None:
                    await self._load_and_register_unlocked(item, entry)
                else:
                    self._records[item.plugin_id] = self._build_inactive_record(item, entry)

            await self._emit_updated("scan", None, None)
            return self.list_plugins()

    async def enable_plugin(self, plugin_id: str) -> PluginRecord:
        """Enable a discovered plugin, register its tools, and hot-reload the live session."""
        async with self._lock:
            discovered = self._find_discovered_or_raise(plugin_id)
            prev_entry = self._states.get(plugin_id, PluginStateEntry())
            next_entry = PluginStateEntry(enabled=True, tier_override=prev_entry.tier_override)
            changed, record = await self._load_and_register_unlocked(discovered, next_entry)

            if record.status == "loaded":
                self._states[plugin_id] = next_entry
                self._state_store.save(self._states)
                if changed:
                    await self._notify_tools_changed()
                await self._emit_updated("enable", plugin_id, None)
            else:
                await self._emit_updated("enable", plugin_id, record.error)
            return record

    async def disable_plugin(self, plugin_id: str) -> PluginRecord:
        """Disable a plugin, unregister its tools, unload modules, and hot-reload live session."""
        async with self._lock:
            discovered = self._find_discovered_or_none(plugin_id)
            prev_entry = self._states.get(plugin_id, PluginStateEntry())
            next_entry = PluginStateEntry(enabled=False, tier_override=prev_entry.tier_override)
            self._states[plugin_id] = next_entry
            self._state_store.save(self._states)

            removed = self._unregister_plugin_tools_unlocked(plugin_id)
            if discovered is not None:
                record = self._build_inactive_record(discovered, next_entry)
                self._records[plugin_id] = record
            else:
                self._records.pop(plugin_id, None)
                record = PluginRecord(
                    plugin_id=plugin_id,
                    name=plugin_id,
                    version="0.0.0",
                    description="",
                    author="",
                    enabled=False,
                    status="disabled",
                    requested_tier="confirm",
                    tier_override=next_entry.tier_override.value
                    if next_entry.tier_override
                    else "default",
                    effective_tier=self._default_floor.value,
                    permissions=(),
                    tools=(),
                    error=None,
                    plugin_dir="",
                )

            if removed:
                await self._notify_tools_changed()
            await self._emit_updated("disable", plugin_id, None)
            return record

    async def set_tier_override(
        self,
        plugin_id: str,
        tier: RiskTier | str | None,
    ) -> PluginRecord:
        """Change per-plugin risk tier override ('default', 'safe', 'confirm', or 'restricted')."""
        parsed_override: RiskTier | None
        if tier is None or (
            isinstance(tier, str) and tier.strip().lower() in {"", "default", "auto"}
        ):
            parsed_override = None
        elif isinstance(tier, RiskTier):
            parsed_override = tier
        else:
            parsed_override = RiskTier(tier.strip().lower())

        async with self._lock:
            discovered = self._find_discovered_or_raise(plugin_id)
            prev_entry = self._states.get(plugin_id, PluginStateEntry())
            next_entry = PluginStateEntry(enabled=prev_entry.enabled, tier_override=parsed_override)
            self._states[plugin_id] = next_entry
            self._state_store.save(self._states)

            if next_entry.enabled:
                changed, record = await self._load_and_register_unlocked(discovered, next_entry)
                if changed:
                    await self._notify_tools_changed()
            else:
                record = self._build_inactive_record(discovered, next_entry)
                self._records[plugin_id] = record

            await self._emit_updated("tier_change", plugin_id, record.error)
            return record

    async def reload_plugin(self, plugin_id: str) -> PluginRecord:
        """Hot-reload one plugin from disk with atomic rollback on error."""
        async with self._lock:
            discovered = self._find_discovered_or_raise(plugin_id)
            entry = self._states.get(plugin_id, PluginStateEntry())
            if not entry.enabled:
                record = self._build_inactive_record(discovered, entry)
                self._records[plugin_id] = record
                await self._emit_updated("reload", plugin_id, record.error)
                return record

            changed, record = await self._load_and_register_unlocked(discovered, entry)
            if changed:
                await self._notify_tools_changed()
            await self._emit_updated("reload", plugin_id, record.error)
            return record

    async def reload_all(self) -> list[PluginRecord]:
        """Re-scan plugins directory and hot-reload all enabled plugins cleanly."""
        async with self._lock:
            discovered_list = self._loader.discover()
            discovered_map = {item.plugin_id: item for item in discovered_list}
            any_changed = False

            for stale_id in list(self._records):
                if stale_id not in discovered_map:
                    if self._unregister_plugin_tools_unlocked(stale_id):
                        any_changed = True
                    self._records.pop(stale_id, None)

            for item in discovered_list:
                entry = self._states.get(item.plugin_id, PluginStateEntry())
                if entry.enabled:
                    changed, _ = await self._load_and_register_unlocked(item, entry)
                    any_changed = any_changed or changed
                else:
                    if self._unregister_plugin_tools_unlocked(item.plugin_id):
                        any_changed = True
                    self._records[item.plugin_id] = self._build_inactive_record(item, entry)

            if any_changed:
                await self._notify_tools_changed()
            await self._emit_updated("reload", None, None)
            return self.list_plugins()

    def _find_discovered_or_none(self, plugin_id: str) -> DiscoveredPlugin | None:
        for item in self._loader.discover():
            if item.plugin_id == plugin_id:
                return item
        return None

    def _find_discovered_or_raise(self, plugin_id: str) -> DiscoveredPlugin:
        found = self._find_discovered_or_none(plugin_id)
        if found is None:
            raise KeyError(f"Plugin '{plugin_id}' was not found in '{self._loader.plugins_dir}'.")
        return found

    def _unregister_plugin_tools_unlocked(self, plugin_id: str) -> bool:
        names = self._plugin_tools.pop(plugin_id, [])
        removed = False
        for name in names:
            if self._registry.unregister(name):
                removed = True
        self._loader.unload_plugin_modules(plugin_id)
        return removed

    def _check_collisions(self, plugin_id: str, tools: list[BaseTool]) -> None:
        other_plugin_tools = {
            name for pid, names in self._plugin_tools.items() if pid != plugin_id for name in names
        }
        for tool in tools:
            if tool.name in self._builtin_tool_names:
                raise ValueError(
                    f"Plugin '{plugin_id}' tool '{tool.name}' collides with a built-in tool."
                )
            if tool.name in other_plugin_tools:
                raise ValueError(
                    f"Plugin '{plugin_id}' tool '{tool.name}' collides with another active plugin."
                )
            if self._registry.get(tool.name) is not None:
                raise ValueError(
                    f"Plugin '{plugin_id}' tool '{tool.name}' collides with an existing tool."
                )

    def _build_inactive_record(
        self,
        discovered: DiscoveredPlugin,
        entry: PluginStateEntry,
        *,
        error: str | None = None,
    ) -> PluginRecord:
        manifest = discovered.manifest
        tier_override_str = entry.tier_override.value if entry.tier_override else "default"
        if manifest is None:
            return PluginRecord(
                plugin_id=discovered.plugin_id,
                name=discovered.plugin_id,
                version="0.0.0",
                description="",
                author="",
                enabled=False,
                status="invalid",
                requested_tier="confirm",
                tier_override=tier_override_str,
                effective_tier=self._default_floor.value,
                permissions=(),
                tools=(),
                error=error or discovered.manifest_error,
                plugin_dir=str(discovered.plugin_dir),
            )

        effective_floor = resolve_effective_tier(
            manifest.requested_tier,
            tier_override=entry.tier_override,
            default_floor=self._default_floor,
        )
        preview_tools = tuple(
            {
                "name": t.name,
                "tier": resolve_effective_tier(
                    t.requested_tier or manifest.requested_tier,
                    tier_override=entry.tier_override,
                    default_floor=self._default_floor,
                ).value,
                "description": t.description,
            }
            for t in manifest.tools
        )
        return PluginRecord(
            plugin_id=manifest.id,
            name=manifest.name,
            version=manifest.version,
            description=manifest.description,
            author=manifest.author,
            enabled=entry.enabled,
            status="error" if error else "disabled",
            requested_tier=manifest.requested_tier.value,
            tier_override=tier_override_str,
            effective_tier=effective_floor.value,
            permissions=tuple(manifest.permissions),
            tools=preview_tools,
            error=error,
            plugin_dir=str(discovered.plugin_dir),
        )

    async def _load_and_register_unlocked(
        self,
        discovered: DiscoveredPlugin,
        entry: PluginStateEntry,
    ) -> tuple[bool, PluginRecord]:
        plugin_id = discovered.plugin_id
        prev_names = list(self._plugin_tools.get(plugin_id, []))
        prev_tools: list[BaseTool] = [
            t for name in prev_names if (t := self._registry.get(name)) is not None
        ]

        if discovered.manifest is None:
            err = discovered.manifest_error or "Invalid manifest."
            await self._publish_error_alert(plugin_id, err)
            if prev_tools:
                record = self._build_active_record_with_error(discovered, entry, prev_tools, err)
            else:
                record = self._build_inactive_record(discovered, entry, error=err)
            self._records[plugin_id] = record
            return False, record

        context = PluginContext(
            plugin_id=plugin_id,
            plugin_dir=discovered.plugin_dir.resolve(),
            data_dir=(self._settings.data_path / "plugin_data" / plugin_id).resolve(),
            settings=self._settings,
            logger=get_logger(f"jarvis.plugin.{plugin_id}"),
        )

        # Temporarily clear previous tools for this plugin so reload replaces cleanly
        for name in prev_names:
            self._registry.unregister(name)
        self._plugin_tools.pop(plugin_id, None)

        registered_now: list[str] = []
        try:
            raw_tools = await self._loader.load_tools(discovered, context)
            self._check_collisions(plugin_id, raw_tools)
            bound_tools = [
                PluginBoundTool(
                    tool,
                    plugin_id=plugin_id,
                    tier_override=entry.tier_override,
                    default_floor=self._default_floor,
                )
                for tool in raw_tools
            ]
            for bound in bound_tools:
                self._registry.register(bound)
                registered_now.append(bound.name)
            self._plugin_tools[plugin_id] = registered_now
        except Exception as exc:
            # Atomic rollback: remove partial tools and restore prior active tools
            for name in registered_now:
                self._registry.unregister(name)
            self._loader.unload_plugin_modules(plugin_id)
            if prev_tools:
                restored_names: list[str] = []
                for prev_tool in prev_tools:
                    if self._registry.get(prev_tool.name) is None:
                        self._registry.register(prev_tool)
                        restored_names.append(prev_tool.name)
                if restored_names:
                    self._plugin_tools[plugin_id] = restored_names
            err_msg = str(exc)
            logger.warning("plugin_load_failed", plugin_id=plugin_id, error=err_msg)
            await self._publish_error_alert(plugin_id, err_msg)
            if prev_tools:
                record = self._build_active_record_with_error(
                    discovered, entry, prev_tools, err_msg
                )
            else:
                record = self._build_inactive_record(discovered, entry, error=err_msg)
            self._records[plugin_id] = record
            return False, record

        record = self._build_loaded_record(manifest_item=discovered, entry=entry, tools=bound_tools)
        self._records[plugin_id] = record
        return True, record

    def _build_loaded_record(
        self,
        *,
        manifest_item: DiscoveredPlugin,
        entry: PluginStateEntry,
        tools: list[PluginBoundTool],
    ) -> PluginRecord:
        if manifest_item.manifest is None:
            raise RuntimeError(f"Plugin '{manifest_item.plugin_id}' has no parsed manifest.")
        manifest = manifest_item.manifest
        effective = resolve_effective_tier(
            manifest.requested_tier,
            tier_override=entry.tier_override,
            default_floor=self._default_floor,
        )
        for t in tools:
            effective = max_risk_tier(effective, t.risk_tier)
        if (
            tools
            and entry.tier_override == RiskTier.SAFE
            and all(t.risk_tier == RiskTier.SAFE for t in tools)
        ):
            effective = RiskTier.SAFE

        tool_rows = tuple(
            {
                "name": t.name,
                "tier": t.risk_tier.value,
                "description": t.description,
            }
            for t in tools
        )
        return PluginRecord(
            plugin_id=manifest.id,
            name=manifest.name,
            version=manifest.version,
            description=manifest.description,
            author=manifest.author,
            enabled=True,
            status="loaded",
            requested_tier=manifest.requested_tier.value,
            tier_override=entry.tier_override.value if entry.tier_override else "default",
            effective_tier=effective.value,
            permissions=tuple(manifest.permissions),
            tools=tool_rows,
            error=None,
            plugin_dir=str(manifest_item.plugin_dir),
        )

    def _build_active_record_with_error(
        self,
        discovered: DiscoveredPlugin,
        entry: PluginStateEntry,
        active_tools: list[BaseTool],
        error: str,
    ) -> PluginRecord:
        manifest = discovered.manifest
        tier_override_str = entry.tier_override.value if entry.tier_override else "default"
        tool_rows = tuple(
            {
                "name": t.name,
                "tier": t.risk_tier.value,
                "description": t.description,
            }
            for t in active_tools
        )
        effective = self._default_floor
        for t in active_tools:
            effective = max_risk_tier(effective, t.risk_tier)
        if (
            active_tools
            and entry.tier_override == RiskTier.SAFE
            and all(t.risk_tier == RiskTier.SAFE for t in active_tools)
        ):
            effective = RiskTier.SAFE
        return PluginRecord(
            plugin_id=discovered.plugin_id,
            name=manifest.name if manifest else discovered.plugin_id,
            version=manifest.version if manifest else "0.0.0",
            description=manifest.description if manifest else "",
            author=manifest.author if manifest else "",
            enabled=entry.enabled,
            status="error",
            requested_tier=manifest.requested_tier.value if manifest else "confirm",
            tier_override=tier_override_str,
            effective_tier=effective.value,
            permissions=tuple(manifest.permissions) if manifest else (),
            tools=tool_rows,
            error=f"Reload failed (previous tools kept active): {error}",
            plugin_dir=str(discovered.plugin_dir),
        )

    async def _notify_tools_changed(self) -> None:
        if self._on_tools_changed is None:
            return
        res = self._on_tools_changed()
        if inspect.isawaitable(res):
            await res

    async def _publish_error_alert(self, plugin_id: str, error: str) -> None:
        await self._bus.publish(
            SystemAlertEvent(
                level="error",
                message=f"Plugin '{plugin_id}' error: {error}",
                source="plugins.lifecycle",
            )
        )

    async def _emit_updated(
        self,
        operation: Literal["scan", "enable", "disable", "reload", "tier_change"],
        plugin_id: str | None,
        error: str | None,
    ) -> None:
        await self._bus.publish(
            PluginsUpdatedEvent(
                operation=operation,
                plugin_id=plugin_id,
                loaded_count=self.loaded_count(),
                error=error,
                source="plugins.lifecycle",
            )
        )

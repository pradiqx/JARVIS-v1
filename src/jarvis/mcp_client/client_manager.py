"""Persistent fault-isolated MCP client connection pool and live ToolRegistry sync."""

from __future__ import annotations

import asyncio
import contextlib
import inspect
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, Protocol

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

from jarvis.config.logging_setup import get_logger
from jarvis.config.settings import JarvisSettings
from jarvis.core.event_bus import EventBus
from jarvis.core.events import MCPUpdatedEvent, SystemAlertEvent
from jarvis.mcp_client.adapter import (
    MCPToolAdapter,
    MCPToolDescriptor,
    make_mcp_tool_name,
)
from jarvis.mcp_client.config import (
    MCPConfigStore,
    MCPServerConfig,
    build_safe_stdio_env,
    expand_http_headers,
    redact_endpoint_summary,
)
from jarvis.security.tiers import RiskTier
from jarvis.tools.base import ToolResult
from jarvis.tools.registry import ToolRegistry

logger = get_logger("jarvis.mcp_client.manager")

MCPStatus = Literal["disabled", "connecting", "connected", "error"]
ToolsChangedHook = Callable[[], Awaitable[None] | None]


class MCPSessionProtocol(Protocol):
    """Minimal MCP ClientSession surface required by MCPClientManager."""

    async def initialize(self) -> Any: ...

    async def list_tools(self, *, params: Any = None) -> Any: ...

    async def call_tool(
        self,
        name: str,
        arguments: dict[str, Any] | None = None,
        read_timeout_seconds: float | None = None,
    ) -> Any: ...


SessionFactory = Callable[
    [MCPServerConfig, JarvisSettings], contextlib.AbstractAsyncContextManager[MCPSessionProtocol]
]


@dataclass(frozen=True)
class MCPServerRecord:
    """Immutable status snapshot exposed to Command Center HUD, CLI, and tests."""

    server_id: str
    name: str
    transport: Literal["stdio", "streamable-http"]
    enabled: bool
    status: MCPStatus
    risk_tier: str
    tool_prefix: str
    endpoint_summary: str
    tools: tuple[dict[str, str], ...]
    tool_count: int
    error: str | None
    last_connected_utc: str | None
    config: MCPServerConfig


@dataclass
class _ServerRuntime:
    config: MCPServerConfig
    session: MCPSessionProtocol | None = None
    task: asyncio.Task[None] | None = None
    ready_event: asyncio.Event = field(default_factory=asyncio.Event)
    stop_event: asyncio.Event = field(default_factory=asyncio.Event)
    connect_error: Exception | None = None
    status: MCPStatus = "disabled"
    error_message: str | None = None
    tools_meta: tuple[dict[str, str], ...] = ()
    last_connected_utc: str | None = None


def _default_session_factory(
    cfg: MCPServerConfig,
    settings: JarvisSettings,
) -> contextlib.AbstractAsyncContextManager[MCPSessionProtocol]:
    @asynccontextmanager
    async def _ctx() -> AsyncIterator[MCPSessionProtocol]:
        env_file = settings.env_file_path
        dpapi_path = settings.secrets_dpapi_path
        async with AsyncExitStack() as stack:
            if cfg.transport == "stdio":
                if cfg.command is None:
                    raise ValueError(f"Stdio MCP server '{cfg.id}' requires 'command'.")
                params = StdioServerParameters(
                    command=cfg.command,
                    args=list(cfg.args),
                    env=build_safe_stdio_env(cfg.env, env_file=env_file, dpapi_path=dpapi_path),
                    cwd=cfg.cwd,
                )
                read_stream, write_stream = await stack.enter_async_context(stdio_client(params))
            else:
                if cfg.url is None:
                    raise ValueError(f"HTTP MCP server '{cfg.id}' requires 'url'.")
                headers = expand_http_headers(cfg.headers, env_file=env_file, dpapi_path=dpapi_path)
                http_client = create_mcp_http_client(headers=headers or None)
                await stack.enter_async_context(http_client)
                read_stream, write_stream = await stack.enter_async_context(
                    streamable_http_client(cfg.url, http_client=http_client)
                )

            session = await stack.enter_async_context(
                ClientSession(
                    read_stream,
                    write_stream,
                    read_timeout_seconds=cfg.timeout_seconds,
                )
            )
            await session.initialize()
            yield session

    return _ctx()


def _format_mcp_connection_error(server_id: str, exc: Exception) -> str:
    err_text = str(exc).strip() or exc.__class__.__name__
    lowered = err_text.lower()
    if "4551" in lowered or "application control" in lowered:
        return (
            f"{err_text} — Blocked by Windows Application Control (WinError 4551). "
            f"Disable '{server_id}' or configure a signed binary in data/mcp_servers.json."
        )
    return err_text


def _extract_tool_descriptors(list_result: Any) -> list[MCPToolDescriptor]:
    tools = getattr(list_result, "tools", None) or []
    descriptors: list[MCPToolDescriptor] = []
    for item in tools:
        raw_schema = getattr(item, "input_schema", None)
        if raw_schema is None:
            raw_schema = getattr(item, "inputSchema", None)
        schema_dict = dict(raw_schema) if isinstance(raw_schema, dict) else {}
        descriptors.append(
            MCPToolDescriptor(
                name=str(getattr(item, "name", "")),
                description=str(getattr(item, "description", "") or ""),
                input_schema=schema_dict,
            )
        )
    return descriptors


class MCPClientManager:
    """Manages persistent MCP connections, ToolRegistry adapters, and live hot-reload."""

    def __init__(
        self,
        *,
        settings: JarvisSettings,
        registry: ToolRegistry,
        event_bus: EventBus,
        config_store: MCPConfigStore | None = None,
        session_factory: SessionFactory | None = None,
        on_tools_changed: ToolsChangedHook | None = None,
    ) -> None:
        self._settings = settings
        self._registry = registry
        self._bus = event_bus
        self._store = config_store or MCPConfigStore(settings.mcp_config_path)
        self._session_factory = session_factory or _default_session_factory
        self._on_tools_changed = on_tools_changed

        self._configs: dict[str, MCPServerConfig] = self._store.load()
        self._runtimes: dict[str, _ServerRuntime] = {}
        self._server_tools: dict[str, list[str]] = {}
        self._lock = asyncio.Lock()

    @property
    def config_path(self) -> Path:
        """Path to persisted data/mcp_servers.json."""
        return self._store.path

    def set_on_tools_changed(self, callback: ToolsChangedHook | None) -> None:
        """Attach or update async hook invoked when registered MCP tools change."""
        self._on_tools_changed = callback

    def _effective_tier(self, cfg: MCPServerConfig) -> RiskTier:
        if cfg.risk_tier is not None:
            return cfg.risk_tier
        return RiskTier(self._settings.security.default_external_mcp_tier)

    def list_servers(self) -> list[MCPServerRecord]:
        """Return all configured MCP server snapshots sorted by server_id."""
        return [self._build_record(self._configs[sid]) for sid in sorted(self._configs)]

    def get_server(self, server_id: str) -> MCPServerRecord | None:
        """Return snapshot for one server_id if configured."""
        cfg = self._configs.get(server_id)
        return self._build_record(cfg) if cfg is not None else None

    def connected_count(self) -> int:
        """Count currently connected MCP servers."""
        return sum(1 for rt in self._runtimes.values() if rt.status == "connected")

    def registered_tool_count(self) -> int:
        """Count active MCP tools registered across all servers."""
        return sum(len(names) for names in self._server_tools.values())

    async def startup_connect(self) -> list[MCPServerRecord]:
        """Load data/mcp_servers.json and connect enabled servers with fault isolation."""
        async with self._lock:
            self._configs = self._store.load()
            for stale_id in list(self._runtimes):
                if stale_id not in self._configs:
                    await self._disconnect_server_unlocked(stale_id)

            for sid in sorted(self._configs):
                cfg = self._configs[sid]
                if cfg.enabled:
                    await self._connect_server_unlocked(cfg)
                else:
                    await self._disconnect_server_unlocked(sid)
                    self._runtimes[sid] = _ServerRuntime(config=cfg, status="disabled")

            await self._notify_tools_changed()
            await self._emit_updated("scan", None, None)
            return self.list_servers()

    async def scan(self) -> list[MCPServerRecord]:
        """Refresh snapshots from memory/config without tearing down active connections."""
        async with self._lock:
            if not self._configs and self._store.path.exists():
                self._configs = self._store.load()
            records = self.list_servers()
            await self._emit_updated("scan", None, None)
            return records

    async def add_or_update_server(self, cfg: MCPServerConfig) -> MCPServerRecord:
        """Persist a new or updated MCP server config and connect immediately if enabled."""
        async with self._lock:
            is_new = cfg.id not in self._configs
            await self._disconnect_server_unlocked(cfg.id)
            self._configs[cfg.id] = cfg
            self._store.save(self._configs)

            if cfg.enabled:
                await self._connect_server_unlocked(cfg)
            else:
                self._runtimes[cfg.id] = _ServerRuntime(config=cfg, status="disabled")

            await self._notify_tools_changed()
            rec = self._build_record(cfg)
            await self._emit_updated("add" if is_new else "update", cfg.id, rec.error)
            return rec

    async def remove_server(self, server_id: str) -> bool:
        """Disconnect, unregister tools, and delete a configured MCP server."""
        async with self._lock:
            if server_id not in self._configs:
                return False
            removed_tools = await self._disconnect_server_unlocked(server_id)
            self._runtimes.pop(server_id, None)
            self._configs.pop(server_id, None)
            self._store.save(self._configs)
            if removed_tools:
                await self._notify_tools_changed()
            await self._emit_updated("remove", server_id, None)
            return True

    async def enable_server(self, server_id: str) -> MCPServerRecord:
        """Enable a configured MCP server, connect, and hot-reload tools."""
        async with self._lock:
            cfg = self._require_config(server_id)
            updated = cfg.model_copy(update={"enabled": True})
            self._configs[server_id] = updated
            self._store.save(self._configs)

            await self._connect_server_unlocked(updated)
            await self._notify_tools_changed()
            rec = self._build_record(updated)
            await self._emit_updated("enable", server_id, rec.error)
            return rec

    async def disable_server(self, server_id: str) -> MCPServerRecord:
        """Disable an MCP server, tear down its session, and unregister its tools."""
        async with self._lock:
            cfg = self._require_config(server_id)
            updated = cfg.model_copy(update={"enabled": False})
            self._configs[server_id] = updated
            self._store.save(self._configs)

            removed_tools = await self._disconnect_server_unlocked(server_id)
            self._runtimes[server_id] = _ServerRuntime(config=updated, status="disabled")
            if removed_tools:
                await self._notify_tools_changed()
            await self._emit_updated("disable", server_id, None)
            return self._build_record(updated)

    async def reconnect_server(self, server_id: str) -> MCPServerRecord:
        """Reconnect an MCP server and refresh its exposed tools live."""
        async with self._lock:
            cfg = self._require_config(server_id)
            if not cfg.enabled:
                cfg = cfg.model_copy(update={"enabled": True})
                self._configs[server_id] = cfg
                self._store.save(self._configs)
            await self._disconnect_server_unlocked(server_id)
            await self._connect_server_unlocked(cfg)
            await self._notify_tools_changed()
            rec = self._build_record(cfg)
            await self._emit_updated("reconnect", server_id, rec.error)
            return rec

    async def set_server_tier(self, server_id: str, risk_tier: RiskTier | str) -> MCPServerRecord:
        """Update per-server trust tier ('safe', 'confirm', or 'restricted')."""
        parsed = (
            risk_tier if isinstance(risk_tier, RiskTier) else RiskTier(risk_tier.strip().lower())
        )
        async with self._lock:
            cfg = self._require_config(server_id)
            updated = cfg.model_copy(update={"risk_tier": parsed})
            self._configs[server_id] = updated
            self._store.save(self._configs)

            # Update live adapters cleanly without dropping the MCP transport
            for tool_name in self._server_tools.get(server_id, []):
                existing = self._registry.get(tool_name)
                if isinstance(existing, MCPToolAdapter):
                    existing.risk_tier = parsed
            rt = self._runtimes.get(server_id)
            if rt is not None:
                rt.config = updated
                if rt.tools_meta:
                    rt.tools_meta = tuple({**meta, "tier": parsed.value} for meta in rt.tools_meta)

            rec = self._build_record(updated)
            await self._emit_updated("tier_change", server_id, None)
            return rec

    async def reload_all(self) -> list[MCPServerRecord]:
        """Reload data/mcp_servers.json and reconnect all enabled MCP servers."""
        async with self._lock:
            self._configs = self._store.load()
            for sid in list(self._runtimes):
                await self._disconnect_server_unlocked(sid)
                if sid not in self._configs:
                    self._runtimes.pop(sid, None)

            for sid in sorted(self._configs):
                cfg = self._configs[sid]
                if cfg.enabled:
                    await self._connect_server_unlocked(cfg)
                else:
                    self._runtimes[sid] = _ServerRuntime(config=cfg, status="disabled")

            await self._notify_tools_changed()
            await self._emit_updated("reconnect", None, None)
            return self.list_servers()

    async def disconnect_all(self) -> None:
        """Cleanly close all persistent MCP sessions and unregister MCP tools."""
        async with self._lock:
            for sid in list(self._runtimes):
                await self._disconnect_server_unlocked(sid)
            self._runtimes.clear()

    async def call_tool(
        self,
        server_id: str,
        remote_name: str,
        arguments: dict[str, Any],
    ) -> Any:
        """Invoke a remote MCP tool on an active session with timeout and fault isolation."""
        rt = self._runtimes.get(server_id)
        if rt is None or rt.session is None or rt.status != "connected":
            return ToolResult(
                success=False,
                error=f"MCP server '{server_id}' is not connected.",
            )
        timeout_s = float(rt.config.timeout_seconds or self._settings.mcp.tool_timeout_seconds)
        try:
            async with asyncio.timeout(timeout_s):
                return await rt.session.call_tool(
                    remote_name,
                    arguments=arguments,
                    read_timeout_seconds=timeout_s,
                )
        except TimeoutError:
            return ToolResult(
                success=False,
                error=f"MCP tool '{remote_name}' on '{server_id}' timed out after {timeout_s}s.",
            )
        except Exception as exc:
            err_msg = str(exc)
            logger.warning(
                "mcp_tool_call_failed",
                server_id=server_id,
                tool_name=remote_name,
                error=err_msg,
            )
            if rt.stop_event.is_set() or any(
                marker in err_msg.lower()
                for marker in ("closed", "broken pipe", "eof", "connection", "stream")
            ):
                rt.status = "error"
                rt.error_message = err_msg
                await self._emit_updated("error", server_id, err_msg)
            return ToolResult(success=False, error=f"MCP call failed: {err_msg}")

    def _require_config(self, server_id: str) -> MCPServerConfig:
        cfg = self._configs.get(server_id)
        if cfg is None:
            raise KeyError(f"MCP server '{server_id}' is not configured.")
        return cfg

    async def _run_server_worker(self, cfg: MCPServerConfig, runtime: _ServerRuntime) -> None:
        """Owns the server transport AsyncExitStack from enter through exit in ONE task."""
        try:
            async with self._session_factory(cfg, self._settings) as session:
                runtime.session = session
                descriptors = await self._list_all_tools(session)
                runtime.tools_meta = tuple(
                    {
                        "name": d.name,
                        "description": d.description,
                        "tier": self._effective_tier(cfg).value,
                    }
                    for d in descriptors
                )
                self._register_server_tools_unlocked(cfg, descriptors, runtime)
                runtime.status = "connected"
                runtime.error_message = None
                runtime.last_connected_utc = datetime.now(UTC).isoformat()
                runtime.ready_event.set()
                await runtime.stop_event.wait()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            formatted_err = _format_mcp_connection_error(cfg.id, exc)
            runtime.connect_error = RuntimeError(formatted_err)
            runtime.status = "error"
            runtime.error_message = formatted_err
            runtime.ready_event.set()
            logger.warning("mcp_server_session_error", server_id=cfg.id, error=formatted_err)
        finally:
            runtime.session = None

    async def _list_all_tools(self, session: MCPSessionProtocol) -> list[MCPToolDescriptor]:
        all_tools: list[MCPToolDescriptor] = []
        cursor: str | None = None
        for _ in range(25):
            if cursor is None:
                res = await session.list_tools()
            else:
                res = await session.list_tools(params={"cursor": cursor})
            all_tools.extend(_extract_tool_descriptors(res))
            next_cursor = getattr(res, "next_cursor", None)
            if not next_cursor:
                break
            cursor = str(next_cursor)
        return all_tools

    def _register_server_tools_unlocked(
        self,
        cfg: MCPServerConfig,
        descriptors: list[MCPToolDescriptor],
        runtime: _ServerRuntime,
    ) -> None:
        self._unregister_server_tools_unlocked(cfg.id)
        existing_names = set(self._registry.tool_names())
        tier = self._effective_tier(cfg)
        registered: list[str] = []
        updated_meta: list[dict[str, str]] = []

        for desc in descriptors:
            jarvis_name = make_mcp_tool_name(cfg.effective_prefix, desc.name, existing_names)
            existing_names.add(jarvis_name)
            adapter = MCPToolAdapter(
                server_id=cfg.id,
                tool_name=jarvis_name,
                descriptor=desc,
                invoker=self.call_tool,
                risk_tier=tier,
                timeout_seconds=cfg.timeout_seconds,
            )
            self._registry.register(adapter)
            registered.append(jarvis_name)
            updated_meta.append(
                {
                    "name": jarvis_name,
                    "remote_name": desc.name,
                    "tier": tier.value,
                    "description": adapter.description,
                }
            )
        self._server_tools[cfg.id] = registered
        runtime.tools_meta = tuple(updated_meta)

    def _unregister_server_tools_unlocked(self, server_id: str) -> bool:
        names = self._server_tools.pop(server_id, [])
        removed = False
        for name in names:
            if self._registry.unregister(name):
                removed = True
        return removed

    async def _connect_server_unlocked(self, cfg: MCPServerConfig) -> None:
        await self._disconnect_server_unlocked(cfg.id)
        runtime = _ServerRuntime(config=cfg, status="connecting")
        self._runtimes[cfg.id] = runtime
        runtime.task = asyncio.create_task(self._run_server_worker(cfg, runtime))

        timeout_s = float(self._settings.mcp.connect_timeout_seconds)
        try:
            async with asyncio.timeout(timeout_s):
                await runtime.ready_event.wait()
        except TimeoutError:
            err = f"Timed out after {timeout_s:.1f}s connecting to MCP server '{cfg.id}'."
            await self._stop_runtime_task(runtime)
            self._unregister_server_tools_unlocked(cfg.id)
            runtime.status = "error"
            runtime.error_message = err
            await self._publish_error_alert(cfg.id, err)
            return

        if runtime.connect_error is not None:
            err = str(runtime.connect_error)
            await self._stop_runtime_task(runtime)
            self._unregister_server_tools_unlocked(cfg.id)
            runtime.status = "error"
            runtime.error_message = err
            await self._publish_error_alert(cfg.id, err)

    async def _disconnect_server_unlocked(self, server_id: str) -> bool:
        removed = self._unregister_server_tools_unlocked(server_id)
        runtime = self._runtimes.get(server_id)
        if runtime is not None:
            await self._stop_runtime_task(runtime)
            runtime.status = "disabled"
        return removed

    async def _stop_runtime_task(self, runtime: _ServerRuntime) -> None:
        runtime.stop_event.set()
        task = runtime.task
        runtime.task = None
        if task is not None and not task.done():
            try:
                async with asyncio.timeout(5.0):
                    await task
            except TimeoutError:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
            except BaseException as exc:
                logger.debug("mcp_server_task_stop_ignored", error=repr(exc))

    def _build_record(self, cfg: MCPServerConfig) -> MCPServerRecord:
        rt = self._runtimes.get(cfg.id)
        status: MCPStatus = (
            rt.status if rt is not None else ("error" if cfg.enabled else "disabled")
        )
        if not cfg.enabled and rt is None:
            status = "disabled"
        tools_meta = rt.tools_meta if rt is not None else ()
        return MCPServerRecord(
            server_id=cfg.id,
            name=cfg.name,
            transport=cfg.transport,
            enabled=cfg.enabled,
            status=status,
            risk_tier=self._effective_tier(cfg).value,
            tool_prefix=cfg.effective_prefix,
            endpoint_summary=redact_endpoint_summary(cfg),
            tools=tools_meta,
            tool_count=len(tools_meta),
            error=rt.error_message if rt is not None else None,
            last_connected_utc=rt.last_connected_utc if rt is not None else None,
            config=cfg,
        )

    async def _notify_tools_changed(self) -> None:
        if self._on_tools_changed is None:
            return
        res = self._on_tools_changed()
        if inspect.isawaitable(res):
            await res

    async def _publish_error_alert(self, server_id: str, error: str) -> None:
        await self._bus.publish(
            SystemAlertEvent(
                level="error",
                message=f"MCP server '{server_id}' error: {error}",
                source="mcp_client.manager",
            )
        )

    async def _emit_updated(
        self,
        operation: Literal[
            "scan",
            "add",
            "update",
            "remove",
            "enable",
            "disable",
            "reconnect",
            "tier_change",
            "error",
        ],
        server_id: str | None,
        error: str | None,
    ) -> None:
        await self._bus.publish(
            MCPUpdatedEvent(
                operation=operation,
                server_id=server_id,
                connected_count=self.connected_count(),
                tool_count=self.registered_tool_count(),
                error=error,
                source="mcp_client.manager",
            )
        )

"""Autonomous GUI state controller, command/ack bridge, persistence, and Swarm runner."""

from __future__ import annotations

import asyncio
import contextlib
import copy
import json
import os
import tempfile
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import httpx
from google import genai
from google.genai import types

from jarvis.config.logging_setup import get_logger
from jarvis.core.grounding import grounding_temperature
from jarvis.tools.base import ToolCallPayload
from jarvis.tools.builtin.gui_control import PROTECTED_SUBSTRINGS, is_protected_target

if TYPE_CHECKING:
    from jarvis.config.settings import JarvisSettings

logger = get_logger("jarvis.web.gui_controller")

MAX_WIDGETS = 32
MAX_SWARM_CONCURRENCY = 4
MAX_SWARM_TASKS = 40
MAX_SWARM_SPAWN_BATCH = 16

WIDGET_TYPES = ("note", "kpi", "list", "table", "progress", "alert", "markdown")
WIDGET_TONES = ("neutral", "active", "warning", "error", "ok")
WORKSPACE_TABS = ("home", "command", "systems", "activity")
COMMAND_SECTIONS = ("chat", "workspace", "tools")
ACTIVITY_SECTIONS = ("approvals", "schedules", "activity", "settings")
SPATIAL_PANEL_IDS = (
    "system",
    "roster",
    "approvals",
    "activity",
    "chat",
    "workspace",
    "tools",
    "audio",
    "pc",
    "screen",
    "extensions",
    "apps",
    "schedules",
    "telemetry",
    "settings",
)
SPATIAL_SLOTS = ("left", "right", "bottom", "float")
HUD_PALETTES = ("ember", "cyan", "blue", "ice")

BroadcastFn = Callable[[str, dict[str, Any]], Awaitable[None]]
ClientCountFn = Callable[[], int]
LlmRunnerFn = Callable[[str], Awaitable[str]]


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _clamp_int(val: Any, low: int, high: int, default: int) -> int:
    try:
        parsed = round(float(val))
    except (TypeError, ValueError):
        return default
    return max(low, min(high, parsed))


def _clamp_widget_geometry(
    *,
    x: Any = None,
    y: Any = None,
    w: Any = None,
    h: Any = None,
    index: int = 0,
) -> tuple[int, int, int, int]:
    default_x = 40 + (index % 4) * 32
    default_y = 80 + (index % 4) * 32
    cx = _clamp_int(x, 0, 1600, default_x)
    cy = _clamp_int(y, 0, 1200, default_y)
    cw = _clamp_int(w, 180, 960, 320)
    ch = _clamp_int(h, 120, 720, 200)
    return (cx, cy, cw, ch)


def _default_layout() -> dict[str, Any]:
    return {
        "active_tab": "home",
        "command_section": "chat",
        "activity_section": "approvals",
        "order": {},
        "spans": {},
        "hidden": [],
        "pinned": [],
        "open_panels": [],
        "panel_slots": {},
    }


def _sanitize_layout(raw: Any) -> dict[str, Any]:
    base = _default_layout()
    if not isinstance(raw, dict):
        return base
    tab = str(raw.get("active_tab") or "").strip().lower()
    if tab in WORKSPACE_TABS:
        base["active_tab"] = tab
    cmd_sec = str(raw.get("command_section") or "").strip().lower()
    if cmd_sec in COMMAND_SECTIONS:
        base["command_section"] = cmd_sec
    act_sec = str(raw.get("activity_section") or "").strip().lower()
    if act_sec in ACTIVITY_SECTIONS:
        base["activity_section"] = act_sec

    raw_order = raw.get("order")
    if isinstance(raw_order, dict):
        clean_order: dict[str, list[str]] = {}
        for section, items in raw_order.items():
            sec = str(section).strip()
            if not sec or not isinstance(items, list):
                continue
            deduped: list[str] = []
            for item in items:
                item_id = str(item).strip()
                if item_id and item_id not in deduped:
                    deduped.append(item_id)
            if deduped:
                clean_order[sec] = deduped
        base["order"] = clean_order

    raw_spans = raw.get("spans")
    if isinstance(raw_spans, dict):
        clean_spans: dict[str, int] = {}
        for item_id, span in raw_spans.items():
            key = str(item_id).strip()
            if key:
                clean_spans[key] = _clamp_int(span, 1, 3, 1)
        base["spans"] = clean_spans

    for key in ("hidden", "pinned"):
        raw_list = raw.get(key)
        if isinstance(raw_list, list):
            deduped_ids: list[str] = []
            for item in raw_list:
                item_id = str(item).strip()
                if item_id and item_id not in deduped_ids:
                    deduped_ids.append(item_id)
            base[key] = deduped_ids

    raw_panels = raw.get("open_panels")
    if isinstance(raw_panels, list):
        clean_panels: list[str] = []
        for item in raw_panels:
            pid = str(item).strip().lower()
            if pid in SPATIAL_PANEL_IDS and pid not in clean_panels:
                clean_panels.append(pid)
        base["open_panels"] = clean_panels

    raw_slots = raw.get("panel_slots")
    if isinstance(raw_slots, dict):
        clean_slots: dict[str, str] = {}
        for k, v in raw_slots.items():
            pid = str(k).strip().lower()
            slot = str(v).strip().lower()
            if pid in SPATIAL_PANEL_IDS and slot in SPATIAL_SLOTS:
                clean_slots[pid] = slot
        base["panel_slots"] = clean_slots
    return base


def _sanitize_widget(raw: Any, index: int = 0) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    wtype = str(raw.get("widget_type") or "").strip().lower()
    if wtype not in WIDGET_TYPES:
        return None
    wid = str(raw.get("id") or f"w_{uuid4().hex[:8]}").strip() or f"w_{uuid4().hex[:8]}"
    title = str(raw.get("title") or wtype.capitalize()).strip()[:120]
    data = copy.deepcopy(raw.get("data")) if isinstance(raw.get("data"), dict) else {}
    tone = str(raw.get("tone") or "neutral").strip().lower()
    if tone not in WIDGET_TONES:
        tone = "neutral"
    cx, cy, cw, ch = _clamp_widget_geometry(
        x=raw.get("x"),
        y=raw.get("y"),
        w=raw.get("w"),
        h=raw.get("h"),
        index=index,
    )
    now = _now_iso()
    return {
        "id": wid,
        "widget_type": wtype,
        "title": title,
        "data": data,
        "x": cx,
        "y": cy,
        "w": cw,
        "h": ch,
        "tone": tone,
        "pinned": bool(raw.get("pinned", False)),
        "minimized": bool(raw.get("minimized", False)),
        "created_at": str(raw.get("created_at") or now),
        "updated_at": str(raw.get("updated_at") or now),
    }


def _sanitize_client_state(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {}
    clean = copy.deepcopy(payload)
    elements = clean.get("elements")
    if isinstance(elements, list):
        safe_elements: list[dict[str, Any]] = []
        for el in elements[:200]:
            if not isinstance(el, dict):
                continue
            item = dict(el)
            el_type = str(item.get("type") or "").strip().lower()
            el_id = str(item.get("id") or "").strip().lower()
            if el_type == "password" or "password" in el_id or "secret" in el_id:
                item["value"] = ""
            safe_elements.append(item)
        clean["elements"] = safe_elements
    return clean


class GuiAutonomousController:
    """Manages persistent GUI layout, widgets, WS command/ack, and parallel Swarm tasks."""

    def __init__(
        self,
        state_path: Path,
        *,
        max_concurrent: int = MAX_SWARM_CONCURRENCY,
        broadcast_fn: BroadcastFn | None = None,
        client_count_fn: ClientCountFn | None = None,
        tool_executor: Any | None = None,
        llm_runner: LlmRunnerFn | None = None,
        settings: JarvisSettings | None = None,
    ) -> None:
        self._state_path = Path(state_path)
        self._broadcast_fn = broadcast_fn
        self._client_count_fn = client_count_fn
        self._tool_executor = tool_executor
        self._llm_runner = llm_runner
        self._settings = settings

        self._paused: bool = False
        self._layout: dict[str, Any] = _default_layout()
        self._widgets: list[dict[str, Any]] = []
        self._live_client_state: dict[str, Any] = {}
        self._pending_acks: dict[str, asyncio.Future[dict[str, Any]]] = {}

        self._max_concurrent = max(1, int(max_concurrent))
        self._swarm_semaphore = asyncio.Semaphore(self._max_concurrent)
        self._swarm_tasks: dict[str, dict[str, Any]] = {}
        self._swarm_specs: dict[str, dict[str, Any]] = {}
        self._swarm_handles: dict[str, asyncio.Task[None]] = {}

        self._load_state()

    def set_broadcast_fn(self, fn: BroadcastFn | None) -> None:
        """Attach WebSocket broadcast callback."""
        self._broadcast_fn = fn

    def set_client_count_fn(self, fn: ClientCountFn | None) -> None:
        """Attach callback returning the active WebSocket client count."""
        self._client_count_fn = fn

    def set_tool_executor(self, tool_executor: Any | None) -> None:
        """Attach guarded ToolExecutor used by Swarm `kind='tool'` tasks."""
        self._tool_executor = tool_executor

    def set_llm_runner(self, llm_runner: LlmRunnerFn | None) -> None:
        """Attach async LLM callback used by Swarm `kind='llm'` tasks."""
        self._llm_runner = llm_runner

    def set_settings(self, settings: JarvisSettings | None) -> None:
        """Attach runtime settings used by the default Gemini/Ollama LLM runner."""
        self._settings = settings

    @property
    def state_path(self) -> Path:
        return self._state_path

    @property
    def paused(self) -> bool:
        return self._paused

    @property
    def client_count(self) -> int:
        if self._client_count_fn is None:
            return 0
        try:
            return max(0, int(self._client_count_fn()))
        except Exception:
            return 0

    @property
    def has_custom_layout(self) -> bool:
        return bool(
            self._layout["order"]
            or self._layout["spans"]
            or self._layout["hidden"]
            or self._layout["pinned"]
            or self._layout["open_panels"]
            or self._widgets
        )

    def _load_state(self) -> None:
        if not self._state_path.exists():
            return
        try:
            raw = json.loads(self._state_path.read_text(encoding="utf-8"))
        except Exception as exc:
            logger.warning("gui_state_load_ignored", path=str(self._state_path), error=str(exc))
            return
        if not isinstance(raw, dict):
            return
        self._paused = bool(raw.get("paused", False))
        self._layout = _sanitize_layout(raw.get("layout"))
        raw_widgets = raw.get("widgets")
        loaded_widgets: list[dict[str, Any]] = []
        if isinstance(raw_widgets, list):
            for idx, item in enumerate(raw_widgets[:MAX_WIDGETS]):
                clean = _sanitize_widget(item, index=idx)
                if clean is not None:
                    loaded_widgets.append(clean)
        self._widgets = loaded_widgets

    def _save_state(self) -> None:
        payload = {
            "paused": self._paused,
            "layout": self._layout,
            "widgets": self._widgets,
        }
        try:
            self._state_path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(
                prefix=".gui_state_",
                suffix=".tmp",
                dir=str(self._state_path.parent),
            )
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    json.dump(payload, fh, indent=2, ensure_ascii=False)
                os.replace(tmp_name, self._state_path)
            except Exception:
                with contextlib.suppress(OSError):
                    os.unlink(tmp_name)
                raise
        except Exception as exc:
            logger.warning("gui_state_save_failed", path=str(self._state_path), error=str(exc))

    def get_state(self) -> dict[str, Any]:
        """Return exact GuiStateSnapshot dictionary."""
        return {
            "paused": self._paused,
            "has_custom_layout": self.has_custom_layout,
            "layout": {
                "active_tab": self._layout["active_tab"],
                "command_section": self._layout["command_section"],
                "activity_section": self._layout["activity_section"],
                "order": {k: list(v) for k, v in self._layout["order"].items()},
                "spans": dict(self._layout["spans"]),
                "hidden": list(self._layout["hidden"]),
                "pinned": list(self._layout["pinned"]),
                "open_panels": list(self._layout.get("open_panels", [])),
                "panel_slots": dict(self._layout.get("panel_slots", {})),
            },
            "widgets": copy.deepcopy(self._widgets),
            "swarm_tasks": [copy.deepcopy(t) for t in self._swarm_tasks.values()],
            "client_count": self.client_count,
            "live_client_state": copy.deepcopy(self._live_client_state),
        }

    async def emit_state(self) -> None:
        """Broadcast latest `gui_state` snapshot over WebSocket if connected."""
        if self._broadcast_fn is None:
            return
        try:
            await self._broadcast_fn("gui_state", self.get_state())
        except Exception as exc:
            logger.debug("gui_state_broadcast_failed", error=repr(exc))

    def update_client_state(self, payload: dict[str, Any]) -> None:
        """Store latest DOM/navigation report received from the frontend client."""
        self._live_client_state = _sanitize_client_state(payload)

    def resolve_ack(
        self,
        cmd_id: str,
        ok: bool,
        detail: str = "",
        data: dict[str, Any] | None = None,
    ) -> bool:
        """Resolve a pending `gui_cmd` future from a WS `gui_ack` frame."""
        key = str(cmd_id or "").strip()
        if not key:
            return False
        fut = self._pending_acks.pop(key, None)
        if fut is None or fut.done():
            return False
        result: dict[str, Any] = {
            "ok": bool(ok),
            "detail": str(detail or ""),
        }
        if isinstance(data, dict):
            result["data"] = copy.deepcopy(data)
        fut.set_result(result)
        return True

    async def dispatch_client_command(
        self,
        action: str,
        args: dict[str, Any] | None = None,
        *,
        timeout_s: float = 3.0,
    ) -> dict[str, Any]:
        """Broadcast a `gui_cmd` frame and await matching `gui_ack` response."""
        if self._broadcast_fn is None or self.client_count <= 0:
            return {"ok": False, "detail": "No GUI client connected."}
        cmd_id = f"cmd_{uuid4().hex[:12]}"
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._pending_acks[cmd_id] = fut
        try:
            await self._broadcast_fn(
                "gui_cmd",
                {"cmd_id": cmd_id, "action": str(action), "args": dict(args or {})},
            )
            return await asyncio.wait_for(fut, timeout=timeout_s)
        except TimeoutError:
            return {"ok": False, "detail": f"Timed out waiting for GUI ack ({action})."}
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            return {"ok": False, "detail": f"GUI command dispatch failed: {exc}"}
        finally:
            self._pending_acks.pop(cmd_id, None)

    async def send_toast(self, message: str, tone: str = "neutral") -> dict[str, Any]:
        """Emit a toast alert directly over the existing WebSocket `alert` channel."""
        clean_msg = str(message or "").strip()[:400]
        if not clean_msg:
            return {"ok": False, "error": "Toast message cannot be empty."}
        level_map = {
            "neutral": "info",
            "active": "info",
            "ok": "success",
            "warning": "warning",
            "error": "error",
        }
        level = level_map.get(str(tone or "neutral").strip().lower(), "info")
        if self._broadcast_fn is not None:
            with contextlib.suppress(Exception):
                await self._broadcast_fn(
                    "alert", {"level": level, "message": clean_msg, "source": "gui_control"}
                )
        return {"ok": True, "level": level, "message": clean_msg}

    # ---- Pause Kill-Switch ----
    async def set_paused(self, paused: bool) -> dict[str, Any]:
        self._paused = bool(paused)
        self._save_state()
        await self.emit_state()
        return {"ok": True, "paused": self._paused}

    # ---- Navigation & Layout CRUD ----
    async def navigate(
        self,
        *,
        tab: str | None = None,
        command_section: str | None = None,
        activity_section: str | None = None,
        dispatch: bool = True,
    ) -> dict[str, Any]:
        updated: dict[str, str] = {}
        if tab is not None:
            clean_tab = str(tab).strip().lower()
            if clean_tab not in WORKSPACE_TABS:
                return {"ok": False, "error": f"Invalid tab '{tab}'. Use {WORKSPACE_TABS}."}
            self._layout["active_tab"] = clean_tab
            updated["tab"] = clean_tab
        if command_section is not None:
            clean_cmd = str(command_section).strip().lower()
            if clean_cmd not in COMMAND_SECTIONS:
                return {
                    "ok": False,
                    "error": f"Invalid command_section '{command_section}'.",
                }
            self._layout["command_section"] = clean_cmd
            updated["command_section"] = clean_cmd
        if activity_section is not None:
            clean_act = str(activity_section).strip().lower()
            if clean_act not in ACTIVITY_SECTIONS:
                return {
                    "ok": False,
                    "error": f"Invalid activity_section '{activity_section}'.",
                }
            self._layout["activity_section"] = clean_act
            updated["activity_section"] = clean_act
        if not updated:
            return {"ok": False, "error": "Provide tab, command_section, or activity_section."}

        self._save_state()
        await self.emit_state()
        ack: dict[str, Any] | None = None
        if dispatch and self.client_count > 0:
            ack = await self.dispatch_client_command("navigate", updated)
        return {"ok": True, "updated": updated, "ack": ack}

    async def layout_move(
        self, section: str, item_id: str, position: int | str
    ) -> dict[str, Any]:
        sec = str(section or "home").strip().lower()
        clean_id = str(item_id or "").strip()
        if not clean_id:
            return {"ok": False, "error": "item_id is required for layout_move."}
        if is_protected_target(clean_id):
            return {"ok": False, "error": "Action blocked: target is protected."}

        order_list = list(self._layout["order"].get(sec, []))
        if clean_id in order_list:
            cur_idx = order_list.index(clean_id)
            order_list.pop(cur_idx)
        else:
            cur_idx = len(order_list)

        if isinstance(position, str):
            pos_str = position.strip().lower()
            if pos_str in {"first", "top", "start"}:
                target_idx = 0
            elif pos_str in {"last", "bottom", "end"}:
                target_idx = len(order_list)
            elif pos_str == "up":
                target_idx = max(0, cur_idx - 1)
            elif pos_str == "down":
                target_idx = min(len(order_list), cur_idx + 1)
            else:
                try:
                    target_idx = max(0, min(len(order_list), int(pos_str)))
                except ValueError:
                    return {"ok": False, "error": f"Invalid layout position '{position}'."}
        else:
            target_idx = max(0, min(len(order_list), int(position)))

        order_list.insert(target_idx, clean_id)
        self._layout["order"][sec] = order_list
        self._save_state()
        await self.emit_state()
        return {"ok": True, "section": sec, "order": list(order_list)}

    async def layout_resize(self, item_id: str, span: int) -> dict[str, Any]:
        clean_id = str(item_id or "").strip()
        if not clean_id:
            return {"ok": False, "error": "item_id is required for layout_resize."}
        clamped = _clamp_int(span, 1, 3, 1)
        self._layout["spans"][clean_id] = clamped
        self._save_state()
        await self.emit_state()
        return {"ok": True, "item_id": clean_id, "span": clamped}

    async def layout_hide(self, item_id: str, hidden: bool = True) -> dict[str, Any]:
        clean_id = str(item_id or "").strip()
        if not clean_id:
            return {"ok": False, "error": "item_id is required for layout_hide."}
        if is_protected_target(clean_id):
            return {"ok": False, "error": "Action blocked: target is protected."}
        hidden_list: list[str] = self._layout["hidden"]
        if hidden:
            if clean_id not in hidden_list:
                hidden_list.append(clean_id)
        else:
            self._layout["hidden"] = [x for x in hidden_list if x != clean_id]
        self._save_state()
        await self.emit_state()
        return {"ok": True, "item_id": clean_id, "hidden": bool(hidden)}

    async def layout_pin(self, item_id: str, pinned: bool = True) -> dict[str, Any]:
        clean_id = str(item_id or "").strip()
        if not clean_id:
            return {"ok": False, "error": "item_id is required for layout_pin."}
        pinned_list: list[str] = self._layout["pinned"]
        if pinned:
            if clean_id not in pinned_list:
                pinned_list.append(clean_id)
        else:
            self._layout["pinned"] = [x for x in pinned_list if x != clean_id]
        self._save_state()
        await self.emit_state()
        return {"ok": True, "item_id": clean_id, "pinned": bool(pinned)}

    async def reset_layout(self, *, clear_widgets: bool = True) -> dict[str, Any]:
        self._layout["order"] = {}
        self._layout["spans"] = {}
        self._layout["hidden"] = []
        self._layout["pinned"] = []
        self._layout["open_panels"] = []
        self._layout["panel_slots"] = {}
        if clear_widgets:
            self._widgets = []
        self._save_state()
        await self.emit_state()
        return {"ok": True, "has_custom_layout": self.has_custom_layout}

    # ---- Spatial Stage Panel Summon / Dismiss / Roll Call ----
    async def open_panel(
        self, panel_id: str, slot: str | None = None
    ) -> dict[str, Any]:
        pid = str(panel_id or "").strip().lower()
        if pid not in SPATIAL_PANEL_IDS:
            return {
                "ok": False,
                "error": f"Invalid panel_id '{panel_id}'. Use {SPATIAL_PANEL_IDS}.",
            }
        panels: list[str] = self._layout.setdefault("open_panels", [])
        if pid not in panels:
            panels.append(pid)
        clean_slot: str | None = None
        if slot is not None:
            cand = str(slot).strip().lower()
            if cand not in SPATIAL_SLOTS:
                return {
                    "ok": False,
                    "error": f"Invalid slot '{slot}'. Use {SPATIAL_SLOTS}.",
                }
            self._layout.setdefault("panel_slots", {})[pid] = cand
            clean_slot = cand
        self._save_state()
        await self.emit_state()
        return {
            "ok": True,
            "panel_id": pid,
            "slot": clean_slot or self._layout.get("panel_slots", {}).get(pid),
            "open_panels": list(panels),
        }

    async def close_panel(self, panel_id: str) -> dict[str, Any]:
        pid = str(panel_id or "").strip().lower()
        if not pid:
            return {"ok": False, "error": "panel_id is required for panel_close."}
        panels = [p for p in self._layout.get("open_panels", []) if p != pid]
        self._layout["open_panels"] = panels
        slots = self._layout.get("panel_slots", {})
        if isinstance(slots, dict):
            slots.pop(pid, None)
        self._save_state()
        await self.emit_state()
        return {"ok": True, "panel_id": pid, "open_panels": list(panels)}

    async def clear_stage(self) -> dict[str, Any]:
        self._layout["open_panels"] = []
        self._layout["panel_slots"] = {}
        self._save_state()
        await self.emit_state()
        return {"ok": True, "open_panels": []}

    async def trigger_roll_call(self) -> dict[str, Any]:
        ack: dict[str, Any] | None = None
        if self.client_count > 0:
            ack = await self.dispatch_client_command("roll_call", {})
        return {"ok": True, "ack": ack}

    async def set_palette(self, palette: str) -> dict[str, Any]:
        pal = str(palette or "").strip().lower()
        if pal not in HUD_PALETTES:
            return {
                "ok": False,
                "error": f"Invalid palette '{palette}'. Use {HUD_PALETTES}.",
            }
        if self._settings is not None:
            self._settings.web.theme = pal
        ack: dict[str, Any] | None = None
        if self.client_count > 0:
            ack = await self.dispatch_client_command("set_palette", {"palette": pal})
        return {"ok": True, "palette": pal, "ack": ack}

    async def set_sfx(self, enabled: bool) -> dict[str, Any]:
        flag = bool(enabled)
        if self._settings is not None:
            self._settings.web.hud_sfx_enabled = flag
        ack: dict[str, Any] | None = None
        if self.client_count > 0:
            ack = await self.dispatch_client_command("set_sfx", {"enabled": flag})
        return {"ok": True, "hud_sfx_enabled": flag, "ack": ack}

    # ---- Widget CRUD (max 32, clamped bounds) ----
    def _find_widget(self, widget_id: str) -> dict[str, Any] | None:
        key = str(widget_id or "").strip()
        for widget in self._widgets:
            if widget["id"] == key:
                return widget
        return None

    async def spawn_widget(
        self,
        *,
        widget_type: str,
        title: str,
        data: dict[str, Any] | None = None,
        widget_id: str | None = None,
        x: int | None = None,
        y: int | None = None,
        w: int | None = None,
        h: int | None = None,
        tone: str = "neutral",
        pinned: bool = False,
        minimized: bool = False,
    ) -> dict[str, Any]:
        wtype = str(widget_type or "").strip().lower()
        if wtype not in WIDGET_TYPES:
            return {
                "ok": False,
                "error": f"Invalid widget_type '{widget_type}'. Use {WIDGET_TYPES}.",
            }
        clean_tone = str(tone or "neutral").strip().lower()
        if clean_tone not in WIDGET_TONES:
            clean_tone = "neutral"

        requested_id = str(widget_id).strip() if widget_id and str(widget_id).strip() else ""
        existing = self._find_widget(requested_id) if requested_id else None
        if existing is None and len(self._widgets) >= MAX_WIDGETS:
            return {"ok": False, "error": f"Maximum of {MAX_WIDGETS} widgets reached."}

        now = _now_iso()
        if existing is not None:
            cx, cy, cw, ch = _clamp_widget_geometry(
                x=existing["x"] if x is None else x,
                y=existing["y"] if y is None else y,
                w=existing["w"] if w is None else w,
                h=existing["h"] if h is None else h,
            )
            existing["widget_type"] = wtype
            existing["title"] = str(title or existing["title"]).strip()[:120]
            if isinstance(data, dict):
                existing["data"] = copy.deepcopy(data)
            existing["x"], existing["y"], existing["w"], existing["h"] = cx, cy, cw, ch
            existing["tone"] = clean_tone
            existing["pinned"] = bool(pinned)
            existing["minimized"] = bool(minimized)
            existing["updated_at"] = now
            target = existing
        else:
            cx, cy, cw, ch = _clamp_widget_geometry(
                x=x, y=y, w=w, h=h, index=len(self._widgets)
            )
            target = {
                "id": requested_id or f"w_{uuid4().hex[:8]}",
                "widget_type": wtype,
                "title": str(title or wtype.capitalize()).strip()[:120],
                "data": copy.deepcopy(data) if isinstance(data, dict) else {},
                "x": cx,
                "y": cy,
                "w": cw,
                "h": ch,
                "tone": clean_tone,
                "pinned": bool(pinned),
                "minimized": bool(minimized),
                "created_at": now,
                "updated_at": now,
            }
            self._widgets.append(target)

        self._save_state()
        await self.emit_state()
        return {"ok": True, "widget": copy.deepcopy(target)}

    async def update_widget(
        self,
        widget_id: str,
        *,
        title: str | None = None,
        data: dict[str, Any] | None = None,
        tone: str | None = None,
        pinned: bool | None = None,
        minimized: bool | None = None,
        x: int | None = None,
        y: int | None = None,
        w: int | None = None,
        h: int | None = None,
    ) -> dict[str, Any]:
        widget = self._find_widget(widget_id)
        if widget is None:
            return {"ok": False, "error": f"Widget '{widget_id}' not found."}
        if title is not None:
            widget["title"] = str(title).strip()[:120]
        if data is not None and isinstance(data, dict):
            widget["data"] = copy.deepcopy(data)
        if tone is not None:
            clean_tone = str(tone).strip().lower()
            if clean_tone in WIDGET_TONES:
                widget["tone"] = clean_tone
        if pinned is not None:
            widget["pinned"] = bool(pinned)
        if minimized is not None:
            widget["minimized"] = bool(minimized)
        cx, cy, cw, ch = _clamp_widget_geometry(
            x=widget["x"] if x is None else x,
            y=widget["y"] if y is None else y,
            w=widget["w"] if w is None else w,
            h=widget["h"] if h is None else h,
        )
        widget["x"], widget["y"], widget["w"], widget["h"] = cx, cy, cw, ch
        widget["updated_at"] = _now_iso()
        self._save_state()
        await self.emit_state()
        return {"ok": True, "widget": copy.deepcopy(widget)}

    async def move_widget(self, widget_id: str, x: int, y: int) -> dict[str, Any]:
        return await self.update_widget(widget_id, x=x, y=y)

    async def resize_widget(self, widget_id: str, w: int, h: int) -> dict[str, Any]:
        return await self.update_widget(widget_id, w=w, h=h)

    async def minimize_widget(
        self, widget_id: str, minimized: bool | None = None
    ) -> dict[str, Any]:
        widget = self._find_widget(widget_id)
        if widget is None:
            return {"ok": False, "error": f"Widget '{widget_id}' not found."}
        want = (not widget["minimized"]) if minimized is None else bool(minimized)
        return await self.update_widget(widget_id, minimized=want)

    async def close_widget(self, widget_id: str) -> dict[str, Any]:
        key = str(widget_id or "").strip()
        before = len(self._widgets)
        self._widgets = [w for w in self._widgets if w["id"] != key]
        if len(self._widgets) == before:
            return {"ok": False, "error": f"Widget '{widget_id}' not found."}
        self._save_state()
        await self.emit_state()
        return {"ok": True, "closed": key}

    async def clear_widgets(self) -> dict[str, Any]:
        cleared = len(self._widgets)
        self._widgets = []
        self._save_state()
        await self.emit_state()
        return {"ok": True, "cleared": cleared}

    # ---- Parallel Async Swarm Runner ----
    def _trim_swarm_history(self) -> None:
        if len(self._swarm_tasks) <= MAX_SWARM_TASKS:
            return
        finished_ids = [
            tid
            for tid, task in self._swarm_tasks.items()
            if task["status"] in {"completed", "failed", "cancelled"}
        ]
        while len(self._swarm_tasks) > MAX_SWARM_TASKS and finished_ids:
            drop_id = finished_ids.pop(0)
            self._swarm_tasks.pop(drop_id, None)
            self._swarm_specs.pop(drop_id, None)

    async def _default_llm_runner(self, prompt: str) -> str:
        s = self._settings
        if s is not None and s.has_gemini_api_key and s.gemini_api_key is not None:
            try:
                api_key = s.gemini_api_key.get_secret_value().strip()
                client = genai.Client(
                    api_key=api_key, http_options={"api_version": s.brain.api_version}
                )
                from jarvis.brain.gemini_live import build_gemini_safety_settings

                cfg_kwargs: dict[str, Any] = {
                    "temperature": grounding_temperature(s.brain.grounding_mode)
                }
                safety_settings = build_gemini_safety_settings(s.brain.gemini_safety_mode)
                if safety_settings is not None:
                    cfg_kwargs["safety_settings"] = safety_settings
                resp = await client.aio.models.generate_content(
                    model=s.brain.consolidation_model,
                    contents=prompt,
                    config=types.GenerateContentConfig(**cfg_kwargs),
                )
                text = (getattr(resp, "text", None) or "").strip()
                if text:
                    return text
            except Exception as exc:
                logger.warning("swarm_gemini_fallback_to_ollama", error=repr(exc))

        base_url = (
            s.offline.ollama_base_url if s is not None else "http://127.0.0.1:11434"
        ).rstrip("/")
        model = s.offline.ollama_model if s is not None else "qwen2.5:3b"
        timeout_s = float(s.memory.consolidation_timeout_seconds) if s is not None else 30.0
        temp = grounding_temperature(s.brain.grounding_mode) if s is not None else 0.2
        async with httpx.AsyncClient(timeout=httpx.Timeout(max(timeout_s, 30.0))) as client:
            resp = await client.post(
                f"{base_url}/api/chat",
                json={
                    "model": model,
                    "stream": False,
                    "options": {"temperature": temp},
                    "messages": [{"role": "user", "content": prompt}],
                },
            )
            resp.raise_for_status()
            data = resp.json()
        text = ((data.get("message") or {}).get("content") or "").strip()
        if not text:
            raise RuntimeError("Empty response from Swarm LLM backend.")
        return text

    async def spawn_swarm(self, tasks: list[dict[str, Any]]) -> dict[str, Any]:
        """Queue and execute up to 16 parallel Swarm LLM/tool tasks (max_concurrent=4)."""
        if not isinstance(tasks, list) or not tasks:
            return {"ok": False, "error": "Provide a non-empty list of swarm tasks."}
        if len(tasks) > MAX_SWARM_SPAWN_BATCH:
            return {
                "ok": False,
                "error": f"Maximum {MAX_SWARM_SPAWN_BATCH} tasks per swarm_spawn call.",
            }

        prepared: list[tuple[str, dict[str, Any], dict[str, Any]]] = []
        now = _now_iso()
        for raw in tasks:
            if not isinstance(raw, dict):
                return {"ok": False, "error": "Each swarm task must be an object."}
            kind = str(raw.get("kind") or "").strip().lower()
            if kind not in {"llm", "tool"}:
                return {"ok": False, "error": f"Invalid swarm task kind '{kind}'."}
            if kind == "llm":
                prompt = str(raw.get("prompt") or "").strip()
                if not prompt:
                    return {"ok": False, "error": "Swarm 'llm' task requires a prompt."}
                title = str(raw.get("title") or prompt[:48]).strip()[:120]
                spec: dict[str, Any] = {"kind": "llm", "title": title, "prompt": prompt}
            else:
                tool_name = str(raw.get("tool_name") or "").strip()
                tool_args = raw.get("tool_args")
                if not tool_name:
                    return {"ok": False, "error": "Swarm 'tool' task requires tool_name."}
                if tool_args is None:
                    tool_args = {}
                if not isinstance(tool_args, dict):
                    return {"ok": False, "error": "Swarm 'tool' task tool_args must be an object."}
                if tool_name == "gui_control" and tool_args.get("action") == "swarm_spawn":
                    return {"ok": False, "error": "Recursive swarm_spawn is not allowed."}
                if is_protected_target(str(tool_args.get("target_id") or "")):
                    return {
                        "ok": False,
                        "error": "Action blocked: target is protected.",
                    }
                title = str(raw.get("title") or f"Tool: {tool_name}").strip()[:120]
                spec = {
                    "kind": "tool",
                    "title": title,
                    "tool_name": tool_name,
                    "tool_args": copy.deepcopy(tool_args),
                }
            tid = f"sw_{uuid4().hex[:8]}"
            rec = {
                "id": tid,
                "title": title,
                "kind": kind,
                "status": "queued",
                "progress": 0,
                "status_text": "Queued",
                "result": None,
                "error": None,
                "created_at": now,
                "updated_at": now,
            }
            prepared.append((tid, rec, spec))

        for tid, rec, spec in prepared:
            self._swarm_tasks[tid] = rec
            self._swarm_specs[tid] = spec
        self._trim_swarm_history()
        await self.emit_state()

        for tid, _, _ in prepared:
            self._swarm_handles[tid] = asyncio.create_task(self._run_swarm_task(tid))

        return {
            "ok": True,
            "task_ids": [tid for tid, _, _ in prepared],
            "tasks": [copy.deepcopy(self._swarm_tasks[tid]) for tid, _, _ in prepared],
        }

    async def _run_swarm_task(self, task_id: str) -> None:
        task = self._swarm_tasks.get(task_id)
        spec = self._swarm_specs.get(task_id)
        if task is None or spec is None:
            return
        try:
            async with self._swarm_semaphore:
                if task.get("status") == "cancelled":
                    return
                task["status"] = "running"
                task["progress"] = 15
                task["status_text"] = "Starting..."
                task["updated_at"] = _now_iso()
                await self.emit_state()

                if spec["kind"] == "llm":
                    task["progress"] = 35
                    task["status_text"] = "Generating..."
                    task["updated_at"] = _now_iso()
                    await self.emit_state()
                    runner = self._llm_runner or self._default_llm_runner
                    output = await runner(spec["prompt"])
                    task["status"] = "completed"
                    task["progress"] = 100
                    task["status_text"] = "Done"
                    task["result"] = output
                    task["error"] = None
                else:
                    if self._tool_executor is None:
                        raise RuntimeError(
                            "ToolExecutor is not attached to GuiAutonomousController."
                        )
                    tool_name = spec["tool_name"]
                    task["progress"] = 35
                    task["status_text"] = f"Running {tool_name}..."
                    task["updated_at"] = _now_iso()
                    await self.emit_state()
                    call = ToolCallPayload(
                        call_id=f"swarm-{task_id}",
                        name=tool_name,
                        args=copy.deepcopy(spec["tool_args"]),
                    )
                    results = await self._tool_executor.execute_batch([call])
                    payload = (
                        copy.deepcopy(results[0].response)
                        if results
                        else {"success": False, "error": "No result returned."}
                    )
                    if payload.get("success") is False:
                        task["status"] = "failed"
                        task["progress"] = 100
                        task["status_text"] = "Failed"
                        task["result"] = payload
                        task["error"] = str(payload.get("error") or "Tool execution failed.")
                    else:
                        task["status"] = "completed"
                        task["progress"] = 100
                        task["status_text"] = "Done"
                        task["result"] = payload
                        task["error"] = None
                task["updated_at"] = _now_iso()
                await self.emit_state()
        except asyncio.CancelledError:
            task["status"] = "cancelled"
            task["status_text"] = "Cancelled"
            task["updated_at"] = _now_iso()
            await self.emit_state()
            raise
        except Exception as exc:
            task["status"] = "failed"
            task["progress"] = 100
            task["status_text"] = "Failed"
            task["error"] = str(exc)
            task["updated_at"] = _now_iso()
            await self.emit_state()
        finally:
            self._swarm_handles.pop(task_id, None)

    async def cancel_swarm(self, task_id: str = "all") -> dict[str, Any]:
        key = str(task_id or "all").strip()
        targets = (
            list(self._swarm_tasks.keys())
            if key == "all"
            else ([key] if key in self._swarm_tasks else [])
        )
        if not targets:
            return {"ok": False, "error": f"Swarm task '{key}' not found."}

        cancelled: list[str] = []
        handles_to_wait: list[asyncio.Task[None]] = []
        for tid in targets:
            task = self._swarm_tasks[tid]
            if task["status"] not in {"queued", "running"}:
                continue
            task["status"] = "cancelled"
            task["status_text"] = "Cancelled"
            task["updated_at"] = _now_iso()
            cancelled.append(tid)
            handle = self._swarm_handles.get(tid)
            if handle is not None and not handle.done():
                handle.cancel()
                handles_to_wait.append(handle)
        if handles_to_wait:
            await asyncio.gather(*handles_to_wait, return_exceptions=True)
        await self.emit_state()
        return {"ok": True, "cancelled": cancelled, "count": len(cancelled)}

    async def retry_swarm(self, task_id: str) -> dict[str, Any]:
        key = str(task_id or "").strip()
        task = self._swarm_tasks.get(key)
        spec = self._swarm_specs.get(key)
        if task is None or spec is None:
            return {"ok": False, "error": f"Swarm task '{key}' not found."}
        if task["status"] in {"queued", "running"}:
            return {"ok": False, "error": f"Swarm task '{key}' is already active."}
        task["status"] = "queued"
        task["progress"] = 0
        task["status_text"] = "Retrying..."
        task["result"] = None
        task["error"] = None
        task["updated_at"] = _now_iso()
        await self.emit_state()
        self._swarm_handles[key] = asyncio.create_task(self._run_swarm_task(key))
        return {"ok": True, "task_id": key, "task": copy.deepcopy(task)}

    async def clear_finished_swarm(self) -> dict[str, Any]:
        to_remove = [
            tid
            for tid, task in self._swarm_tasks.items()
            if task["status"] in {"completed", "failed", "cancelled"}
        ]
        for tid in to_remove:
            self._swarm_tasks.pop(tid, None)
            self._swarm_specs.pop(tid, None)
        await self.emit_state()
        return {"ok": True, "cleared": len(to_remove)}

    # ---- User Actions (ALWAYS allowed even when paused=True) ----
    async def handle_user_action(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Execute a direct user-initiated GUI state action without pause blocking."""
        if not isinstance(payload, dict):
            return {"ok": False, "error": "Payload must be a JSON object."}
        action = str(payload.get("action") or "").strip().lower()
        if action == "set_paused":
            raw_val = payload.get("paused")
            if raw_val is None:
                raw_val = payload.get("enabled")
            want = (not self._paused) if raw_val is None else bool(raw_val)
            return await self.set_paused(want)
        if action in {"reset_layout", "layout_reset"}:
            return await self.reset_layout(
                clear_widgets=bool(payload.get("clear_widgets", True))
            )
        if action == "panel_open":
            return await self.open_panel(
                panel_id=str(payload.get("panel_id") or ""),
                slot=payload.get("slot"),
            )
        if action == "panel_close":
            return await self.close_panel(str(payload.get("panel_id") or ""))
        if action == "clear_stage":
            return await self.clear_stage()
        if action == "roll_call":
            return await self.trigger_roll_call()
        if action == "set_palette":
            return await self.set_palette(str(payload.get("palette") or ""))
        if action == "set_sfx":
            return await self.set_sfx(bool(payload.get("enabled", False)))
        if action == "navigate":
            return await self.navigate(
                tab=payload.get("tab"),
                command_section=payload.get("command_section"),
                activity_section=payload.get("activity_section"),
                dispatch=bool(payload.get("dispatch", False)),
            )
        if action == "layout_move":
            return await self.layout_move(
                section=str(payload.get("section") or "home"),
                item_id=str(payload.get("item_id") or ""),
                position=payload.get("position", 0),
            )
        if action == "layout_resize":
            return await self.layout_resize(
                item_id=str(payload.get("item_id") or ""),
                span=payload.get("span", 1),
            )
        if action == "layout_hide":
            return await self.layout_hide(
                item_id=str(payload.get("item_id") or ""),
                hidden=bool(payload.get("hidden", True)),
            )
        if action == "layout_pin":
            return await self.layout_pin(
                item_id=str(payload.get("item_id") or ""),
                pinned=bool(payload.get("pinned", True)),
            )
        if action == "widget_move":
            wid = str(payload.get("widget_id") or payload.get("id") or "")
            return await self.move_widget(wid, payload.get("x", 0), payload.get("y", 0))
        if action == "widget_resize":
            wid = str(payload.get("widget_id") or payload.get("id") or "")
            return await self.resize_widget(wid, payload.get("w", 320), payload.get("h", 200))
        if action == "widget_update":
            wid = str(payload.get("widget_id") or payload.get("id") or "")
            return await self.update_widget(
                wid,
                title=payload.get("title"),
                data=payload.get("data"),
                tone=payload.get("tone"),
                pinned=payload.get("pinned"),
                minimized=payload.get("minimized"),
                x=payload.get("x"),
                y=payload.get("y"),
                w=payload.get("w"),
                h=payload.get("h"),
            )
        if action == "widget_minimize":
            wid = str(payload.get("widget_id") or payload.get("id") or "")
            raw_min = payload.get("minimized")
            return await self.minimize_widget(
                wid, None if raw_min is None else bool(raw_min)
            )
        if action == "widget_pin":
            wid = str(payload.get("widget_id") or payload.get("id") or "")
            widget = self._find_widget(wid)
            if widget is None:
                return {"ok": False, "error": f"Widget '{wid}' not found."}
            raw_pin = payload.get("pinned")
            want_pin = (not widget["pinned"]) if raw_pin is None else bool(raw_pin)
            return await self.update_widget(wid, pinned=want_pin)
        if action == "widget_close":
            wid = str(payload.get("widget_id") or payload.get("id") or "")
            return await self.close_widget(wid)
        if action == "widget_clear":
            return await self.clear_widgets()
        if action == "swarm_cancel":
            return await self.cancel_swarm(str(payload.get("task_id") or "all"))
        if action == "swarm_retry":
            return await self.retry_swarm(str(payload.get("task_id") or ""))
        if action == "swarm_clear_finished":
            return await self.clear_finished_swarm()
        return {"ok": False, "error": f"Unknown GUI action '{action}'."}

    async def shutdown(self) -> None:
        """Cancel active swarm tasks and resolve pending ack futures cleanly."""
        handles = [h for h in self._swarm_handles.values() if not h.done()]
        for task in self._swarm_tasks.values():
            if task["status"] in {"queued", "running"}:
                task["status"] = "cancelled"
                task["status_text"] = "Cancelled"
                task["updated_at"] = _now_iso()
        for handle in handles:
            handle.cancel()
        if handles:
            await asyncio.gather(*handles, return_exceptions=True)
        self._swarm_handles.clear()

        for fut in list(self._pending_acks.values()):
            if not fut.done():
                fut.set_result({"ok": False, "detail": "GUI controller shutting down."})
        self._pending_acks.clear()


__all__ = [
    "ACTIVITY_SECTIONS",
    "COMMAND_SECTIONS",
    "MAX_SWARM_CONCURRENCY",
    "MAX_SWARM_TASKS",
    "MAX_WIDGETS",
    "PROTECTED_SUBSTRINGS",
    "WIDGET_TONES",
    "WIDGET_TYPES",
    "WORKSPACE_TABS",
    "GuiAutonomousController",
    "is_protected_target",
]

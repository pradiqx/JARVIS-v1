"""Single compact Tier-1 tool for autonomous JARVIS Control Studio GUI control."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, Field

from jarvis.security.tiers import RiskTier
from jarvis.tools.base import BaseTool, ToolResult

if TYPE_CHECKING:
    from jarvis.web.gui_controller import GuiAutonomousController

PROTECTED_SUBSTRINGS = (
    "confirm-approve",
    "confirm-deny",
    "confirm_approve",
    "confirm_deny",
    "confirmation-modal",
    "approval-approve",
    "approval-deny",
    "protected",
)


def is_protected_target(target_id: str | None) -> bool:
    """Return True when target_id matches any confirmation or protected UI guard."""
    if not target_id:
        return False
    lowered = str(target_id).strip().lower()
    if not lowered:
        return False
    return any(tok in lowered for tok in PROTECTED_SUBSTRINGS)

GuiControlAction = Literal[
    "inspect",
    "navigate",
    "scroll",
    "modal",
    "highlight",
    "toast",
    "click",
    "fill",
    "select",
    "toggle",
    "focus",
    "layout_move",
    "layout_resize",
    "layout_hide",
    "layout_pin",
    "layout_reset",
    "panel_open",
    "panel_close",
    "clear_stage",
    "set_palette",
    "set_sfx",
    "roll_call",
    "widget_spawn",
    "widget_update",
    "widget_move",
    "widget_resize",
    "widget_close",
    "widget_clear",
    "swarm_spawn",
    "swarm_status",
    "swarm_cancel",
    "swarm_retry",
    "swarm_clear_finished",
    "batch",
]

_READ_ONLY_ACTIONS = frozenset({"inspect", "swarm_status"})
_DISPATCH_UI_ACTIONS = frozenset(
    {"scroll", "modal", "highlight", "click", "fill", "select", "toggle", "focus"}
)
_PAUSED_ERROR = "GUI autonomous control is paused by user."
_PROTECTED_ERROR = (
    "Action blocked: target element is protected for explicit user confirmation."
)
_MAX_BATCH_STEPS = 12


class SwarmTaskArg(BaseModel):
    """Task specification accepted inside `swarm_spawn`."""

    title: str | None = Field(default=None, description="Short display title.")
    kind: Literal["llm", "tool"] = Field(description="Parallel task type: 'llm' or 'tool'.")
    prompt: str | None = Field(default=None, description="Prompt text for kind='llm'.")
    tool_name: str | None = Field(default=None, description="Tool name for kind='tool'.")
    tool_args: dict[str, Any] = Field(
        default_factory=dict, description="Arguments dict for kind='tool'."
    )


class GuiControlArgs(BaseModel):
    """Arguments accepted by the unified `gui_control` tool."""

    action: GuiControlAction = Field(description="GUI operation to execute.")

    # Navigation & DOM interaction
    tab: Literal["home", "command", "systems", "activity"] | None = Field(
        default=None, description="Workspace tab for navigate."
    )
    command_section: Literal["chat", "workspace", "tools"] | None = Field(
        default=None, description="Sub-section under command tab."
    )
    activity_section: Literal["approvals", "schedules", "activity", "settings"] | None = Field(
        default=None, description="Sub-section under activity tab."
    )
    target_id: str | None = Field(
        default=None, description="Element `data-jarvis-id` target for UI actions."
    )
    modal_name: str | None = Field(
        default=None, description="Modal identifier ('command_palette', 'onboarding')."
    )
    modal_open: bool = Field(default=True, description="Open or close modal.")
    direction: Literal["up", "down", "top", "bottom"] | None = Field(
        default=None, description="Scroll direction."
    )
    amount: int | None = Field(
        default=None, ge=0, le=5000, description="Scroll pixel delta."
    )
    message: str | None = Field(default=None, description="Toast notification text.")
    tone: Literal["neutral", "active", "warning", "error", "ok"] | None = Field(
        default=None, description="Visual tone for toast or widget."
    )
    duration_ms: int = Field(
        default=1200, ge=100, le=10000, description="Highlight duration in milliseconds."
    )
    value: str | int | float | bool | None = Field(
        default=None, description="Value for fill/select/toggle actions."
    )
    checked: bool | None = Field(
        default=None, description="Explicit checked state for toggle."
    )
    submit: bool = Field(
        default=False, description="Submit enclosing form after fill."
    )

    # Layout customization
    section: str | None = Field(
        default=None, description="Layout tab/section key (e.g. 'home', 'systems')."
    )
    item_id: str | None = Field(
        default=None, description="Card ID for layout_move/resize/hide/pin."
    )
    position: int | str | None = Field(
        default=None, description="New index or 'first'/'last'/'up'/'down'."
    )
    span: int | None = Field(
        default=None, ge=1, le=3, description="Grid column span (1..3)."
    )
    hidden: bool = Field(default=True, description="Hide or show card for layout_hide.")
    pinned: bool | None = Field(default=None, description="Pin state for layout/widget.")

    # Spatial Iron Man stage control
    panel_id: (
        Literal[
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
        ]
        | None
    ) = Field(default=None, description="Spatial holographic panel ID for panel_open/panel_close.")
    slot: Literal["left", "right", "bottom", "float"] | None = Field(
        default=None, description="Stage slot around Arc Reactor for panel_open."
    )
    palette: Literal["ember", "cyan", "blue", "ice"] | None = Field(
        default=None, description="HUD color palette for set_palette."
    )
    enabled: bool | None = Field(
        default=None, description="Boolean toggle for set_sfx."
    )

    # Floating widgets
    widget_id: str | None = Field(default=None, description="Widget identifier.")
    widget_type: (
        Literal["note", "kpi", "list", "table", "progress", "alert", "markdown"] | None
    ) = Field(default=None, description="Widget renderer type for widget_spawn.")
    title: str | None = Field(default=None, description="Widget title.")
    data: dict[str, Any] | None = Field(default=None, description="Widget payload data.")
    x: int | None = Field(default=None, description="Widget X coordinate (clamped 0..1600).")
    y: int | None = Field(default=None, description="Widget Y coordinate (clamped 0..1200).")
    w: int | None = Field(default=None, description="Widget width (clamped 180..960).")
    h: int | None = Field(default=None, description="Widget height (clamped 120..720).")
    minimized: bool | None = Field(default=None, description="Widget minimized state.")

    # Swarm parallel tasks
    tasks: list[SwarmTaskArg] | None = Field(
        default=None, description="Parallel LLM/tool tasks for swarm_spawn."
    )
    task_id: str | None = Field(
        default=None, description="Swarm task ID or 'all' for swarm_cancel/retry."
    )

    # Sequential batch macro
    steps: list[dict[str, Any]] | None = Field(
        default=None,
        max_length=_MAX_BATCH_STEPS,
        description="Up to 12 sequential gui_control step objects (no nested batch).",
    )


class GuiControlTool(BaseTool):
    """Unified Tier-1 tool controlling JARVIS Control Studio layout, widgets, and Swarm."""

    name = "gui_control"
    description = (
        "Inspect and autonomously control the J.A.R.V.I.S. holographic HUD: summon or close "
        "spatial panels around the Arc Reactor (system, roster, approvals, activity, chat, "
        "workspace, tools, audio, pc, screen, extensions, apps, schedules, telemetry, settings), "
        "clear_stage back to the solo reactor, switch palette (ember, cyan, blue, ice), toggle "
        "HUD SFX, trigger roll_call, interact with non-protected controls, rearrange/resize/"
        "hide/pin cards, spawn/manage floating widgets, run parallel LLM/tool Swarm tasks, or "
        "run a batch macro. Protected confirmation/approval buttons are strictly blocked, and "
        "mutations stop when the user pauses GUI control."
    )
    risk_tier = RiskTier.SAFE
    args_schema = GuiControlArgs
    timeout_seconds = 30.0

    def __init__(self, controller: GuiAutonomousController) -> None:
        self._controller = controller

    def summarize_call(self, args: GuiControlArgs) -> str:
        target = args.target_id or args.item_id or args.widget_id or args.tab or args.task_id or ""
        return f"gui_control(action={args.action}, target={target!r})"

    def validate_safety(self, args: GuiControlArgs) -> str | None:
        if args.action not in _READ_ONLY_ACTIONS and self._controller.paused:
            return _PAUSED_ERROR
        if args.target_id and is_protected_target(args.target_id):
            return _PROTECTED_ERROR
        if args.action in {"layout_move", "layout_hide"} and is_protected_target(args.item_id):
            return _PROTECTED_ERROR
        return None

    async def execute(self, args: GuiControlArgs) -> ToolResult:
        if args.action == "batch":
            return await self._execute_batch(args)
        return await self._execute_single(args)

    async def _execute_batch(self, args: GuiControlArgs) -> ToolResult:
        if self._controller.paused:
            return ToolResult(success=False, data={"ok": False}, error=_PAUSED_ERROR)
        steps = args.steps or []
        if not steps:
            return ToolResult(
                success=False, data={"ok": False}, error="Provide 1..12 steps for batch."
            )
        if len(steps) > _MAX_BATCH_STEPS:
            return ToolResult(
                success=False,
                data={"ok": False},
                error=f"Batch exceeds maximum of {_MAX_BATCH_STEPS} steps.",
            )
        outcomes: list[dict[str, Any]] = []
        for idx, raw_step in enumerate(steps):
            if not isinstance(raw_step, dict):
                return ToolResult(
                    success=False,
                    data={"ok": False, "results": outcomes, "stopped_at": idx},
                    error=f"Batch step {idx} must be an object.",
                )
            try:
                step_args = GuiControlArgs.model_validate(raw_step)
            except Exception as exc:
                return ToolResult(
                    success=False,
                    data={"ok": False, "results": outcomes, "stopped_at": idx},
                    error=f"Batch step {idx} invalid: {exc}",
                )
            if step_args.action == "batch":
                return ToolResult(
                    success=False,
                    data={"ok": False, "results": outcomes, "stopped_at": idx},
                    error="Nested batch steps are not allowed.",
                )
            res = await self._execute_single(step_args)
            outcomes.append({"step": idx, "action": step_args.action, **res.to_response_dict()})
            if not res.success:
                return ToolResult(
                    success=False,
                    data={"ok": False, "results": outcomes, "stopped_at": idx},
                    error=res.error or f"Batch step {idx} failed.",
                )
        return ToolResult(
            success=True,
            data={"ok": True, "count": len(outcomes), "results": outcomes},
        )

    async def _execute_single(self, args: GuiControlArgs) -> ToolResult:
        action = args.action
        ctrl = self._controller

        if action not in _READ_ONLY_ACTIONS and ctrl.paused:
            return ToolResult(success=False, data={"ok": False}, error=_PAUSED_ERROR)
        if args.target_id and is_protected_target(args.target_id):
            return ToolResult(success=False, data={"ok": False}, error=_PROTECTED_ERROR)

        if action == "inspect":
            if ctrl.client_count > 0:
                await ctrl.dispatch_client_command("inspect_refresh", {}, timeout_s=1.5)
            snap = ctrl.get_state()
            return ToolResult(
                success=True,
                data={
                    "ok": True,
                    "paused": snap["paused"],
                    "client_count": snap["client_count"],
                    "live_client_state": snap["live_client_state"],
                    "state": snap,
                },
            )

        if action == "swarm_status":
            snap = ctrl.get_state()
            return ToolResult(
                success=True,
                data={"ok": True, "swarm_tasks": snap["swarm_tasks"]},
            )

        if action == "navigate":
            res = await ctrl.navigate(
                tab=args.tab,
                command_section=args.command_section,
                activity_section=args.activity_section,
                dispatch=True,
            )
            return self._from_dict(res)

        if action == "toast":
            res = await ctrl.send_toast(args.message or "", tone=args.tone or "neutral")
            return self._from_dict(res)

        if action in _DISPATCH_UI_ACTIONS:
            cmd_args: dict[str, Any] = {}
            if args.target_id is not None:
                cmd_args["target_id"] = args.target_id
            if action == "scroll":
                if args.direction is not None:
                    cmd_args["direction"] = args.direction
                if args.amount is not None:
                    cmd_args["amount"] = args.amount
            elif action == "modal":
                cmd_args["modal"] = args.modal_name or "command_palette"
                cmd_args["open"] = bool(args.modal_open)
            elif action == "highlight":
                cmd_args["duration_ms"] = args.duration_ms
                cmd_args["tone"] = args.tone or "neutral"
                if args.message:
                    cmd_args["message"] = args.message
            elif action == "fill":
                if not args.target_id:
                    return ToolResult(
                        success=False, data={"ok": False}, error="target_id is required for fill."
                    )
                cmd_args["value"] = "" if args.value is None else str(args.value)
                cmd_args["submit"] = bool(args.submit)
                cmd_args["duration_ms"] = args.duration_ms
            elif action == "select":
                if not args.target_id:
                    return ToolResult(
                        success=False, data={"ok": False}, error="target_id is required for select."
                    )
                cmd_args["value"] = "" if args.value is None else str(args.value)
                cmd_args["duration_ms"] = args.duration_ms
            elif action == "toggle":
                if not args.target_id:
                    return ToolResult(
                        success=False, data={"ok": False}, error="target_id is required for toggle."
                    )
                if args.checked is not None:
                    cmd_args["checked"] = bool(args.checked)
                elif isinstance(args.value, bool):
                    cmd_args["checked"] = args.value
                cmd_args["duration_ms"] = args.duration_ms
            elif action in {"click", "focus"}:
                if not args.target_id:
                    return ToolResult(
                        success=False,
                        data={"ok": False},
                        error=f"target_id is required for {action}.",
                    )
                cmd_args["duration_ms"] = args.duration_ms

            ack = await ctrl.dispatch_client_command(action, cmd_args)
            ok = bool(ack.get("ok", False))
            if not ok:
                return ToolResult(
                    success=False,
                    data={"ok": False, "ack": ack},
                    error=str(ack.get("detail") or f"GUI command '{action}' failed."),
                )
            return ToolResult(success=True, data={"ok": True, "ack": ack})

        if action == "layout_move":
            if not args.item_id:
                return ToolResult(
                    success=False, data={"ok": False}, error="item_id is required for layout_move."
                )
            res = await ctrl.layout_move(
                section=args.section or "home",
                item_id=args.item_id,
                position=0 if args.position is None else args.position,
            )
            return self._from_dict(res)

        if action == "layout_resize":
            if not args.item_id or args.span is None:
                return ToolResult(
                    success=False,
                    data={"ok": False},
                    error="item_id and span (1..3) are required for layout_resize.",
                )
            return self._from_dict(await ctrl.layout_resize(args.item_id, args.span))

        if action == "layout_hide":
            if not args.item_id:
                return ToolResult(
                    success=False, data={"ok": False}, error="item_id is required for layout_hide."
                )
            return self._from_dict(await ctrl.layout_hide(args.item_id, hidden=args.hidden))

        if action == "layout_pin":
            if not args.item_id:
                return ToolResult(
                    success=False, data={"ok": False}, error="item_id is required for layout_pin."
                )
            want_pin = True if args.pinned is None else bool(args.pinned)
            return self._from_dict(await ctrl.layout_pin(args.item_id, pinned=want_pin))

        if action == "layout_reset":
            return self._from_dict(await ctrl.reset_layout(clear_widgets=True))

        if action == "panel_open":
            if not args.panel_id:
                return ToolResult(
                    success=False, data={"ok": False}, error="panel_id is required for panel_open."
                )
            return self._from_dict(await ctrl.open_panel(args.panel_id, slot=args.slot))

        if action == "panel_close":
            if not args.panel_id:
                return ToolResult(
                    success=False, data={"ok": False}, error="panel_id is required for panel_close."
                )
            return self._from_dict(await ctrl.close_panel(args.panel_id))

        if action == "clear_stage":
            return self._from_dict(await ctrl.clear_stage())

        if action == "set_palette":
            if not args.palette:
                return ToolResult(
                    success=False, data={"ok": False}, error="palette is required for set_palette."
                )
            return self._from_dict(await ctrl.set_palette(args.palette))

        if action == "set_sfx":
            if args.enabled is None:
                return ToolResult(
                    success=False, data={"ok": False}, error="enabled is required for set_sfx."
                )
            return self._from_dict(await ctrl.set_sfx(args.enabled))

        if action == "roll_call":
            return self._from_dict(await ctrl.trigger_roll_call())

        if action == "widget_spawn":
            if not args.widget_type:
                return ToolResult(
                    success=False,
                    data={"ok": False},
                    error="widget_type is required for widget_spawn.",
                )
            res = await ctrl.spawn_widget(
                widget_type=args.widget_type,
                title=args.title or args.widget_type.capitalize(),
                data=args.data,
                widget_id=args.widget_id,
                x=args.x,
                y=args.y,
                w=args.w,
                h=args.h,
                tone=args.tone or "neutral",
                pinned=bool(args.pinned) if args.pinned is not None else False,
                minimized=bool(args.minimized) if args.minimized is not None else False,
            )
            return self._from_dict(res)

        if action == "widget_update":
            if not args.widget_id:
                return ToolResult(
                    success=False,
                    data={"ok": False},
                    error="widget_id is required for widget_update.",
                )
            res = await ctrl.update_widget(
                args.widget_id,
                title=args.title,
                data=args.data,
                tone=args.tone,
                pinned=args.pinned,
                minimized=args.minimized,
                x=args.x,
                y=args.y,
                w=args.w,
                h=args.h,
            )
            return self._from_dict(res)

        if action == "widget_move":
            if not args.widget_id or args.x is None or args.y is None:
                return ToolResult(
                    success=False,
                    data={"ok": False},
                    error="widget_id, x, and y are required for widget_move.",
                )
            return self._from_dict(await ctrl.move_widget(args.widget_id, args.x, args.y))

        if action == "widget_resize":
            if not args.widget_id or args.w is None or args.h is None:
                return ToolResult(
                    success=False,
                    data={"ok": False},
                    error="widget_id, w, and h are required for widget_resize.",
                )
            return self._from_dict(await ctrl.resize_widget(args.widget_id, args.w, args.h))

        if action == "widget_close":
            if not args.widget_id:
                return ToolResult(
                    success=False,
                    data={"ok": False},
                    error="widget_id is required for widget_close.",
                )
            return self._from_dict(await ctrl.close_widget(args.widget_id))

        if action == "widget_clear":
            return self._from_dict(await ctrl.clear_widgets())

        if action == "swarm_spawn":
            task_dicts = [t.model_dump() for t in (args.tasks or [])]
            return self._from_dict(await ctrl.spawn_swarm(task_dicts))

        if action == "swarm_cancel":
            return self._from_dict(await ctrl.cancel_swarm(args.task_id or "all"))

        if action == "swarm_retry":
            if not args.task_id:
                return ToolResult(
                    success=False, data={"ok": False}, error="task_id is required for swarm_retry."
                )
            return self._from_dict(await ctrl.retry_swarm(args.task_id))

        if action == "swarm_clear_finished":
            return self._from_dict(await ctrl.clear_finished_swarm())

        return ToolResult(
            success=False, data={"ok": False}, error=f"Unsupported action '{action}'."
        )

    @staticmethod
    def _from_dict(res: dict[str, Any]) -> ToolResult:
        ok = bool(res.get("ok", False))
        err = None if ok else str(res.get("error") or res.get("detail") or "GUI action failed.")
        return ToolResult(success=ok, data=res, error=err)


__all__ = [
    "PROTECTED_SUBSTRINGS",
    "GuiControlAction",
    "GuiControlArgs",
    "GuiControlTool",
    "SwarmTaskArg",
    "is_protected_target",
]

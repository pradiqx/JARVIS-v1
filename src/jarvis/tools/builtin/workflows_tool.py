"""Built-in `manage_workflows` tool for voice & chat automation management."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, Field

from jarvis.security.tiers import RiskTier
from jarvis.tools.base import BaseTool, ToolResult
from jarvis.workflows.config import (
    WorkflowDefinition,
    WorkflowEventKind,
    WorkflowStepSpec,
    WorkflowTriggerSpec,
    slugify_workflow_id,
)

if TYPE_CHECKING:
    from jarvis.workflows.engine import WorkflowEngine


class ManageWorkflowsArgs(BaseModel):
    """Arguments accepted by `manage_workflows`."""

    action: Literal[
        "list",
        "get",
        "templates",
        "history",
        "install_template",
        "create_cron",
        "create_event",
        "create_voice",
        "toggle",
        "run_now",
        "delete",
    ] = Field(
        default="list",
        description=(
            "Workflow action: list/get/templates/history (Tier 1) "
            "or create/toggle/run/delete (Tier 2)."
        ),
    )
    workflow_id: str | None = Field(default=None, description="Workflow ID slug.")
    name: str | None = Field(default=None, description="Display name for new workflow.")
    description: str = Field(default="", description="Optional short description.")
    template_id: str | None = Field(
        default=None,
        description=(
            "Starter template ID (`morning_briefing`, `low_battery_saver`, "
            "`downloads_organizer_alert`, `clipboard_url_summary`, `pomodoro_focus_break`, "
            "`docs_auto_reindex`, `voice_morning_briefing`, `voice_meeting_prep`, "
            "`voice_focus_mode`, `voice_eod_wrapup`, `voice_inbox_triage`)."
        ),
    )
    cron_expr: str | None = Field(
        default=None,
        description="5-field cron expression or macro (`@daily`, `@weekdays`, `0 8 * * 1-5`).",
    )
    interval_seconds: int | None = Field(
        default=None, ge=5, le=31_536_000, description="Alternative repeating interval in seconds."
    )
    event_kind: WorkflowEventKind | None = Field(
        default=None,
        description=(
            "Event kind (`battery_below`, `cpu_above`, `ram_above`, `clipboard_changed`, "
            "`window_focused`, `file_created`, `file_modified`, `state_changed`, "
            "`reminder_triggered`)."
        ),
    )
    threshold: float | None = Field(default=None, ge=0.0, le=100.0)
    watch_path: str | None = Field(default=None, description="PathGuard folder for file triggers.")
    window_pattern: str | None = Field(
        default=None, description="App/window substring for focus trigger."
    )
    voice_phrases: list[str] | None = Field(
        default=None,
        description="Trigger phrases (English or Tanglish) for action='create_voice'.",
    )
    match_mode: Literal["contains", "exact", "starts_with"] = Field(
        default="contains",
        description="Phrase match mode for action='create_voice'.",
    )
    enabled: bool = Field(default=True, description="Enable/disable state for toggle or creation.")
    allow_unattended_tier2: bool = Field(
        default=False,
        description="Explicit opt-in allowing Tier-2 actions in this workflow to run unattended.",
    )
    tool_name: str | None = Field(
        default=None, description="Convenience single tool step name (when `steps` is omitted)."
    )
    tool_args: dict[str, Any] = Field(
        default_factory=dict, description="Arguments for convenience `tool_name` step."
    )
    ai_prompt: str | None = Field(
        default=None, description="Optional AI summarization prompt appended after tool step."
    )
    notify_message: str | None = Field(
        default=None, description="Optional notification/announcement message step."
    )
    steps: list[dict[str, Any]] | None = Field(
        default=None, description="Explicit list of WorkflowStepSpec dicts."
    )
    limit: int = Field(default=15, ge=1, le=100, description="Max rows for action='history'.")


class ManageWorkflowsTool(BaseTool):
    """Create, list, toggle, trigger, and inspect scheduled routines & event workflows."""

    name = "manage_workflows"
    description = (
        "Inspect scheduled routines, starter templates, and run history (`Tier 1 SAFE`), or "
        "install templates, create cron/event workflows, enable/disable, run now, or delete them "
        "(`Tier 2 CONFIRM`)."
    )
    risk_tier = RiskTier.CONFIRM
    args_schema = ManageWorkflowsArgs

    def __init__(self, engine: WorkflowEngine) -> None:
        self._engine = engine

    def effective_risk_tier(self, args: ManageWorkflowsArgs) -> RiskTier:
        if args.action in {"list", "get", "templates", "history"}:
            return RiskTier.SAFE
        return RiskTier.CONFIRM

    def summarize_call(self, args: ManageWorkflowsArgs) -> str:
        if args.action in {"create_cron", "create_event"} and args.allow_unattended_tier2:
            return (
                f"manage_workflows({args.action}, name={args.name!r}, "
                "[PRE-AUTHORIZE UNATTENDED TIER-2=True])"
            )
        wid = args.workflow_id or args.template_id or ""
        return f"manage_workflows(action={args.action}, id={wid!r})"

    def validate_safety(self, args: ManageWorkflowsArgs) -> str | None:
        if args.action in {"get", "toggle", "run_now", "delete"} and not (
            args.workflow_id and args.workflow_id.strip()
        ):
            return f"Provide 'workflow_id' for action='{args.action}'."
        if args.action == "install_template" and not (
            args.template_id and args.template_id.strip()
        ):
            return "Provide 'template_id' for action='install_template'."
        if args.action == "create_cron":
            if not (args.name and args.name.strip()):
                return "Provide 'name' for action='create_cron'."
            if not (args.cron_expr or args.interval_seconds):
                return "Provide either 'cron_expr' or 'interval_seconds' for 'create_cron'."
        if args.action == "create_event":
            if not (args.name and args.name.strip()):
                return "Provide 'name' for action='create_event'."
            if args.event_kind is None:
                return "Provide 'event_kind' for action='create_event'."
        if args.action == "create_voice":
            if not (args.name and args.name.strip()):
                return "Provide 'name' for action='create_voice'."
            if not args.voice_phrases:
                return "Provide 'voice_phrases' for action='create_voice'."
        return None

    async def execute(self, args: ManageWorkflowsArgs) -> ToolResult:
        try:
            if args.action == "list":
                items = [
                    {
                        "id": w.id,
                        "name": w.name,
                        "enabled": w.enabled,
                        "trigger": w.trigger_summary,
                        "next_run": w.next_run_local,
                        "last_status": w.last_status,
                        "allow_unattended_tier2": w.allow_unattended_tier2,
                    }
                    for w in self._engine.list_workflows()
                ]
                return ToolResult(success=True, data={"count": len(items), "workflows": items})

            if args.action == "templates":
                tpls = [
                    {
                        "id": t.id,
                        "name": t.name,
                        "category": t.category,
                        "description": t.description,
                    }
                    for t in self._engine.list_templates()
                ]
                return ToolResult(success=True, data={"count": len(tpls), "templates": tpls})

            if args.action == "get":
                if args.workflow_id is None:
                    raise ValueError("Missing 'workflow_id' for action 'get'.")
                wf = self._engine.get_workflow(args.workflow_id.strip())
                if wf is None:
                    return ToolResult(
                        success=False, error=f"Workflow '{args.workflow_id}' not found."
                    )
                return ToolResult(success=True, data={"workflow": wf.model_dump(mode="json")})

            if args.action == "history":
                runs = [
                    r.to_dict()
                    for r in self._engine.recent_runs(
                        workflow_id=args.workflow_id.strip() if args.workflow_id else None,
                        limit=args.limit,
                    )
                ]
                return ToolResult(success=True, data={"count": len(runs), "runs": runs})

            if args.action == "install_template":
                if args.template_id is None:
                    raise ValueError("Missing 'template_id' for action 'install_template'.")
                snap = await self._engine.install_template(
                    args.template_id.strip(), enabled=args.enabled
                )
                return ToolResult(
                    success=True,
                    data={
                        "installed": snap.id,
                        "enabled": snap.enabled,
                        "next_run": snap.next_run_local,
                    },
                )

            if args.action in {"create_cron", "create_event", "create_voice"}:
                if args.name is None:
                    raise ValueError(f"Missing 'name' for action '{args.action}'.")
                wid = (
                    args.workflow_id.strip().lower()
                    if args.workflow_id and args.workflow_id.strip()
                    else slugify_workflow_id(args.name)
                )
                if args.action == "create_cron":
                    trig = (
                        WorkflowTriggerSpec(type="cron", cron_expr=args.cron_expr)
                        if args.cron_expr
                        else WorkflowTriggerSpec(
                            type="interval", interval_seconds=args.interval_seconds
                        )
                    )
                elif args.action == "create_voice":
                    trig = WorkflowTriggerSpec(
                        type="voice_phrase",
                        voice_phrases=list(args.voice_phrases or []),
                        match_mode=args.match_mode,
                    )
                else:
                    trig = WorkflowTriggerSpec(
                        type="event",
                        event_kind=args.event_kind,
                        threshold=args.threshold,
                        watch_path=args.watch_path,
                        window_pattern=args.window_pattern,
                    )

                step_specs: list[WorkflowStepSpec] = []
                if args.steps:
                    step_specs = [WorkflowStepSpec.model_validate(s) for s in args.steps]
                else:
                    if args.tool_name and args.tool_name.strip():
                        step_specs.append(
                            WorkflowStepSpec(
                                id="action",
                                kind="tool",
                                tool_name=args.tool_name.strip(),
                                args=dict(args.tool_args),
                                save_as="action",
                            )
                        )
                    if args.ai_prompt and args.ai_prompt.strip():
                        step_specs.append(
                            WorkflowStepSpec(
                                id="summary",
                                kind="ai_summarize",
                                prompt=args.ai_prompt.strip(),
                                save_as="summary",
                            )
                        )
                    msg = args.notify_message or (
                        "{steps.summary.summary}" if args.ai_prompt else args.name.strip()
                    )
                    step_specs.append(
                        WorkflowStepSpec(
                            id="notify",
                            kind="notify",
                            title=args.name.strip(),
                            message=msg,
                            announce_voice=True,
                        )
                    )

                wf = WorkflowDefinition(
                    id=wid,
                    name=args.name.strip(),
                    description=args.description.strip(),
                    enabled=args.enabled,
                    allow_unattended_tier2=args.allow_unattended_tier2,
                    trigger=trig,
                    steps=step_specs,
                )
                snap = await self._engine.add_or_update_workflow(wf)
                return ToolResult(
                    success=True,
                    data={
                        "workflow_id": snap.id,
                        "enabled": snap.enabled,
                        "trigger": snap.trigger_summary,
                        "next_run": snap.next_run_local,
                    },
                )

            if args.action == "toggle":
                if args.workflow_id is None:
                    raise ValueError("Missing 'workflow_id' for action 'toggle'.")
                snap = await self._engine.toggle_workflow(args.workflow_id.strip(), args.enabled)
                return ToolResult(
                    success=True,
                    data={
                        "workflow_id": snap.id,
                        "enabled": snap.enabled,
                        "next_run": snap.next_run_local,
                    },
                )

            if args.action == "run_now":
                if args.workflow_id is None:
                    raise ValueError("Missing 'workflow_id' for action 'run_now'.")
                rec = await self._engine.run_now(args.workflow_id.strip())
                return ToolResult(success=True, data=rec.to_dict())

            if args.workflow_id is None:
                raise ValueError(f"Missing 'workflow_id' for action '{args.action}'.")
            removed = await self._engine.remove_workflow(args.workflow_id.strip())
            return ToolResult(
                success=removed,
                data={"removed": removed, "workflow_id": args.workflow_id.strip()},
                error=None if removed else f"Workflow '{args.workflow_id}' not found.",
            )
        except Exception as exc:
            return ToolResult(success=False, error=str(exc))


__all__ = ["ManageWorkflowsArgs", "ManageWorkflowsTool"]

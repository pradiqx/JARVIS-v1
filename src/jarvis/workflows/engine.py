"""Scheduled routines and proactive event workflow orchestrator with security & quiet-hour rails."""

from __future__ import annotations

import asyncio
import contextlib
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from pydantic import ValidationError

from jarvis.config.logging_setup import get_logger
from jarvis.config.settings import JarvisSettings
from jarvis.core.errors import classify_error
from jarvis.core.event_bus import EventBus, Subscription
from jarvis.core.events import (
    AssistantStateChangedEvent,
    ReminderTriggeredEvent,
    SystemAlertEvent,
    WorkflowTriggeredEvent,
    WorkflowUpdatedEvent,
)
from jarvis.security.audit_logger import AuditLogger, sanitize_arguments
from jarvis.security.confirmation import ConfirmationBroker
from jarvis.security.policy_engine import SecurityPolicyEngine
from jarvis.security.tiers import PolicyAction, RiskTier
from jarvis.tools.builtin.web_tools import sanitize_bounded_text
from jarvis.tools.registry import ToolRegistry
from jarvis.workflows.config import (
    WorkflowConfigStore,
    WorkflowDefinition,
    WorkflowRunRecord,
    WorkflowRunStore,
    WorkflowStepSpec,
    normalize_voice_phrase,
)
from jarvis.workflows.cron import is_within_quiet_hours, next_cron_fire
from jarvis.workflows.monitors import LocalEventMonitor
from jarvis.workflows.summarizer import WorkflowSummarizer
from jarvis.workflows.templates import (
    WorkflowTemplateSpec,
    build_workflow_from_template,
    list_workflow_templates,
)

logger = get_logger("jarvis.workflows.engine")

_TEMPLATE_VAR_RE = re.compile(r"\{([a-zA-Z0-9_.]+)\}")


def _to_utc_iso(dt: datetime) -> str:
    utc = dt.astimezone(UTC) if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    return utc.isoformat()


def _parse_iso(raw: str | None) -> datetime | None:
    if not raw:
        return None
    with contextlib.suppress(ValueError):
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.astimezone()
    return None


def _lookup_path(context: dict[str, Any], dotted_key: str) -> Any:
    cur: Any = context
    for part in dotted_key.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


def _render_template(value: Any, context: dict[str, Any]) -> Any:
    if isinstance(value, str):
        full = _TEMPLATE_VAR_RE.fullmatch(value.strip())
        if full:
            found = _lookup_path(context, full.group(1))
            if found is not None:
                return found

        def _repl(match: re.Match[str]) -> str:
            val = _lookup_path(context, match.group(1))
            return "" if val is None else str(val)

        return _TEMPLATE_VAR_RE.sub(_repl, value)
    if isinstance(value, dict):
        return {k: _render_template(v, context) for k, v in value.items()}
    if isinstance(value, list):
        return [_render_template(item, context) for item in value]
    return value


@dataclass(frozen=True)
class WorkflowStatusSnapshot:
    """UI/CLI snapshot combining workflow config, schedule cursor, and last run status."""

    id: str
    name: str
    description: str
    enabled: bool
    allow_unattended_tier2: bool
    cooldown_seconds: int
    quiet_hours_bypass: bool
    trigger_type: str
    trigger_summary: str
    steps_count: int
    next_run_local: str
    last_run_utc: str
    last_status: str
    config: WorkflowDefinition


class WorkflowEngine:
    """Runs cron/interval/one-shot schedules & reactive event triggers cleanly in the background."""

    def __init__(
        self,
        *,
        settings: JarvisSettings,
        registry: ToolRegistry,
        policy_engine: SecurityPolicyEngine,
        confirmation_broker: ConfirmationBroker,
        audit_logger: AuditLogger,
        event_bus: EventBus,
        config_store: WorkflowConfigStore | None = None,
        run_store: WorkflowRunStore | None = None,
        summarizer: WorkflowSummarizer | None = None,
        monitor: LocalEventMonitor | None = None,
        toast_notifier: Callable[[str, str], None] | None = None,
        is_awake_fn: Callable[[], bool] | None = None,
        is_idle_for_voice_fn: Callable[[], bool] | None = None,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        self._settings = settings
        self._registry = registry
        self._policy = policy_engine
        self._confirmations = confirmation_broker
        self._audit = audit_logger
        self._bus = event_bus

        self._config_store = config_store or WorkflowConfigStore(settings.workflows_config_path)
        self._run_store = run_store or WorkflowRunStore(
            settings.db_path, max_runs_history=settings.workflows.max_runs_history
        )
        self._summarizer = summarizer or WorkflowSummarizer(settings)
        self._monitor = monitor or LocalEventMonitor(
            path_guard=policy_engine.path_guard,
            blocked_window_patterns=settings.vision.blocked_window_patterns,
        )
        self._toast_notifier = toast_notifier
        self._is_awake_fn = is_awake_fn or (lambda: True)
        self._is_idle_for_voice_fn = is_idle_for_voice_fn or (lambda: True)
        self._now_fn = now_fn or (lambda: datetime.now().astimezone())

        self._workflows: dict[str, WorkflowDefinition] = self._config_store.load()
        self._last_trigger_ts: dict[str, float] = {}
        self._pending_announcements: list[tuple[str, bool]] = []
        self._running = False
        self._scheduler_task: asyncio.Task[None] | None = None
        self._monitor_task: asyncio.Task[None] | None = None
        self._background_tasks: set[asyncio.Task[Any]] = set()
        self._subscriptions: list[Subscription] = []
        self._lock = asyncio.Lock()
        self._loop_failure_counts: dict[str, int] = {}

    def _spawn_bg_task(self, coro: Any) -> asyncio.Task[Any]:
        task = asyncio.create_task(coro)
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)
        return task

    @property
    def config_path(self) -> Any:
        return self._config_store.path

    def enabled_count(self) -> int:
        return sum(1 for wf in self._workflows.values() if wf.enabled)

    def list_templates(self) -> list[WorkflowTemplateSpec]:
        return list_workflow_templates()

    def list_workflows(self) -> list[WorkflowStatusSnapshot]:
        snapshots: list[WorkflowStatusSnapshot] = []
        for wid in sorted(self._workflows):
            wf = self._workflows[wid]
            cursor = self._run_store.get_cursor(wid)
            runs = self._run_store.recent_runs(workflow_id=wid, limit=1)
            next_dt = _parse_iso(cursor.next_run_utc)
            next_disp = (
                next_dt.strftime("%Y-%m-%d %H:%M") if next_dt is not None else "event/manual"
            )
            snapshots.append(
                WorkflowStatusSnapshot(
                    id=wf.id,
                    name=wf.name,
                    description=wf.description,
                    enabled=wf.enabled,
                    allow_unattended_tier2=wf.allow_unattended_tier2,
                    cooldown_seconds=wf.cooldown_seconds,
                    quiet_hours_bypass=wf.quiet_hours_bypass,
                    trigger_type=wf.trigger.type,
                    trigger_summary=wf.trigger.summary(),
                    steps_count=len(wf.steps),
                    next_run_local=next_disp if wf.enabled else "disabled",
                    last_run_utc=cursor.last_run_utc or "",
                    last_status=runs[0].status if runs else "never",
                    config=wf,
                )
            )
        return snapshots

    def get_workflow(self, workflow_id: str) -> WorkflowDefinition | None:
        return self._workflows.get(workflow_id)

    def _match_voice_phrase_detail(self, text: str) -> tuple[WorkflowDefinition, str] | None:
        """Find best matching enabled voice_phrase workflow (longest phrase wins)."""
        norm_text = normalize_voice_phrase(text)
        if not norm_text:
            return None
        best_match: tuple[int, WorkflowDefinition, str] | None = None
        for wf in self._workflows.values():
            if not wf.enabled or wf.trigger.type != "voice_phrase":
                continue
            mode = wf.trigger.match_mode
            for phrase in wf.trigger.voice_phrases:
                matched = False
                if mode == "exact":
                    matched = norm_text == phrase
                elif mode == "starts_with":
                    matched = norm_text == phrase or norm_text.startswith(f"{phrase} ")
                else:
                    matched = f" {phrase} " in f" {norm_text} "
                if matched:
                    cand = (len(phrase), wf, phrase)
                    if best_match is None or cand[0] > best_match[0]:
                        best_match = cand
        return (best_match[1], best_match[2]) if best_match is not None else None

    def match_voice_phrase(self, text: str) -> WorkflowDefinition | None:
        """Return the matching enabled voice-triggered workflow, if any."""
        found = self._match_voice_phrase_detail(text)
        return found[0] if found is not None else None

    async def trigger_by_voice(self, text: str) -> WorkflowRunRecord | None:
        """Execute a matching voice-activated workflow directly from spoken/typed text."""
        found = self._match_voice_phrase_detail(text)
        if found is None:
            return None
        wf, phrase = found
        return await self._execute_workflow(
            wf,
            trigger_source=f"voice:{phrase}",
            event_payload={"utterance": text.strip(), "matched_phrase": phrase},
        )

    def recent_runs(
        self, *, workflow_id: str | None = None, limit: int = 30
    ) -> list[WorkflowRunRecord]:
        return self._run_store.recent_runs(workflow_id=workflow_id, limit=limit)

    def consume_due_announcements(self) -> list[str]:
        """Pop queued voice announcements ONLY when awake, idle, and outside quiet hours."""
        if not self._pending_announcements:
            return []
        if not self._is_idle_for_voice_fn():
            return []
        now = self._now_fn()
        in_quiet = is_within_quiet_hours(
            now,
            self._settings.workflows.quiet_hours_start,
            self._settings.workflows.quiet_hours_end,
        )
        due: list[str] = []
        remaining: list[tuple[str, bool]] = []
        for text, bypass_quiet in self._pending_announcements:
            if in_quiet and not bypass_quiet:
                remaining.append((text, bypass_quiet))
            else:
                due.append(text)
        self._pending_announcements = remaining[-10:]
        return due

    async def start(self) -> None:
        """Initialize schedule cursors, attach EventBus listeners, and start loops."""
        if self._running:
            return
        self._running = True
        self._workflows = self._config_store.load()
        self._init_all_cursors()

        self._subscriptions = [
            self._bus.subscribe(AssistantStateChangedEvent, self._on_state_changed),
            self._bus.subscribe(ReminderTriggeredEvent, self._on_reminder_triggered),
        ]
        if self._settings.workflows.auto_start_scheduler:
            self._scheduler_task = asyncio.create_task(self._scheduler_loop())
            self._monitor_task = asyncio.create_task(self._monitor_loop())
        await self._emit_updated("scan", None, None)

    async def stop(self) -> None:
        """Stop background loops and EventBus subscriptions cleanly."""
        self._running = False
        for task in (self._scheduler_task, self._monitor_task):
            if task is not None:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
        self._scheduler_task = None
        self._monitor_task = None
        for sub in self._subscriptions:
            sub.unsubscribe()
        self._subscriptions.clear()

    def _compute_initial_next_run(self, wf: WorkflowDefinition, now_local: datetime) -> str | None:
        if not wf.enabled:
            return None
        trig = wf.trigger
        if trig.type == "cron":
            if trig.cron_expr is None:
                raise ValueError(f"Cron workflow '{wf.id}' missing cron_expr.")
            cursor = self._run_store.get_cursor(wf.id)
            prev_next = _parse_iso(cursor.next_run_utc)
            if (
                prev_next is not None
                and prev_next <= now_local
                and trig.catch_up_window_seconds > 0
                and (now_local - prev_next).total_seconds() <= trig.catch_up_window_seconds
            ):
                return _to_utc_iso(prev_next)
            return _to_utc_iso(next_cron_fire(trig.cron_expr, now_local))
        if trig.type == "interval":
            if trig.interval_seconds is None:
                raise ValueError(f"Interval workflow '{wf.id}' missing interval_seconds.")
            return _to_utc_iso(now_local + timedelta(seconds=int(trig.interval_seconds)))
        if trig.type == "one_shot":
            if trig.run_at_iso is None:
                raise ValueError(f"One-shot workflow '{wf.id}' missing run_at_iso.")
            dt = _parse_iso(trig.run_at_iso)
            if dt is None:
                return None
            if dt <= now_local:
                if (
                    trig.catch_up_window_seconds > 0
                    and (now_local - dt).total_seconds() <= trig.catch_up_window_seconds
                ):
                    return _to_utc_iso(dt)
                return None
            return _to_utc_iso(dt)
        return None

    def _init_all_cursors(self) -> None:
        now = self._now_fn()
        for wf in self._workflows.values():
            next_utc = self._compute_initial_next_run(wf, now)
            self._run_store.set_cursor(wf.id, next_run_utc=next_utc)

    async def install_template(
        self, template_id: str, *, enabled: bool = True
    ) -> WorkflowStatusSnapshot:
        """Instantiate and save a curated starter workflow template."""
        wf = build_workflow_from_template(template_id, self._settings, enabled=enabled)
        return await self.add_or_update_workflow(wf)

    async def add_or_update_workflow(self, wf: WorkflowDefinition) -> WorkflowStatusSnapshot:
        """Persist workflow config, initialize schedule cursor, and notify UI."""
        async with self._lock:
            is_new = wf.id not in self._workflows
            self._workflows[wf.id] = wf
            self._config_store.save(self._workflows)
            self._monitor.clear_workflow_state(wf.id)
            next_utc = self._compute_initial_next_run(wf, self._now_fn())
            self._run_store.set_cursor(wf.id, next_run_utc=next_utc)
            await self._emit_updated("add" if is_new else "update", wf.id, None)
            return self._find_snapshot(wf.id)

    async def toggle_workflow(self, workflow_id: str, enabled: bool) -> WorkflowStatusSnapshot:
        async with self._lock:
            wf = self._workflows.get(workflow_id)
            if wf is None:
                raise KeyError(f"Workflow '{workflow_id}' not found.")
            updated = wf.model_copy(update={"enabled": enabled})
            self._workflows[workflow_id] = updated
            self._config_store.save(self._workflows)
            self._monitor.clear_workflow_state(workflow_id)
            next_utc = self._compute_initial_next_run(updated, self._now_fn())
            self._run_store.set_cursor(workflow_id, next_run_utc=next_utc)
            await self._emit_updated("enable" if enabled else "disable", workflow_id, None)
            return self._find_snapshot(workflow_id)

    async def set_unattended_tier2(
        self, workflow_id: str, allow_unattended: bool
    ) -> WorkflowStatusSnapshot:
        async with self._lock:
            wf = self._workflows.get(workflow_id)
            if wf is None:
                raise KeyError(f"Workflow '{workflow_id}' not found.")
            updated = wf.model_copy(update={"allow_unattended_tier2": allow_unattended})
            self._workflows[workflow_id] = updated
            self._config_store.save(self._workflows)
            await self._emit_updated("update", workflow_id, None)
            return self._find_snapshot(workflow_id)

    async def remove_workflow(self, workflow_id: str) -> bool:
        async with self._lock:
            if workflow_id not in self._workflows:
                return False
            self._workflows.pop(workflow_id, None)
            self._monitor.clear_workflow_state(workflow_id)
            self._config_store.save(self._workflows)
            self._run_store.delete_cursor(workflow_id)
            await self._emit_updated("remove", workflow_id, None)
            return True

    async def run_now(
        self,
        workflow_id: str,
        *,
        trigger_source: str = "manual",
        event_payload: dict[str, Any] | None = None,
    ) -> WorkflowRunRecord:
        wf = self._workflows.get(workflow_id)
        if wf is None:
            raise KeyError(f"Workflow '{workflow_id}' not found.")
        return await self._execute_workflow(
            wf,
            trigger_source=trigger_source,
            event_payload=event_payload or {},
            bypass_cooldown=(trigger_source == "manual"),
        )

    async def tick_once(self) -> list[WorkflowRunRecord]:
        """Run one synchronous check across due schedules and local monitors."""
        runs: list[WorkflowRunRecord] = []
        now = self._now_fn()
        for wid in sorted(list(self._workflows)):
            wf = self._workflows.get(wid)
            if wf is None or not wf.enabled:
                continue
            if wf.trigger.type not in {"cron", "interval", "one_shot"}:
                continue
            cursor = self._run_store.get_cursor(wid)
            due_dt = _parse_iso(cursor.next_run_utc)
            if due_dt is not None and due_dt <= now:
                rec = await self._execute_workflow(
                    wf,
                    trigger_source=wf.trigger.type,
                    event_payload={"scheduled_for": cursor.next_run_utc},
                )
                runs.append(rec)
                # Compute next fire time cleanly
                if wf.trigger.type == "cron":
                    if wf.trigger.cron_expr is None:
                        raise ValueError(f"Cron workflow '{wf.id}' missing cron_expr.")
                    next_utc = _to_utc_iso(next_cron_fire(wf.trigger.cron_expr, now))
                elif wf.trigger.type == "interval":
                    if wf.trigger.interval_seconds is None:
                        raise ValueError(f"Interval workflow '{wf.id}' missing interval_seconds.")
                    next_utc = _to_utc_iso(
                        now + timedelta(seconds=int(wf.trigger.interval_seconds))
                    )
                else:
                    next_utc = None
                    # Disable one-shot after firing
                    async with self._lock:
                        self._workflows[wid] = wf.model_copy(update={"enabled": False})
                        self._config_store.save(self._workflows)
                self._run_store.set_cursor(
                    wid, last_run_utc=rec.finished_at_utc, next_run_utc=next_utc
                )

        observed = await self._monitor.poll(list(self._workflows.values()))
        for ev in observed:
            wf = self._workflows.get(ev.workflow_id)
            if wf is None or not wf.enabled:
                continue
            rec = await self._execute_workflow(
                wf,
                trigger_source=f"event:{ev.event_kind}",
                event_payload=ev.payload,
            )
            runs.append(rec)
        return runs

    async def _scheduler_loop(self) -> None:
        interval = float(self._settings.workflows.poll_interval_seconds)
        while self._running:
            await asyncio.sleep(interval)
            if not self._running:
                break
            try:
                now = self._now_fn()
                for wid in sorted(list(self._workflows)):
                    wf = self._workflows.get(wid)
                    if wf is None or not wf.enabled or wf.trigger.type == "event":
                        continue
                    cursor = self._run_store.get_cursor(wid)
                    due_dt = _parse_iso(cursor.next_run_utc)
                    if due_dt is not None and due_dt <= now:
                        rec = await self._execute_workflow(
                            wf,
                            trigger_source=wf.trigger.type,
                            event_payload={"scheduled_for": cursor.next_run_utc},
                        )
                        if wf.trigger.type == "cron":
                            if wf.trigger.cron_expr is None:
                                raise ValueError(f"Cron workflow '{wf.id}' missing cron_expr.")
                            nxt: str | None = _to_utc_iso(next_cron_fire(wf.trigger.cron_expr, now))
                        elif wf.trigger.type == "interval":
                            if wf.trigger.interval_seconds is None:
                                raise ValueError(
                                    f"Interval workflow '{wf.id}' missing interval_seconds."
                                )
                            nxt = _to_utc_iso(
                                now + timedelta(seconds=int(wf.trigger.interval_seconds))
                            )
                        else:
                            nxt = None
                            async with self._lock:
                                self._workflows[wid] = wf.model_copy(update={"enabled": False})
                                self._config_store.save(self._workflows)
                        self._run_store.set_cursor(
                            wid, last_run_utc=rec.finished_at_utc, next_run_utc=nxt
                        )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.exception("workflow_scheduler_iteration_failed")
                await self._record_loop_failure("scheduler", exc)

    async def _monitor_loop(self) -> None:
        interval = float(self._settings.workflows.monitor_poll_seconds)
        while self._running:
            await asyncio.sleep(interval)
            if not self._running:
                break
            try:
                observed = await self._monitor.poll(list(self._workflows.values()))
                for ev in observed:
                    wf = self._workflows.get(ev.workflow_id)
                    if wf is None or not wf.enabled:
                        continue
                    await self._execute_workflow(
                        wf,
                        trigger_source=f"event:{ev.event_kind}",
                        event_payload=ev.payload,
                    )
                self._loop_failure_counts["monitor"] = 0
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.exception("workflow_monitor_iteration_failed")
                await self._record_loop_failure("monitor", exc)

    async def _record_loop_failure(self, loop_name: str, exc: BaseException) -> None:
        count = self._loop_failure_counts.get(loop_name, 0) + 1
        self._loop_failure_counts[loop_name] = count
        if count == 3 or (count > 3 and count % 10 == 0):
            classified = classify_error(exc, service=f"Workflow {loop_name}")
            await self._bus.publish(
                SystemAlertEvent(
                    level="error",
                    message=(
                        f"Workflow {loop_name} failed {count}x in a row: "
                        f"{classified.format_with_hint()}"
                    ),
                    source="workflows.engine",
                )
            )

    def _on_state_changed(self, event: AssistantStateChangedEvent) -> None:
        if not self._running:
            return
        for wf in list(self._workflows.values()):
            if not wf.enabled or wf.trigger.type != "event":
                continue
            if wf.trigger.event_kind != "state_changed":
                continue
            target = (wf.trigger.state_target or "").strip().lower()
            if target and event.current.value.lower() != target:
                continue
            self._spawn_bg_task(
                self._execute_workflow(
                    wf,
                    trigger_source="event:state_changed",
                    event_payload={
                        "previous": event.previous.value,
                        "current": event.current.value,
                        "reason": event.reason,
                    },
                )
            )

    def _on_reminder_triggered(self, event: ReminderTriggeredEvent) -> None:
        if not self._running:
            return
        for wf in list(self._workflows.values()):
            if not wf.enabled or wf.trigger.type != "event":
                continue
            if wf.trigger.event_kind != "reminder_triggered":
                continue
            self._spawn_bg_task(
                self._execute_workflow(
                    wf,
                    trigger_source="event:reminder_triggered",
                    event_payload={
                        "alert_id": event.alert_id,
                        "kind": event.kind,
                        "title": event.title,
                    },
                )
            )

    async def _execute_workflow(
        self,
        wf: WorkflowDefinition,
        *,
        trigger_source: str,
        event_payload: dict[str, Any],
        bypass_cooldown: bool = False,
    ) -> WorkflowRunRecord:
        now = self._now_fn()
        now_ts = now.timestamp()
        if not bypass_cooldown and wf.cooldown_seconds > 0:
            last_ts = self._last_trigger_ts.get(wf.id)
            if last_ts is not None and (now_ts - last_ts) < wf.cooldown_seconds:
                return self._run_store.record_run(
                    workflow_id=wf.id,
                    workflow_name=wf.name,
                    trigger_source=trigger_source,
                    started_at_utc=_to_utc_iso(now),
                    finished_at_utc=_to_utc_iso(now),
                    status="skipped_cooldown",
                    summary=f"Skipped due to cooldown ({wf.cooldown_seconds}s).",
                    step_outputs={},
                )

        self._last_trigger_ts[wf.id] = now_ts
        started_utc = _to_utc_iso(now)
        context: dict[str, Any] = {"event": event_payload, "steps": {}}
        any_skipped_unattended = False
        had_non_skip_error = False
        succeeded_steps = 0
        errors: list[str] = []
        last_summary = f"Completed {wf.name}."

        for step in wf.steps:
            step_key = step.save_as or step.id
            try:
                if step.kind == "tool":
                    ok, out_data, err_msg, skipped = await self._execute_tool_step(
                        wf, step, context
                    )
                    context["steps"][step_key] = out_data
                    if skipped:
                        any_skipped_unattended = True
                        if not step.continue_on_error:
                            errors.append(err_msg)
                            break
                    elif not ok:
                        had_non_skip_error = True
                        errors.append(err_msg)
                        if not step.continue_on_error:
                            break
                    else:
                        succeeded_steps += 1
                elif step.kind == "ai_summarize":
                    prompt_txt = str(_render_template(step.prompt or "", context))
                    summary_txt, backend = await self._summarizer.summarize(
                        prompt=prompt_txt,
                        context=context,
                        provider=step.ai_provider,
                    )
                    context["steps"][step_key] = {"summary": summary_txt, "backend": backend}
                    last_summary = summary_txt
                    succeeded_steps += 1
                elif step.kind == "notify":
                    raw_msg = str(_render_template(step.message or "", context)).strip()
                    clean_msg = sanitize_bounded_text(raw_msg or wf.name, max_len=1000)
                    context["steps"][step_key] = {"notified": True, "message": clean_msg}
                    last_summary = clean_msg
                    await self._deliver_notification(wf, step.title, clean_msg, step.announce_voice)
                    succeeded_steps += 1
            except Exception as exc:
                had_non_skip_error = True
                classified = classify_error(exc, service=f"Workflow step '{step_key}'")
                err_str = classified.format_with_hint()
                errors.append(err_str)
                context["steps"][step_key] = {
                    "error": err_str,
                    "error_kind": classified.kind,
                    "recovery_hint": classified.recovery_hint,
                }
                if not step.continue_on_error:
                    break

        status: Literal["succeeded", "partial", "skipped_unattended", "failed"]
        if any_skipped_unattended and not had_non_skip_error:
            status = "skipped_unattended"
        elif errors:
            status = "partial" if succeeded_steps > 0 else "failed"
        else:
            status = "succeeded"

        finished_utc = _to_utc_iso(self._now_fn())
        err_joined = " | ".join(errors)
        if status in {"failed", "partial"} and err_joined:
            await self._emit_failure_alert(wf, status=status, error_text=err_joined)
        rec = self._run_store.record_run(
            workflow_id=wf.id,
            workflow_name=wf.name,
            trigger_source=trigger_source,
            started_at_utc=started_utc,
            finished_at_utc=finished_utc,
            status=status,
            summary=last_summary,
            step_outputs=context["steps"],
            error=err_joined,
        )
        self._run_store.set_cursor(wf.id, last_run_utc=finished_utc)

        await self._bus.publish(
            WorkflowTriggeredEvent(
                workflow_id=wf.id,
                workflow_name=wf.name,
                trigger_source=trigger_source,
                status=status,
                summary=last_summary[:300],
                source="workflows.engine",
            )
        )
        await self._emit_updated("run", wf.id, err_joined or None)
        return rec

    async def _execute_tool_step(
        self,
        wf: WorkflowDefinition,
        step: WorkflowStepSpec,
        context: dict[str, Any],
    ) -> tuple[bool, dict[str, Any], str, bool]:
        if step.tool_name is None:
            raise ValueError(f"Workflow '{wf.id}' tool step missing tool_name.")
        tool = self._registry.get(step.tool_name)
        if tool is None:
            msg = f"Workflow '{wf.id}' missing tool '{step.tool_name}'."
            self._audit.record(
                session_id=f"wf:{wf.id}",
                tool_name=step.tool_name,
                arguments=step.args,
                risk_tier=RiskTier.RESTRICTED.value,
                decision="denied_unknown",
                channel="workflow",
                outcome=msg,
                duration_ms=0.0,
            )
            return False, {"error": msg}, msg, False

        rendered_args = _render_template(step.args, context)
        if not isinstance(rendered_args, dict):
            rendered_args = {}
        try:
            validated_args = tool.args_schema.model_validate(rendered_args)
        except ValidationError as exc:
            msg = f"Invalid args for '{tool.name}': {exc}"
            return False, {"error": msg}, msg, False

        summary = tool.summarize_call(validated_args)
        decision = self._policy.evaluate(
            tool_name=tool.name,
            base_tier=tool.effective_risk_tier(validated_args),
            arguments=validated_args.model_dump(),
            path_keys=tool.path_arg_names,
            shell_keys=tool.shell_arg_names,
            requires_opt_in_key=tool.requires_opt_in_key,
            summary=summary,
            extra_paths=tool.extra_path_values(validated_args),
            custom_denial=tool.validate_safety(validated_args),
        )

        if decision.action == PolicyAction.DENY:
            self._audit.record(
                session_id=f"wf:{wf.id}",
                tool_name=tool.name,
                arguments=rendered_args,
                risk_tier=decision.tier.value,
                decision="denied_policy",
                channel="workflow",
                outcome=decision.reason,
                duration_ms=0.0,
            )
            return False, {"error": decision.reason}, decision.reason, False

        decision_label = "allowed_workflow"
        if decision.action == PolicyAction.REQUIRE_CONFIRMATION:
            if decision.tier == RiskTier.CONFIRM and wf.allow_unattended_tier2:
                decision_label = "allowed_workflow_preauthorized"
            elif self._is_awake_fn():
                sanitized_args = sanitize_arguments(rendered_args)
                approved = await self._confirm_live(
                    tool.name, decision.tier, decision.summary, sanitized_args
                )
                if not approved:
                    msg = f"Workflow step '{tool.name}' denied by user."
                    self._audit.record(
                        session_id=f"wf:{wf.id}",
                        tool_name=tool.name,
                        arguments=rendered_args,
                        risk_tier=decision.tier.value,
                        decision="denied_user",
                        channel="workflow",
                        outcome=msg,
                        duration_ms=0.0,
                    )
                    return False, {"skipped": True, "error": msg}, msg, True
                decision_label = "allowed_workflow_live"
            else:
                msg = (
                    f"Workflow '{wf.name}' skipped unattended {decision.tier.value.upper()} step "
                    f"'{tool.name}' (enable 'Allow Unattended Tier-2' to pre-authorize)."
                )
                self._audit.record(
                    session_id=f"wf:{wf.id}",
                    tool_name=tool.name,
                    arguments=rendered_args,
                    risk_tier=decision.tier.value,
                    decision="skipped_unattended",
                    channel="workflow",
                    outcome=msg,
                    duration_ms=0.0,
                )
                await self._bus.publish(
                    SystemAlertEvent(level="warning", message=msg, source="workflows.engine")
                )
                return False, {"skipped_unattended": True, "error": msg}, msg, True

        max_attempts = max(0, int(step.max_retries)) + 1
        last_err = ""
        last_kind = "unknown"
        last_hint = ""
        for attempt in range(max_attempts):
            try:
                result = await tool.execute(validated_args)
            except Exception as exc:
                classified = classify_error(exc, service=tool.name)
                last_err = classified.format_with_hint()
                last_kind = classified.kind
                last_hint = classified.recovery_hint
                if classified.retryable and attempt + 1 < max_attempts:
                    delay = min(10.0, float(step.retry_backoff_seconds) * (3**attempt))
                    logger.warning(
                        "workflow_step_retrying",
                        workflow_id=wf.id,
                        tool_name=tool.name,
                        attempt=attempt + 1,
                        delay_s=delay,
                        error_kind=classified.kind,
                    )
                    await asyncio.sleep(delay)
                    continue
                self._audit.record(
                    session_id=f"wf:{wf.id}",
                    tool_name=tool.name,
                    arguments=rendered_args,
                    risk_tier=decision.tier.value,
                    decision="tool_error",
                    channel="workflow",
                    outcome=last_err,
                    duration_ms=0.0,
                )
                return (
                    False,
                    {"error": last_err, "error_kind": last_kind, "recovery_hint": last_hint},
                    last_err,
                    False,
                )

            if result.success:
                self._audit.record(
                    session_id=f"wf:{wf.id}",
                    tool_name=tool.name,
                    arguments=rendered_args,
                    risk_tier=decision.tier.value,
                    decision=decision_label,
                    channel="workflow",
                    outcome="OK",
                    duration_ms=0.0,
                )
                return True, dict(result.data), "", False

            raw_err = result.error or f"Tool '{tool.name}' returned failure."
            classified = classify_error(raw_err, service=tool.name)
            last_err = classified.format_with_hint()
            last_kind = classified.kind
            last_hint = classified.recovery_hint
            if classified.retryable and attempt + 1 < max_attempts:
                delay = min(10.0, float(step.retry_backoff_seconds) * (3**attempt))
                logger.warning(
                    "workflow_step_retrying",
                    workflow_id=wf.id,
                    tool_name=tool.name,
                    attempt=attempt + 1,
                    delay_s=delay,
                    error_kind=classified.kind,
                )
                await asyncio.sleep(delay)
                continue
            break

        self._audit.record(
            session_id=f"wf:{wf.id}",
            tool_name=tool.name,
            arguments=rendered_args,
            risk_tier=decision.tier.value,
            decision="tool_error",
            channel="workflow",
            outcome=last_err,
            duration_ms=0.0,
        )
        return (
            False,
            {"error": last_err, "error_kind": last_kind, "recovery_hint": last_hint},
            last_err,
            False,
        )

    async def _emit_failure_alert(
        self, wf: WorkflowDefinition, *, status: str, error_text: str
    ) -> None:
        title = f"Workflow {status.capitalize()}: {wf.name}"
        clean_err = sanitize_bounded_text(error_text, max_len=400)
        await self._bus.publish(
            SystemAlertEvent(
                level="error",
                message=f"[{title}] {clean_err}",
                source="workflows.engine",
            )
        )
        now = self._now_fn()
        in_quiet = is_within_quiet_hours(
            now,
            self._settings.workflows.quiet_hours_start,
            self._settings.workflows.quiet_hours_end,
        )
        if (
            self._toast_notifier is not None
            and self._settings.tools.enable_windows_toasts
            and (wf.quiet_hours_bypass or not in_quiet)
        ):
            self._spawn_bg_task(asyncio.to_thread(self._toast_notifier, title, clean_err))

    async def _confirm_live(
        self,
        tool_name: str,
        tier: RiskTier,
        summary: str,
        sanitized_args: dict[str, Any],
    ) -> bool:
        steps: tuple[tuple[int, int, str], ...] = (
            (
                (1, 2, f"Workflow step '{tool_name}' is Tier 3 Restricted."),
                (2, 2, f"FINAL WARNING (2/2): Confirm workflow step '{tool_name}'."),
            )
            if tier == RiskTier.RESTRICTED
            else ((1, 1, ""),)
        )
        for step_num, total_steps, warn in steps:
            ok, _ch = await self._confirmations.request_confirmation(
                tool_name=tool_name,
                summary=summary,
                risk_tier=tier,
                arguments=sanitized_args,
                step=step_num,
                total_steps=total_steps,
                warning_message=warn,
            )
            if not ok:
                return False
        return True

    async def _deliver_notification(
        self,
        wf: WorkflowDefinition,
        title: str,
        message: str,
        announce_voice: bool,
    ) -> None:
        now = self._now_fn()
        in_quiet = is_within_quiet_hours(
            now,
            self._settings.workflows.quiet_hours_start,
            self._settings.workflows.quiet_hours_end,
        )
        await self._bus.publish(
            SystemAlertEvent(
                level="info",
                message=f"[{title}] {message}",
                source="workflows.engine",
            )
        )
        if (
            self._toast_notifier is not None
            and self._settings.tools.enable_windows_toasts
            and (wf.quiet_hours_bypass or not in_quiet)
        ):
            self._spawn_bg_task(asyncio.to_thread(self._toast_notifier, title, message))
        if announce_voice:
            self._pending_announcements.append((f"{wf.name}: {message}", wf.quiet_hours_bypass))

    def _find_snapshot(self, workflow_id: str) -> WorkflowStatusSnapshot:
        for snap in self.list_workflows():
            if snap.id == workflow_id:
                return snap
        raise KeyError(f"Workflow '{workflow_id}' not found.")

    async def _emit_updated(
        self,
        operation: Literal["scan", "add", "update", "enable", "disable", "remove", "run", "error"],
        workflow_id: str | None,
        error: str | None,
    ) -> None:
        await self._bus.publish(
            WorkflowUpdatedEvent(
                operation=operation,
                workflow_id=workflow_id,
                enabled_count=self.enabled_count(),
                error=error,
                source="workflows.engine",
            )
        )


__all__ = ["WorkflowEngine", "WorkflowStatusSnapshot"]

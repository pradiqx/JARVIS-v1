"""Unit tests for pure-Python 5-field cron evaluator, quiet hours, and workflow stores."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from jarvis.config.settings import load_settings
from jarvis.security.path_guard import PathGuard
from jarvis.workflows import (
    WorkflowConfigStore,
    WorkflowDefinition,
    WorkflowRunStore,
    WorkflowStepSpec,
    WorkflowTriggerSpec,
    is_within_quiet_hours,
    next_cron_fire,
    parse_cron_expression,
)


def test_cron_parser_macros_steps_weekdays_and_leap_year() -> None:
    sched = parse_cron_expression("30 8 * * 1-5")
    fri = datetime(2026, 12, 25, 8, 29)  # Friday 08:29
    nxt = sched.next_after(fri)
    assert nxt == datetime(2026, 12, 25, 8, 30)

    # Next after Friday 08:30 skips Sat & Sun cleanly -> Monday Dec 28
    nxt2 = sched.next_after(nxt)
    assert nxt2 == datetime(2026, 12, 28, 8, 30)

    # Step & Sunday=7 handling
    sun7 = parse_cron_expression("*/15 * * * 7")
    sat = datetime(2026, 12, 26, 23, 50)
    assert sun7.next_after(sat) == datetime(2026, 12, 27, 0, 0)

    # Leap-day cron 29 Feb jumps cleanly from 2026 to 2028
    leap_next = next_cron_fire("0 9 29 2 *", datetime(2026, 3, 1, 0, 0))
    assert leap_next == datetime(2028, 2, 29, 9, 0)

    # Macro @weekdays
    wk = next_cron_fire("@weekdays", datetime(2026, 12, 26, 12, 0))
    assert wk == datetime(2026, 12, 28, 9, 0)

    with pytest.raises(ValueError):
        parse_cron_expression("not a cron")
    with pytest.raises(ValueError):
        parse_cron_expression("65 * * * *")


def test_quiet_hours_overnight_and_same_day() -> None:
    assert is_within_quiet_hours(datetime(2026, 12, 24, 23, 15), "23:00", "07:00") is True
    assert is_within_quiet_hours(datetime(2026, 12, 25, 2, 45), "23:00", "07:00") is True
    assert is_within_quiet_hours(datetime(2026, 12, 25, 7, 0), "23:00", "07:00") is False
    assert is_within_quiet_hours(datetime(2026, 12, 25, 14, 0), "23:00", "07:00") is False
    assert is_within_quiet_hours(datetime(2026, 12, 25, 13, 30), "13:00", "14:00") is True
    assert is_within_quiet_hours(datetime(2026, 12, 25, 14, 30), "13:00", "14:00") is False
    assert is_within_quiet_hours(datetime(2026, 12, 25, 12, 0), "00:00", "00:00") is False


def test_workflow_stores_and_path_guard_protection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    guard = PathGuard(settings.security)
    assert guard.check_path(settings.workflows_config_path).allowed is False

    cfg_store = WorkflowConfigStore(settings.workflows_config_path)
    wf = WorkflowDefinition(
        id="daily_status",
        name="Daily Status",
        trigger=WorkflowTriggerSpec(type="cron", cron_expr="0 9 * * *"),
        steps=[
            WorkflowStepSpec(id="sys", kind="tool", tool_name="get_system_status", args={}),
            WorkflowStepSpec(id="alert", kind="notify", message="Ready", announce_voice=False),
        ],
    )
    cfg_store.save({"daily_status": wf})
    loaded = cfg_store.load()
    assert (
        "daily_status" in loaded
        and loaded["daily_status"].steps[0].tool_name == "get_system_status"
    )

    run_store = WorkflowRunStore(settings.db_path, max_runs_history=20)
    now = datetime.now(UTC)
    run_store.set_cursor("daily_status", next_run_utc=(now + timedelta(hours=1)).isoformat())
    cursor = run_store.get_cursor("daily_status")
    assert cursor.next_run_utc is not None

    for i in range(25):
        ts = (now + timedelta(seconds=i)).isoformat()
        run_store.record_run(
            workflow_id="daily_status",
            workflow_name="Daily Status",
            trigger_source="cron",
            started_at_utc=ts,
            finished_at_utc=ts,
            status="succeeded",
            summary=f"run {i}",
            step_outputs={"idx": i},
        )
    recent = run_store.recent_runs(workflow_id="daily_status", limit=50)
    assert len(recent) == 20
    assert recent[0].summary == "run 24"


def test_voice_phrase_trigger_validation_and_tanglish_normalization() -> None:
    trig = WorkflowTriggerSpec(
        type="voice_phrase",
        voice_phrases=["Morning Briefing!", "வணக்கம் update", "morning briefing"],
    )
    assert trig.voice_phrases == ["morning briefing", "vanakkam update"]
    assert trig.summary().startswith('voice: "morning briefing"')

    with pytest.raises(ValueError, match="phrase"):
        WorkflowTriggerSpec(type="voice_phrase", voice_phrases=["   ", "!!!"])

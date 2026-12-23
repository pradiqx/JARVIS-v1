"""Unit tests for SQLite-backed timers, alarms, reminders, notes, and tasks."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from jarvis.tools.builtin.productivity import (
    AddReminderArgs,
    AddReminderTool,
    ManageAlertsArgs,
    ManageAlertsTool,
    ManageNotesTasksArgs,
    ManageNotesTasksTool,
    ProductivityStore,
    SetAlarmArgs,
    SetAlarmTool,
    SetTimerArgs,
    SetTimerTool,
    parse_alarm_time,
)


def test_parse_alarm_time_supports_12h_24h_iso_and_rollover() -> None:
    tz = timezone(timedelta(hours=5, minutes=30))
    now = datetime(2026, 12, 21, 14, 0, 0, tzinfo=tz)

    evening = parse_alarm_time("7:30 PM", now_local=now)
    assert evening.date() == now.date()
    assert (evening.hour, evening.minute) == (19, 30)

    # Past morning clock rolls over cleanly to next day
    morning = parse_alarm_time("07:15", now_local=now)
    assert morning.date() == (now + timedelta(days=1)).date()
    assert (morning.hour, morning.minute) == (7, 15)

    with pytest.raises(ValueError):
        parse_alarm_time("25:99", now_local=now)


async def test_productivity_store_timers_alarms_reminders_and_persistence(tmp_path: Path) -> None:
    db_path = tmp_path / "data" / "jarvis_memory.db"
    store = ProductivityStore(db_path)

    # Create timer & reminder via tools
    t_res = await SetTimerTool(store).execute(SetTimerArgs(seconds=10, label="Tea"))
    assert t_res.success is True
    timer_id = t_res.data["alert"]["id"]

    a_res = await SetAlarmTool(store).execute(SetAlarmArgs(time_str="11:59 PM", label="Night"))
    assert a_res.success is True

    r_res = await AddReminderTool(store).execute(
        AddReminderArgs(message="Call Mom", in_minutes=0.05)
    )
    assert r_res.success is True

    # Before trigger -> nothing due
    assert store.poll_due_alerts(now=datetime.now(UTC) - timedelta(seconds=1)) == []

    # After 15 seconds -> timer and 3s reminder fire EXACTLY once
    future = datetime.now(UTC) + timedelta(seconds=15)
    due = store.poll_due_alerts(now=future)
    assert {item.title for item in due} == {"Tea", "Call Mom"}
    assert store.poll_due_alerts(now=future + timedelta(seconds=5)) == []

    # Survives store re-instantiation across restart
    reopened = ProductivityStore(db_path)
    listed = await ManageAlertsTool(reopened).execute(ManageAlertsArgs(action="list"))
    assert listed.data["count"] == 3

    dismissed = await ManageAlertsTool(reopened).execute(
        ManageAlertsArgs(action="dismiss", alert_id=timer_id)
    )
    assert dismissed.data["updated_count"] == 1

    cancelled = await ManageAlertsTool(reopened).execute(
        ManageAlertsArgs(action="cancel", kind="alarm")
    )
    assert cancelled.data["updated_count"] == 1


async def test_notes_and_tasks_crud(tmp_path: Path) -> None:
    store = ProductivityStore(tmp_path / "jarvis_memory.db")
    tool = ManageNotesTasksTool(store)

    add1 = await tool.execute(ManageNotesTasksArgs(action="add", kind="task", content="Buy milk"))
    add2 = await tool.execute(
        ManageNotesTasksArgs(action="add", kind="note", content="WiFi pass: jarvis")
    )
    assert add1.success and add2.success
    task_id = add1.data["item"]["id"]
    note_id = add2.data["item"]["id"]

    await tool.execute(ManageNotesTasksArgs(action="complete", item_id=task_id))
    active_tasks = await tool.execute(
        ManageNotesTasksArgs(action="list", kind="task", include_completed=False)
    )
    assert active_tasks.data["count"] == 0

    all_items = await tool.execute(
        ManageNotesTasksArgs(action="list", kind="all", include_completed=True)
    )
    assert all_items.data["count"] == 2

    deleted = await tool.execute(ManageNotesTasksArgs(action="delete", item_id=note_id))
    assert deleted.success is True

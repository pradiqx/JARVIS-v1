"""Curated 1-click starter workflow templates (installed disabled by default)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from jarvis.config.settings import JarvisSettings
from jarvis.workflows.config import (
    WorkflowDefinition,
    WorkflowStepSpec,
    WorkflowTriggerSpec,
)


@dataclass(frozen=True)
class WorkflowTemplateSpec:
    """UI metadata + builder blueprint for a curated starter workflow."""

    id: str
    name: str
    category: str
    description: str


WORKFLOW_TEMPLATES: tuple[WorkflowTemplateSpec, ...] = (
    WorkflowTemplateSpec(
        id="morning_briefing",
        name="Morning Briefing",
        category="Daily Routine",
        description=(
            "Weekdays at 8:00 AM: gather weather + open tasks, summarize cleanly, and "
            "announce when awake."
        ),
    ),
    WorkflowTemplateSpec(
        id="low_battery_saver",
        name="Low Battery Saver",
        category="PC Power",
        description=(
            "When battery drops below 20% on battery power: lower volume & brightness and alert."
        ),
    ),
    WorkflowTemplateSpec(
        id="downloads_organizer_alert",
        name="Downloads Folder Alert",
        category="Files",
        description="Notify immediately when a new file arrives inside your Downloads folder.",
    ),
    WorkflowTemplateSpec(
        id="clipboard_url_summary",
        name="Clipboard Change Assistant",
        category="Productivity",
        description=(
            "Detect non-sensitive clipboard updates (ignores password managers & .env) and notify."
        ),
    ),
    WorkflowTemplateSpec(
        id="pomodoro_focus_break",
        name="Focus Break Reminder",
        category="Wellbeing",
        description="Every 50 minutes: remind you gently to stretch, rest your eyes, and hydrate.",
    ),
    WorkflowTemplateSpec(
        id="docs_auto_reindex",
        name="Auto-Index New Documents",
        category="Files",
        description=(
            "Watch Documents folder and auto-index newly saved PDF, Word, Markdown, or code files."
        ),
    ),
    WorkflowTemplateSpec(
        id="voice_morning_briefing",
        name="Voice: Morning Workspace Briefing",
        category="Workspace (Voice)",
        description=(
            "Say 'morning briefing' or 'kalai update': weather + tasks + calendar + Gmail summary."
        ),
    ),
    WorkflowTemplateSpec(
        id="voice_meeting_prep",
        name="Voice: Meeting Prep Brief",
        category="Workspace (Voice)",
        description=(
            "Say 'meeting prep' or 'adutha meeting': next events + related emails, Drive & tasks."
        ),
    ),
    WorkflowTemplateSpec(
        id="voice_focus_mode",
        name="Voice: Work / Focus Mode",
        category="Workspace (Voice)",
        description=(
            "Say 'work mode', 'focus mode', or 'vela start': check tasks, set volume 30%, "
            "and list open windows."
        ),
    ),
    WorkflowTemplateSpec(
        id="voice_eod_wrapup",
        name="Voice: End-of-Day Wrap-Up",
        category="Workspace (Voice)",
        description=(
            "Say 'end of day' or 'inniku summary': unread emails + calendar + open tasks wrap-up."
        ),
    ),
    WorkflowTemplateSpec(
        id="voice_inbox_triage",
        name="Voice: Quick Inbox Triage",
        category="Workspace (Voice)",
        description=(
            "Say 'inbox triage' or 'check inbox': summarize unread emails & suggest follow-ups."
        ),
    ),
)

_TEMPLATES_BY_ID: dict[str, WorkflowTemplateSpec] = {t.id: t for t in WORKFLOW_TEMPLATES}


def list_workflow_templates() -> list[WorkflowTemplateSpec]:
    """Return curated workflow starter templates."""
    return list(WORKFLOW_TEMPLATES)


def build_workflow_from_template(
    template_id: str,
    settings: JarvisSettings,
    *,
    enabled: bool = True,
) -> WorkflowDefinition:
    """Instantiate a validated WorkflowDefinition from a curated template ID."""
    if template_id not in _TEMPLATES_BY_ID:
        raise KeyError(f"Unknown workflow template '{template_id}'.")

    if template_id == "morning_briefing":
        return WorkflowDefinition(
            id="morning_briefing",
            name="Morning Briefing",
            description="Weekdays 8:00 AM weather + tasks briefing.",
            enabled=enabled,
            allow_unattended_tier2=False,
            cooldown_seconds=300,
            trigger=WorkflowTriggerSpec(type="cron", cron_expr="0 8 * * 1-5"),
            steps=[
                WorkflowStepSpec(
                    id="weather",
                    kind="tool",
                    tool_name="get_weather",
                    args={},
                    save_as="weather",
                    continue_on_error=True,
                ),
                WorkflowStepSpec(
                    id="tasks",
                    kind="tool",
                    tool_name="manage_notes_tasks",
                    args={"action": "list", "include_completed": False},
                    save_as="tasks",
                    continue_on_error=True,
                ),
                WorkflowStepSpec(
                    id="calendar",
                    kind="tool",
                    tool_name="conn_gcal_list_events",
                    args={"max_results": 5},
                    save_as="calendar",
                    continue_on_error=True,
                ),
                WorkflowStepSpec(
                    id="gmail",
                    kind="tool",
                    tool_name="conn_gmail_list",
                    args={"label": "INBOX", "max_results": 5},
                    save_as="gmail",
                    continue_on_error=True,
                ),
                WorkflowStepSpec(
                    id="briefing",
                    kind="ai_summarize",
                    prompt=(
                        "Create a crisp 3-sentence morning briefing in English summarizing "
                        "today's weather, open tasks, calendar events, and unread emails."
                    ),
                    ai_provider=settings.workflows.ai_provider,
                    save_as="summary",
                    continue_on_error=True,
                ),
                WorkflowStepSpec(
                    id="announce",
                    kind="notify",
                    title="Morning Briefing",
                    message="{steps.summary.summary}",
                    announce_voice=True,
                ),
            ],
        )

    if template_id == "low_battery_saver":
        return WorkflowDefinition(
            id="low_battery_saver",
            name="Low Battery Saver (<20%)",
            description="Lower volume & brightness when battery drops below 20%.",
            enabled=enabled,
            allow_unattended_tier2=False,
            cooldown_seconds=600,
            trigger=WorkflowTriggerSpec(
                type="event",
                event_kind="battery_below",
                threshold=20.0,
            ),
            steps=[
                WorkflowStepSpec(
                    id="dim_screen",
                    kind="tool",
                    tool_name="screen_brightness",
                    args={"action": "set", "level": 40},
                    continue_on_error=True,
                ),
                WorkflowStepSpec(
                    id="lower_vol",
                    kind="tool",
                    tool_name="audio_volume",
                    args={"action": "set", "level": 35},
                    continue_on_error=True,
                ),
                WorkflowStepSpec(
                    id="alert",
                    kind="notify",
                    title="Low Battery Saver",
                    message=("Battery dropped to {event.percent}%. Reduced brightness and volume."),
                    announce_voice=True,
                ),
            ],
        )

    if template_id == "downloads_organizer_alert":
        downloads_dir = Path.home() / "Downloads"
        watch_target = str(downloads_dir if downloads_dir.exists() else settings.jarvis_home)
        return WorkflowDefinition(
            id="downloads_organizer_alert",
            name="Downloads Folder Alert",
            description="Notify cleanly when new files appear in Downloads.",
            enabled=enabled,
            allow_unattended_tier2=False,
            cooldown_seconds=15,
            trigger=WorkflowTriggerSpec(
                type="event",
                event_kind="file_created",
                watch_path=watch_target,
            ),
            steps=[
                WorkflowStepSpec(
                    id="notify_file",
                    kind="notify",
                    title="New File Downloaded",
                    message="New file detected: {event.filename} in {event.directory}",
                    announce_voice=False,
                ),
            ],
        )

    if template_id == "clipboard_url_summary":
        return WorkflowDefinition(
            id="clipboard_url_summary",
            name="Clipboard Change Assistant",
            description="Alert when clipboard updates outside sensitive windows.",
            enabled=enabled,
            allow_unattended_tier2=False,
            cooldown_seconds=15,
            trigger=WorkflowTriggerSpec(type="event", event_kind="clipboard_changed"),
            steps=[
                WorkflowStepSpec(
                    id="notify_clip",
                    kind="notify",
                    title="Clipboard Updated",
                    message="Captured clipboard update ({event.length} chars): {event.preview}",
                    announce_voice=False,
                ),
            ],
        )

    if template_id == "docs_auto_reindex":
        docs_dir = Path.home() / "Documents"
        watch_target = str(docs_dir if docs_dir.exists() else settings.data_path)
        return WorkflowDefinition(
            id="docs_auto_reindex",
            name="Auto-Index New Documents",
            description="Auto-index newly created files in Documents into local RAG workspace.",
            enabled=enabled,
            allow_unattended_tier2=False,
            cooldown_seconds=10,
            trigger=WorkflowTriggerSpec(
                type="event",
                event_kind="file_created",
                watch_path=watch_target,
            ),
            steps=[
                WorkflowStepSpec(
                    id="index_doc",
                    kind="tool",
                    tool_name="manage_documents",
                    args={"action": "index_path", "path": "{event.path}"},
                    save_as="rag_index",
                    continue_on_error=True,
                ),
                WorkflowStepSpec(
                    id="notify_rag",
                    kind="notify",
                    title="Document Indexed",
                    message="Indexed new file into RAG workspace: {event.filename}",
                    announce_voice=False,
                ),
            ],
        )

    if template_id == "voice_morning_briefing":
        return WorkflowDefinition(
            id="voice_morning_briefing",
            name="Morning Workspace Briefing",
            description="Voice-triggered weather + tasks + calendar + Gmail briefing.",
            enabled=enabled,
            allow_unattended_tier2=False,
            cooldown_seconds=30,
            trigger=WorkflowTriggerSpec(
                type="voice_phrase",
                voice_phrases=["morning briefing", "kalai update", "daily briefing", "enna update"],
            ),
            steps=[
                WorkflowStepSpec(
                    id="weather",
                    kind="tool",
                    tool_name="get_weather",
                    args={},
                    save_as="weather",
                    continue_on_error=True,
                ),
                WorkflowStepSpec(
                    id="tasks",
                    kind="tool",
                    tool_name="manage_notes_tasks",
                    args={"action": "list", "include_completed": False},
                    save_as="tasks",
                    continue_on_error=True,
                ),
                WorkflowStepSpec(
                    id="calendar",
                    kind="tool",
                    tool_name="conn_gcal_list_events",
                    args={"max_results": 5},
                    save_as="calendar",
                    continue_on_error=True,
                ),
                WorkflowStepSpec(
                    id="gmail",
                    kind="tool",
                    tool_name="conn_gmail_list",
                    args={"label": "INBOX", "max_results": 5},
                    save_as="gmail",
                    continue_on_error=True,
                ),
                WorkflowStepSpec(
                    id="briefing",
                    kind="ai_summarize",
                    prompt=(
                        "Give a crisp 3-sentence morning briefing in English or Tanglish "
                        "covering weather, open tasks, upcoming calendar events, and inbox emails."
                    ),
                    ai_provider=settings.workflows.ai_provider,
                    save_as="summary",
                    continue_on_error=True,
                ),
                WorkflowStepSpec(
                    id="announce",
                    kind="notify",
                    title="Morning Workspace Briefing",
                    message="{steps.summary.summary}",
                    announce_voice=True,
                ),
            ],
        )

    if template_id == "voice_meeting_prep":
        return WorkflowDefinition(
            id="voice_meeting_prep",
            name="Meeting Prep Brief",
            description="Voice-triggered prep using next Calendar events, Gmail, Drive, and tasks.",
            enabled=enabled,
            allow_unattended_tier2=False,
            cooldown_seconds=30,
            trigger=WorkflowTriggerSpec(
                type="voice_phrase",
                voice_phrases=[
                    "meeting prep",
                    "next meeting",
                    "adutha meeting",
                    "prepare for meeting",
                ],
            ),
            steps=[
                WorkflowStepSpec(
                    id="calendar",
                    kind="tool",
                    tool_name="conn_gcal_list_events",
                    args={"max_results": 3},
                    save_as="calendar",
                    continue_on_error=True,
                ),
                WorkflowStepSpec(
                    id="gmail",
                    kind="tool",
                    tool_name="conn_gmail_list",
                    args={"label": "INBOX", "max_results": 5},
                    save_as="gmail",
                    continue_on_error=True,
                ),
                WorkflowStepSpec(
                    id="drive",
                    kind="tool",
                    tool_name="conn_gdrive_files",
                    args={"action": "list", "max_results": 5},
                    save_as="drive",
                    continue_on_error=True,
                ),
                WorkflowStepSpec(
                    id="tasks",
                    kind="tool",
                    tool_name="manage_notes_tasks",
                    args={"action": "list", "include_completed": False},
                    save_as="tasks",
                    continue_on_error=True,
                ),
                WorkflowStepSpec(
                    id="prep_summary",
                    kind="ai_summarize",
                    prompt=(
                        "Prepare a brief meeting checklist highlighting the next calendar event "
                        "and any relevant emails, Drive files, or open tasks."
                    ),
                    ai_provider=settings.workflows.ai_provider,
                    save_as="summary",
                    continue_on_error=True,
                ),
                WorkflowStepSpec(
                    id="announce",
                    kind="notify",
                    title="Meeting Prep Brief",
                    message="{steps.summary.summary}",
                    announce_voice=True,
                ),
            ],
        )

    if template_id == "voice_focus_mode":
        return WorkflowDefinition(
            id="voice_focus_mode",
            name="Work / Focus Mode",
            description="Safe focus setup: list open tasks, set volume to 30%, list open apps.",
            enabled=enabled,
            allow_unattended_tier2=False,
            cooldown_seconds=30,
            trigger=WorkflowTriggerSpec(
                type="voice_phrase",
                voice_phrases=["work mode", "focus mode", "vela start", "start working"],
            ),
            steps=[
                WorkflowStepSpec(
                    id="tasks",
                    kind="tool",
                    tool_name="manage_notes_tasks",
                    args={"action": "list", "include_completed": False},
                    save_as="tasks",
                    continue_on_error=True,
                ),
                WorkflowStepSpec(
                    id="lower_volume",
                    kind="tool",
                    tool_name="audio_volume",
                    args={"action": "set", "level": 30},
                    save_as="volume",
                    continue_on_error=True,
                ),
                WorkflowStepSpec(
                    id="windows",
                    kind="tool",
                    tool_name="list_running_apps",
                    args={},
                    save_as="windows",
                    continue_on_error=True,
                ),
                WorkflowStepSpec(
                    id="announce",
                    kind="notify",
                    title="Focus Mode Active",
                    message="Focus mode started. Volume adjusted and open tasks checked.",
                    announce_voice=True,
                ),
            ],
        )

    if template_id == "voice_eod_wrapup":
        return WorkflowDefinition(
            id="voice_eod_wrapup",
            name="End-of-Day Wrap-Up",
            description="Voice-triggered evening summary of unread emails, calendar, and tasks.",
            enabled=enabled,
            allow_unattended_tier2=False,
            cooldown_seconds=30,
            trigger=WorkflowTriggerSpec(
                type="voice_phrase",
                voice_phrases=["end of day", "wrap up", "inniku summary", "day summary"],
            ),
            steps=[
                WorkflowStepSpec(
                    id="unread",
                    kind="tool",
                    tool_name="conn_gmail_list",
                    args={"query": "is:unread", "label": "INBOX", "max_results": 8},
                    save_as="unread",
                    continue_on_error=True,
                ),
                WorkflowStepSpec(
                    id="calendar",
                    kind="tool",
                    tool_name="conn_gcal_list_events",
                    args={"max_results": 5},
                    save_as="calendar",
                    continue_on_error=True,
                ),
                WorkflowStepSpec(
                    id="tasks",
                    kind="tool",
                    tool_name="manage_notes_tasks",
                    args={"action": "list", "include_completed": False},
                    save_as="tasks",
                    continue_on_error=True,
                ),
                WorkflowStepSpec(
                    id="wrapup",
                    kind="ai_summarize",
                    prompt=(
                        "Create a concise end-of-day wrap-up listing remaining open tasks, "
                        "unread inbox highlights, and upcoming calendar items."
                    ),
                    ai_provider=settings.workflows.ai_provider,
                    save_as="summary",
                    continue_on_error=True,
                ),
                WorkflowStepSpec(
                    id="announce",
                    kind="notify",
                    title="End-of-Day Wrap-Up",
                    message="{steps.summary.summary}",
                    announce_voice=True,
                ),
            ],
        )

    if template_id == "voice_inbox_triage":
        return WorkflowDefinition(
            id="voice_inbox_triage",
            name="Quick Inbox Triage",
            description="Voice-triggered unread Gmail scan categorizing urgent replies & tasks.",
            enabled=enabled,
            allow_unattended_tier2=False,
            cooldown_seconds=30,
            trigger=WorkflowTriggerSpec(
                type="voice_phrase",
                voice_phrases=["inbox triage", "check inbox", "unread emails", "email check"],
            ),
            steps=[
                WorkflowStepSpec(
                    id="unread",
                    kind="tool",
                    tool_name="conn_gmail_list",
                    args={"query": "is:unread", "label": "INBOX", "max_results": 10},
                    save_as="unread",
                    continue_on_error=True,
                ),
                WorkflowStepSpec(
                    id="tasks",
                    kind="tool",
                    tool_name="manage_notes_tasks",
                    args={"action": "list", "include_completed": False},
                    save_as="tasks",
                    continue_on_error=True,
                ),
                WorkflowStepSpec(
                    id="triage",
                    kind="ai_summarize",
                    prompt=(
                        "Triage these unread emails into urgent, needs reply, and can skip; "
                        "suggest any clear follow-up tasks."
                    ),
                    ai_provider=settings.workflows.ai_provider,
                    save_as="summary",
                    continue_on_error=True,
                ),
                WorkflowStepSpec(
                    id="announce",
                    kind="notify",
                    title="Inbox Triage",
                    message="{steps.summary.summary}",
                    announce_voice=True,
                ),
            ],
        )

    return WorkflowDefinition(
        id="pomodoro_focus_break",
        name="Focus Break Reminder",
        description="Gentle break reminder every 50 minutes.",
        enabled=enabled,
        allow_unattended_tier2=False,
        cooldown_seconds=60,
        trigger=WorkflowTriggerSpec(type="interval", interval_seconds=3000),
        steps=[
            WorkflowStepSpec(
                id="break_cue",
                kind="notify",
                title="Focus Break",
                message="You have worked 50 minutes. Take a quick stretch and drink water.",
                announce_voice=True,
            ),
        ],
    )


__all__ = [
    "WORKFLOW_TEMPLATES",
    "WorkflowTemplateSpec",
    "build_workflow_from_template",
    "list_workflow_templates",
]

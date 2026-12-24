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
                    id="briefing",
                    kind="ai_summarize",
                    prompt=(
                        "Create a crisp 2-sentence morning briefing in English summarizing "
                        "today's weather and open tasks."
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

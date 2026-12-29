"""Pure-Python data collectors and safe serializers for the JARVIS Native Desktop App."""

from __future__ import annotations

import json
import os
import platform
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
import psutil

from jarvis.audio import list_audio_devices
from jarvis.brain.voices import list_prebuilt_voices
from jarvis.config.logging_setup import get_logger, redact_text
from jarvis.config.settings import JarvisSettings, describe_gemini_key_source
from jarvis.connectors.manager import CustomConnectorRecord
from jarvis.mcp_client.client_manager import MCPServerRecord
from jarvis.memory.profile_store import ProfileFact, ProfileHistoryEntry
from jarvis.onboarding.desktop import OnboardingCheckItem
from jarvis.plugins.lifecycle import PluginRecord
from jarvis.rag.store import RagChunkMatch, RagDocumentRecord
from jarvis.security.audit_logger import AuditEntry
from jarvis.security.policy_engine import SecurityPolicyEngine
from jarvis.tools.base import BaseTool
from jarvis.tools.builtin.apps_launcher import WindowsAppLauncherBackend
from jarvis.tools.builtin.files_clipboard import _is_protected_entry
from jarvis.workflows.config import WorkflowRunRecord
from jarvis.workflows.engine import WorkflowStatusSnapshot
from jarvis.workflows.templates import WorkflowTemplateSpec

_PROCESS_START_MONOTONIC = time.monotonic()
logger = get_logger("jarvis.native_app.collectors")


def format_bytes(num_bytes: int | float) -> str:
    """Return a clean human-readable byte string without synthetic rounding noise."""
    val = float(max(0, num_bytes))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if val < 1024.0 or unit == "TB":
            if unit == "B":
                return f"{int(val)} B"
            return f"{val:.1f} {unit}"
        val /= 1024.0
    return f"{int(num_bytes)} B"


def friendly_state_summary(state_name: str, *, is_offline: bool) -> tuple[str, str]:
    """Translate internal state machine names into calm everyday English labels."""
    upper = str(state_name or "SLEEPING").upper()
    if upper == "SLEEPING":
        return (
            "Asleep",
            "JARVIS is resting. Say the wake word or click Wake Up whenever you want help.",
        )
    if upper == "LISTENING":
        mode_note = "Offline mode (local model)" if is_offline else "Online voice & workspace ready"
        return ("Listening", f"Microphone is active and ready. {mode_note}.")
    if upper == "THINKING_SPEAKING":
        return (
            "Responding",
            "JARVIS is working on your request. Speak or click Stop to interrupt anytime.",
        )
    if upper == "WARM_STANDBY":
        return (
            "Standby",
            "Paused briefly after silence so you can continue smoothly without reconnecting.",
        )
    if upper == "OFFLINE":
        return (
            "Offline",
            "Running locally via Ollama without cloud voice or external web calls.",
        )
    return (upper.title(), f"Assistant state: {upper}.")


def collect_audio_devices(
    settings: JarvisSettings,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str, str]:
    """Enumerate live PortAudio microphones and speakers with clean selection metadata."""
    try:
        devices = list_audio_devices()
    except Exception:
        return [], [], "Unavailable", "Unavailable"

    sel_in = settings.audio.input_device
    sel_out = settings.audio.output_device
    inputs: list[dict[str, Any]] = []
    outputs: list[dict[str, Any]] = []
    sel_in_label = "System Default Microphone"
    sel_out_label = "System Default Speaker"

    for dev in devices:
        if dev.max_input_channels > 0:
            is_sel = (
                (str(sel_in) == str(dev.index) or sel_in == dev.name)
                if sel_in is not None
                else dev.is_default_input
            )
            if is_sel:
                sel_in_label = dev.name
            inputs.append(
                {
                    "deviceId": dev.index,
                    "name": dev.name,
                    "hostapi": dev.hostapi,
                    "rate": int(dev.default_samplerate),
                    "isDefault": bool(dev.is_default_input),
                    "selected": bool(is_sel),
                }
            )
        if dev.max_output_channels > 0:
            is_sel = (
                (str(sel_out) == str(dev.index) or sel_out == dev.name)
                if sel_out is not None
                else dev.is_default_output
            )
            if is_sel:
                sel_out_label = dev.name
            outputs.append(
                {
                    "deviceId": dev.index,
                    "name": dev.name,
                    "hostapi": dev.hostapi,
                    "rate": int(dev.default_samplerate),
                    "isDefault": bool(dev.is_default_output),
                    "selected": bool(is_sel),
                }
            )
    return inputs, outputs, sel_in_label, sel_out_label


def collect_voices_sync(
    settings: JarvisSettings,
    *,
    query: str = "",
    language_filter: str = "",
) -> list[dict[str, Any]]:
    """Fetch Gemini Live preset voices synchronously for threadpool invocation."""
    voices = list_prebuilt_voices(
        settings,
        language_filter=language_filter.strip() or None,
        query=query.strip() or None,
    )
    current = (settings.brain.voice_name or "").strip()
    return [
        {
            "voiceId": v.voice_id,
            "displayName": v.display_name,
            "languageCode": v.language_code,
            "gender": v.gender,
            "accent": v.accent,
            "persona": v.persona,
            "description": v.description,
            "selected": v.voice_id == current,
        }
        for v in voices[:250]
    ]


def collect_telemetry_sync(settings: JarvisSettings) -> dict[str, Any]:
    """Gather real local CPU, RAM, Battery, Disk, Uptime, Ollama, and Key telemetry."""
    cpu_pct = float(psutil.cpu_percent(interval=None))
    vm = psutil.virtual_memory()
    ram_used_gb = round((vm.total - vm.available) / (1024**3), 2)
    ram_total_gb = round(vm.total / (1024**3), 2)

    battery_pct = -1
    battery_plugged = False
    try:
        batt = psutil.sensors_battery()
        if batt is not None:
            battery_pct = round(batt.percent)
            battery_plugged = bool(batt.power_plugged)
    except Exception as exc:
        logger.debug("battery_telemetry_unavailable", error=repr(exc))

    disks: list[dict[str, Any]] = []
    seen_mounts: set[str] = set()
    for part in psutil.disk_partitions(all=False):
        if not part.mountpoint or part.mountpoint in seen_mounts:
            continue
        if os.name == "nt" and "cdrom" in (part.opts or "").lower():
            continue
        try:
            usage = psutil.disk_usage(part.mountpoint)
            seen_mounts.add(part.mountpoint)
            disks.append(
                {
                    "mount": part.mountpoint,
                    "usedGb": f"{usage.used / (1024**3):.1f}",
                    "totalGb": f"{usage.total / (1024**3):.1f}",
                    "percent": round(usage.percent),
                }
            )
        except Exception as exc:
            logger.debug("disk_usage_probe_skipped", mount=part.mountpoint, error=repr(exc))
            continue

    uptime_sec = max(0.0, time.monotonic() - _PROCESS_START_MONOTONIC)
    mins, secs = divmod(int(uptime_sec), 60)
    hours, mins = divmod(mins, 60)
    uptime_text = f"{hours}h {mins}m {secs}s" if hours else f"{mins}m {secs}s"

    ollama_up = False
    try:
        url = f"{settings.offline.ollama_base_url.rstrip('/')}/api/tags"
        with httpx.Client(timeout=0.8) as client:
            resp = client.get(url)
            ollama_up = resp.status_code < 400
    except Exception:
        ollama_up = False

    key_src, has_conflict = describe_gemini_key_source(
        settings.env_file_path,
        dpapi_path=settings.secrets_dpapi_path,
    )
    if settings.has_gemini_api_key or key_src != "missing":
        key_status = f"Ready ({key_src})" + (" - .env overrides OS env" if has_conflict else "")
    else:
        key_status = "Missing (add GEMINI_API_KEY in Security & Keys)"

    return {
        "cpuPercent": round(cpu_pct, 1),
        "ramPercent": round(float(vm.percent), 1),
        "ramUsedGb": ram_used_gb,
        "ramTotalGb": ram_total_gb,
        "batteryPercent": battery_pct,
        "batteryPlugged": battery_plugged,
        "disks": disks,
        "uptimeText": uptime_text,
        "osSummary": (
            f"{platform.system()} {platform.release()} (Python {platform.python_version()})"
        ),
        "ollamaReachable": ollama_up,
        "ollamaModel": settings.offline.ollama_model,
        "geminiKeyStatus": key_status,
    }


def read_tail_logs_sync(
    settings: JarvisSettings,
    *,
    query: str = "",
    limit: int = 200,
) -> list[dict[str, str]]:
    """Read tail log lines from logs_path and strip any accidental secrets."""
    logs_dir = settings.logs_path
    if not logs_dir.exists():
        return []
    candidates = sorted(
        logs_dir.glob("*.log*"),
        key=lambda p: p.stat().st_mtime if p.exists() else 0.0,
        reverse=True,
    )
    if not candidates:
        return []
    latest = candidates[0]
    try:
        raw_lines = latest.read_text(encoding="utf-8", errors="replace").splitlines()
    except Exception:
        return []

    needle = query.strip().lower()
    tail = raw_lines[-max(20, limit * 2) :]
    filtered = [
        {"line": redact_text(line)}
        for line in tail
        if line.strip() and (not needle or needle in line.lower())
    ]
    return filtered[-limit:]


def collect_running_windows_sync(query: str = "") -> list[dict[str, Any]]:
    """Enumerate live visible desktop windows."""
    backend = WindowsAppLauncherBackend()
    wins = backend.list_running_windows()
    needle = query.strip().lower()
    rows: list[dict[str, Any]] = []
    for w in wins:
        if needle and needle not in w.title.lower() and needle not in w.process_name.lower():
            continue
        rows.append(
            {
                "hwnd": int(w.hwnd),
                "title": w.title,
                "processName": w.process_name,
                "pid": int(w.pid),
            }
        )
    return rows[:100]


def collect_start_menu_apps_sync(query: str = "") -> list[dict[str, str]]:
    """Scan Windows Start Menu shortcuts so users can launch apps cleanly."""
    backend = WindowsAppLauncherBackend()
    scanned = backend._scan_start_menu()
    needle = query.strip().lower()
    rows: list[dict[str, str]] = []
    for name in sorted(scanned):
        if needle and needle not in name.lower():
            continue
        rows.append({"name": name.title(), "queryKey": name, "path": str(scanned[name])})
    return rows[:120]


def list_folder_entries_sync(
    folder: str,
    *,
    filter_text: str = "",
) -> tuple[str, list[dict[str, Any]]]:
    """List files and subfolders in a real directory cleanly without dummy items."""
    target = Path(folder).expanduser() if folder.strip() else Path.home() / "Desktop"
    if not target.exists() or not target.is_dir():
        target = Path.home()
    resolved = target.resolve()
    needle = filter_text.strip().lower()
    dirs: list[dict[str, Any]] = []
    files: list[dict[str, Any]] = []

    try:
        entries = list(resolved.iterdir())
    except OSError:
        return str(resolved), []

    for child in entries:
        if _is_protected_entry(child):
            continue
        name = child.name
        if needle and needle not in name.lower():
            continue
        try:
            st = child.stat()
            mod = datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")
            is_dir = child.is_dir()
            row = {
                "name": name,
                "path": str(child),
                "isDir": is_dir,
                "sizeDisplay": "Folder" if is_dir else format_bytes(st.st_size),
                "modified": mod,
            }
        except OSError:
            continue
        if row["isDir"]:
            dirs.append(row)
        else:
            files.append(row)

    dirs.sort(key=lambda r: r["name"].lower())
    files.sort(key=lambda r: r["name"].lower())
    return str(resolved), (dirs + files)[:250]


def format_email_rows(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Normalize Gmail API / IMAP message headers into QML list rows."""
    rows: list[dict[str, Any]] = []
    for m in messages:
        labels = [str(lb) for lb in (m.get("labels") or [])]
        rows.append(
            {
                "itemId": str(m.get("id", "")),
                "threadId": str(m.get("thread_id", "")),
                "sender": str(m.get("from", "") or "(Unknown sender)"),
                "to": str(m.get("to", "")),
                "cc": str(m.get("cc", "")),
                "subject": str(m.get("subject", "") or "(No subject)"),
                "date": str(m.get("date", "")),
                "snippet": str(m.get("snippet", "")),
                "unread": bool(m.get("unread", False)),
                "starred": bool(m.get("starred", False)),
                "labels": ", ".join(labels),
            }
        )
    return rows


def format_gallery_rows(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Serialize App Gallery presets including exact field schemas for inline key setup."""
    rows: list[dict[str, Any]] = []
    for item in items:
        fields = item.get("fields") or []
        tools = item.get("tools") or []
        missing = item.get("missing_secrets") or []
        rows.append(
            {
                "itemId": str(item.get("id", "")),
                "name": str(item.get("name", "")),
                "category": str(item.get("category", "")),
                "description": str(item.get("description", "")),
                "kind": str(item.get("kind", "")),
                "configured": bool(item.get("configured", False)),
                "isEnabled": bool(item.get("enabled", False)),
                "needsOAuth": bool(item.get("needs_oauth", False)),
                "oauthConnected": bool(item.get("oauth_connected", False)),
                "hasAppPassword": bool(item.get("has_app_password", False)),
                "missingSecrets": ", ".join(str(x) for x in missing),
                "fieldsJson": json.dumps(fields),
                "toolsSummary": ", ".join(str(t) for t in tools[:6]),
            }
        )
    return rows


def _format_tool_name_list(tools: tuple[Any, ...] | list[Any]) -> str:
    return ", ".join(
        str(t.get("name", "") if isinstance(t, dict) else t)
        for t in tools
        if (t.get("name") if isinstance(t, dict) else t)
    )


def format_plugin_rows(records: list[PluginRecord]) -> list[dict[str, Any]]:
    """Normalize PluginRecord entries using verified dataclass attributes."""
    return [
        {
            "itemId": r.plugin_id,
            "name": r.name,
            "version": r.version,
            "description": r.description,
            "author": r.author,
            "isEnabled": bool(r.enabled),
            "status": str(r.status),
            "effectiveTier": str(r.effective_tier),
            "toolsSummary": _format_tool_name_list(r.tools),
            "error": str(r.error or ""),
        }
        for r in records
    ]


def format_mcp_rows(records: list[MCPServerRecord]) -> list[dict[str, Any]]:
    """Normalize MCPServerRecord entries for QML master-detail views."""
    return [
        {
            "itemId": r.server_id,
            "name": r.name,
            "transport": str(r.transport),
            "isEnabled": bool(r.enabled),
            "status": str(r.status),
            "riskTier": str(r.risk_tier),
            "toolPrefix": str(r.tool_prefix),
            "endpointSummary": str(r.endpoint_summary),
            "toolCount": int(r.tool_count),
            "toolsSummary": _format_tool_name_list(r.tools),
            "error": str(r.error or ""),
        }
        for r in records
    ]


def format_rest_rows(records: list[CustomConnectorRecord]) -> list[dict[str, Any]]:
    """Normalize CustomConnectorRecord entries."""
    return [
        {
            "itemId": r.id,
            "name": r.name,
            "description": r.description,
            "baseUrl": r.base_url,
            "isEnabled": bool(r.enabled),
            "allowLocal": bool(r.allow_local),
            "riskTier": str(r.risk_tier),
            "actionsCount": int(r.actions_count),
            "missingSecrets": ", ".join(r.missing_secrets),
            "toolNamesSummary": ", ".join(r.tool_names),
            "error": str(r.error or ""),
        }
        for r in records
    ]


def format_tool_rows(
    tools: list[BaseTool],
    policy_engine: SecurityPolicyEngine,
    *,
    query: str = "",
) -> list[dict[str, Any]]:
    """Normalize registered BaseTool entries and their JSON schemas for JsonSchemaForm."""
    needle = query.strip().lower()
    disabled = policy_engine.disabled_tool_names()
    rows: list[dict[str, Any]] = []
    for t in sorted(tools, key=lambda x: x.name):
        if needle and needle not in t.name.lower() and needle not in t.description.lower():
            continue
        override = policy_engine.get_tool_tier_override(t.name)
        effective = override or t.risk_tier.value
        schema = t.args_schema.model_json_schema()
        props = schema.get("properties") or {}
        rows.append(
            {
                "name": t.name,
                "description": t.description,
                "riskTier": t.risk_tier.value,
                "tierOverride": str(override or ""),
                "effectiveTier": effective,
                "disabled": t.name in disabled or effective == "disabled",
                "argCount": len(props),
                "argsSummary": ", ".join(props.keys()) if props else "No parameters",
                "schemaJson": json.dumps(schema),
            }
        )
    return rows


def format_workflow_rows(items: list[WorkflowStatusSnapshot]) -> list[dict[str, Any]]:
    return [
        {
            "itemId": w.id,
            "name": w.name,
            "description": w.description,
            "isEnabled": bool(w.enabled),
            "allowUnattendedTier2": bool(w.allow_unattended_tier2),
            "triggerType": w.trigger_type,
            "triggerSummary": w.trigger_summary,
            "stepsCount": int(w.steps_count),
            "nextRunLocal": w.next_run_local or "—",
            "lastRunUtc": w.last_run_utc or "Never run yet",
            "lastStatus": w.last_status or "idle",
        }
        for w in items
    ]


def format_workflow_template_rows(items: list[WorkflowTemplateSpec]) -> list[dict[str, Any]]:
    return [
        {
            "itemId": t.id,
            "name": t.name,
            "category": t.category,
            "description": t.description,
        }
        for t in items
    ]


def format_workflow_run_rows(items: list[WorkflowRunRecord]) -> list[dict[str, Any]]:
    return [
        {
            "itemId": int(r.id),
            "workflowId": r.workflow_id,
            "workflowName": r.workflow_name,
            "triggerSource": r.trigger_source,
            "startedAt": r.started_at_utc,
            "finishedAt": r.finished_at_utc,
            "status": r.status,
            "summary": r.summary,
            "error": r.error,
        }
        for r in items
    ]


def format_memory_fact_rows(items: list[ProfileFact]) -> list[dict[str, Any]]:
    return [
        {
            "itemId": int(f.id),
            "category": f.category,
            "key": f.key,
            "value": f.value,
            "confidence": f"{round(f.confidence * 100)}%",
            "source": f.source,
            "updated": f.updated_at_utc[:19].replace("T", " "),
        }
        for f in items
    ]


def format_memory_history_rows(items: list[ProfileHistoryEntry]) -> list[dict[str, Any]]:
    return [
        {
            "itemId": int(h.id),
            "factId": int(h.fact_id),
            "category": h.category,
            "key": h.key,
            "oldValue": h.old_value,
            "newValue": h.new_value,
            "changedAt": h.changed_at_utc[:19].replace("T", " "),
        }
        for h in items
    ]


def format_audit_rows(items: list[AuditEntry]) -> list[dict[str, Any]]:
    return [
        {
            "itemId": int(a.id),
            "timestamp": a.timestamp[:19].replace("T", " "),
            "toolName": a.tool_name,
            "riskTier": a.risk_tier,
            "decision": a.decision,
            "channel": a.channel,
            "outcome": a.outcome,
            "argsPreview": a.args_json,
            "durationMs": f"{a.duration_ms:.0f} ms",
        }
        for a in items
    ]


def format_rag_doc_rows(items: list[RagDocumentRecord]) -> list[dict[str, Any]]:
    return [
        {
            "itemId": int(d.id),
            "path": d.path,
            "filename": d.filename,
            "ext": d.ext,
            "sizeDisplay": format_bytes(d.size_bytes),
            "chunkCount": int(d.chunk_count),
            "status": d.status,
            "errorMessage": d.error_message,
            "indexedAt": d.indexed_at_utc[:19].replace("T", " "),
        }
        for d in items
    ]


def format_rag_match_rows(items: list[RagChunkMatch]) -> list[dict[str, Any]]:
    return [
        {
            "chunkId": int(m.chunk_id),
            "docId": int(m.doc_id),
            "filename": m.filename,
            "path": m.path,
            "sectionLabel": m.section_label,
            "pageLabel": f"Page {m.page_number}" if m.page_number is not None else m.section_label,
            "text": m.text,
            "score": f"{m.score:.3f}",
            "citation": m.citation,
        }
        for m in items
    ]


def format_onboarding_rows(items: list[OnboardingCheckItem]) -> list[dict[str, str]]:
    return [
        {
            "itemId": item.id,
            "title": item.title,
            "status": item.status,
            "detail": item.detail,
            "actionHint": item.action_hint,
        }
        for item in items
    ]

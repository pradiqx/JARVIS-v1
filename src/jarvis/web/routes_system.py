"""System telemetry, diagnostics, logs, productivity, memory/RAG, vision, tools, & security API."""

from __future__ import annotations

import asyncio
import contextlib
import csv
import io
import json
import time
from collections import deque
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import psutil
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from jarvis.config import redact_text, save_user_settings
from jarvis.tools.base import ToolCallPayload
from jarvis.tools.builtin.productivity import parse_alarm_time
from jarvis.tools.builtin.screen_vision import parse_vision_target

# Prime psutil's non-blocking CPU delta baseline once at import
psutil.cpu_percent(interval=None)

if TYPE_CHECKING:
    from jarvis.brain.session_manager import SessionManager
    from jarvis.web.server import WebControlServer


async def _json_body(request: Request) -> dict[str, Any]:
    try:
        data = await request.json()
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def collect_telemetry_sync(mgr: SessionManager) -> dict[str, Any]:
    """Collect non-blocking host telemetry, pending timers, and session vitals."""
    settings = mgr.settings
    cpu = round(float(psutil.cpu_percent(interval=None)), 1)
    vm = psutil.virtual_memory()
    disks: dict[str, dict[str, float]] = {}
    seen: set[str] = set()
    for candidate in (settings.jarvis_home, Path("C:/")):
        anchor = candidate.anchor or str(candidate)
        key = anchor.upper()
        if key in seen:
            continue
        seen.add(key)
        with contextlib.suppress(OSError):
            usage = psutil.disk_usage(anchor)
            disks[anchor] = {
                "free_gb": round(usage.free / (1024**3), 1),
                "total_gb": round(usage.total / (1024**3), 1),
                "percent_used": round(float(usage.percent), 1),
            }

    batt = psutil.sensors_battery()
    if batt is None:
        battery = {"has_battery": False, "power_source": "AC"}
    else:
        secs = getattr(batt, "secsleft", None)
        mins = round(secs / 60.0) if isinstance(secs, (int, float)) and secs > 0 else None
        battery = {
            "has_battery": True,
            "percent": round(float(batt.percent)),
            "plugged_in": bool(batt.power_plugged),
            "minutes_left": mins,
        }

    alerts = [
        a.to_dict() for a in mgr.productivity_store.list_alerts(statuses=("pending", "fired"))
    ]
    uptime_s = max(0, int(time.time() - float(psutil.boot_time())))
    days, rem = divmod(uptime_s, 86400)
    hours, rem = divmod(rem, 3600)
    mins_u, _ = divmod(rem, 60)
    uptime_str = " ".join(
        ([f"{days}d"] if days else []) + ([f"{hours}h"] if (hours or days) else []) + [f"{mins_u}m"]
    )
    return {
        "cpu_percent": cpu,
        "cpu_cores": psutil.cpu_count(logical=True) or 1,
        "ram_used_gb": round(vm.used / (1024**3), 2),
        "ram_total_gb": round(vm.total / (1024**3), 2),
        "ram_percent": round(float(vm.percent), 1),
        "disks": disks,
        "battery": battery,
        "uptime": uptime_str,
        "alerts_active_count": len(alerts),
        "pending_alerts": alerts[:25],
    }


def _read_tail_logs_sync(logs_dir: Path, *, limit: int, level: str, query: str) -> dict[str, Any]:
    log_file = logs_dir / "jarvis.log"
    if not log_file.exists():
        return {"log_file": str(log_file), "lines": [], "total_available": 0}
    buf: deque[str] = deque(maxlen=max(50, limit * 4))
    with log_file.open("r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            buf.append(line.rstrip("\r\n"))

    lvl_needle = level.strip().lower()
    txt_needle = query.strip().lower()
    filtered: list[str] = []
    for raw in buf:
        safe = redact_text(raw)
        low = safe.lower()
        if lvl_needle and lvl_needle != "all" and f"[{lvl_needle}" not in low:
            continue
        if txt_needle and txt_needle not in low:
            continue
        filtered.append(safe)
    lines = filtered[-limit:]
    return {"log_file": str(log_file), "lines": lines, "total_available": len(filtered)}


def build_system_routes(panel: WebControlServer) -> list[Route]:
    """Build Telemetry, Productivity, Memory/RAG, Vision/Tools, Security & Logs routes."""
    mgr = panel.session_manager

    # ---- Telemetry & Diagnostics ----
    async def get_telemetry(_request: Request) -> Response:
        data = await asyncio.to_thread(collect_telemetry_sync, mgr)
        return JSONResponse(data)

    async def get_env_diagnostics(_request: Request) -> Response:
        from jarvis.main import run_env_check

        rep = await asyncio.to_thread(run_env_check)
        return JSONResponse(
            {
                "python_version": rep.python_version,
                "python_ok": rep.python_ok,
                "jarvis_home": str(rep.jarvis_home),
                "free_disk_gb": rep.free_disk_gb,
                "gemini_key_set": rep.gemini_key_set,
                "gemini_key_source": rep.gemini_key_source,
                "gemini_key_conflict": rep.gemini_key_conflict,
                "ffmpeg_found": rep.ffmpeg_found,
                "ollama_found": rep.ollama_found,
                "ollama_daemon_ok": rep.ollama_reachable,
                "ollama_model": rep.ollama_model,
                "ollama_model_ready": rep.ollama_model_ready,
                "event_bus_ok": rep.event_bus_ok,
                "log_file": str(rep.log_file),
                "cache_vars": dict(rep.cache_vars),
            }
        )

    async def get_logs(request: Request) -> Response:
        limit = min(1000, max(20, int(request.query_params.get("limit", "150"))))
        level = request.query_params.get("level", "all")
        query = request.query_params.get("q", "")
        data = await asyncio.to_thread(
            _read_tail_logs_sync, mgr.settings.logs_path, limit=limit, level=level, query=query
        )
        return JSONResponse(data)

    # ---- Productivity (Timers, Alarms, Reminders, Notes/Tasks) ----
    async def list_productivity(_request: Request) -> Response:
        alerts = await asyncio.to_thread(
            lambda: [
                a.to_dict()
                for a in mgr.productivity_store.list_alerts(statuses=("pending", "fired"))
            ]
        )
        notes = await asyncio.to_thread(
            lambda: [
                n.to_dict() for n in mgr.productivity_store.list_notes_tasks(include_completed=True)
            ]
        )
        return JSONResponse({"alerts": alerts, "notes_tasks": notes})

    async def create_alert(request: Request) -> Response:
        body = await _json_body(request)
        kind = str(body.get("kind") or "timer").strip().lower()
        title = str(body.get("title") or "").strip()
        if kind == "timer":
            try:
                secs = max(1, min(86400, int(body.get("seconds") or 60)))
            except (TypeError, ValueError):
                return JSONResponse({"error": "Invalid timer seconds."}, status_code=400)
            now = datetime.now(UTC)
            rec = await asyncio.to_thread(
                mgr.productivity_store.create_alert,
                kind="timer",
                title=title or "Timer",
                trigger_at=now + timedelta(seconds=secs),
                duration_seconds=secs,
                now=now,
            )
            return JSONResponse({"alert": rec.to_dict()})

        if kind in {"alarm", "reminder"}:
            time_str = str(body.get("time_str") or "").strip()
            try:
                trig = parse_alarm_time(time_str)
            except ValueError as exc:
                return JSONResponse({"error": str(exc)}, status_code=400)
            rec = await asyncio.to_thread(
                mgr.productivity_store.create_alert,
                kind=kind,  # type: ignore[arg-type]
                title=title or kind.capitalize(),
                trigger_at=trig,
            )
            return JSONResponse({"alert": rec.to_dict()})

        return JSONResponse({"error": f"Unsupported alert kind '{kind}'."}, status_code=400)

    async def update_or_delete_alert(request: Request) -> Response:
        try:
            alert_id = int(request.path_params["alert_id"])
        except ValueError:
            return JSONResponse({"error": "Invalid alert_id."}, status_code=400)
        body = await _json_body(request)
        action = str(body.get("action") or "cancel").lower()
        status_target = "dismissed" if action == "dismiss" else "cancelled"
        count = await asyncio.to_thread(
            mgr.productivity_store.update_alert_status,
            new_status=status_target,  # type: ignore[arg-type]
            alert_id=alert_id,
        )
        return JSONResponse({"updated": count, "alert_id": alert_id, "status": status_target})

    async def create_note_task(request: Request) -> Response:
        body = await _json_body(request)
        kind = str(body.get("kind") or "task").strip().lower()
        content = str(body.get("content") or "").strip()
        if kind not in {"note", "task"} or not content:
            return JSONResponse(
                {"error": "Provide kind ('note'|'task') and content."}, status_code=400
            )
        rec = await asyncio.to_thread(
            mgr.productivity_store.add_note_task,
            kind=kind,  # type: ignore[arg-type]
            content=content,
        )
        return JSONResponse({"item": rec.to_dict()})

    async def modify_note_task(request: Request) -> Response:
        try:
            item_id = int(request.path_params["item_id"])
        except ValueError:
            return JSONResponse({"error": "Invalid item_id."}, status_code=400)
        if request.method == "DELETE":
            ok = await asyncio.to_thread(mgr.productivity_store.delete_note_task, item_id)
            return JSONResponse({"deleted": ok, "id": item_id})
        ok = await asyncio.to_thread(mgr.productivity_store.complete_task, item_id)
        return JSONResponse({"completed": ok, "id": item_id})

    # ---- Memory & Local Docs RAG ----
    async def list_or_search_memory(request: Request) -> Response:
        q = request.query_params.get("q", "").strip()
        if q:
            matches = await mgr.memory_manager.recall(q, limit=25, include_turns=True)
            rows = [
                {
                    "id": m.record_id,
                    "kind": m.source_type,
                    "category": str(m.metadata.get("category") or m.source_type),
                    "title": str(m.metadata.get("key") or m.source_type.title()),
                    "content": m.text,
                    "score": m.score,
                    "source": "recall",
                    "timestamp": m.timestamp_utc,
                }
                for m in matches
            ]
        else:
            facts, episodes = mgr.memory_manager.list_overview(max_facts=60, max_episodes=20)
            rows = [
                {
                    "id": f.id,
                    "kind": "profile",
                    "category": f.category,
                    "title": f.key,
                    "content": f.value,
                    "score": 1.0,
                    "source": f.source,
                    "timestamp": f.updated_at_utc,
                }
                for f in facts
            ] + [
                {
                    "id": ep.id,
                    "kind": "episode",
                    "category": ", ".join(ep.topics[:3]) or "session",
                    "title": f"Session {ep.session_id[:8]} ({ep.turn_count} turns)",
                    "content": ep.summary,
                    "score": 1.0,
                    "source": "consolidator",
                    "timestamp": ep.ended_at_utc,
                }
                for ep in episodes
            ]
        history = [h.to_dict() for h in mgr.memory_manager.list_fact_history(limit=40)]
        return JSONResponse(
            {
                "incognito": mgr.memory_manager.incognito,
                "items": rows,
                "history": history,
            }
        )

    async def upsert_memory_fact(request: Request) -> Response:
        body = await _json_body(request)
        key = str(body.get("key") or "").strip()
        value = str(body.get("value") or "").strip()
        category = str(body.get("category") or "general").strip() or "general"
        if not key or not value:
            return JSONResponse({"error": "Key and value are required."}, status_code=400)
        fact = await mgr.memory_manager.remember_fact(
            key=key, value=value, category=category, confidence=1.0, source="web_panel"
        )
        if fact is None:
            return JSONResponse({"error": "Incognito mode is ON (read-only)."}, status_code=409)
        return JSONResponse({"fact": fact.to_dict()})

    async def delete_memory_item(request: Request) -> Response:
        kind = str(request.query_params.get("kind") or "profile")
        try:
            mem_id = int(request.path_params["memory_id"])
        except ValueError:
            return JSONResponse({"error": "Invalid memory_id."}, status_code=400)
        res = await mgr.memory_manager.forget(
            memory_id=mem_id,
            kind=kind if kind in {"profile", "episode", "turn"} else "profile",  # type: ignore[arg-type]
        )
        return JSONResponse(res)

    async def memory_action(request: Request) -> Response:
        action = request.path_params["action"]
        body = await _json_body(request)
        if action == "consolidate":
            ep = await mgr.memory_manager.consolidate_session()
            return JSONResponse(
                {"consolidated": ep is not None, "episode_id": ep.id if ep else None}
            )
        if action == "revert":
            hid = int(body.get("history_id") or 0)
            restored = await mgr.memory_manager.revert_fact_history(hid)
            if restored is None:
                return JSONResponse(
                    {"error": "Could not revert fact history entry."}, status_code=400
                )
            return JSONResponse({"restored": restored.to_dict()})
        if action == "export":
            target = Path(str(body.get("path") or (mgr.settings.data_path / "memory_backup.json")))
            check = mgr.policy_engine.path_guard.check_path(target)
            if not check.allowed or check.resolved is None:
                return JSONResponse({"error": check.reason}, status_code=403)
            out = await mgr.memory_manager.export_backup(check.resolved)
            return JSONResponse(out)
        if action == "import":
            target = Path(str(body.get("path") or (mgr.settings.data_path / "memory_backup.json")))
            check = mgr.policy_engine.path_guard.check_path(target)
            if not check.allowed or check.resolved is None:
                return JSONResponse({"error": check.reason}, status_code=403)
            counts = await mgr.memory_manager.import_backup(check.resolved)
            return JSONResponse({"imported": counts})
        return JSONResponse({"error": f"Unknown memory action '{action}'."}, status_code=404)

    async def list_rag_workspace(_request: Request) -> Response:
        docs = [
            {
                "id": d.id,
                "filename": d.filename,
                "path": d.path,
                "ext": d.ext,
                "chunk_count": d.chunk_count,
                "status": d.status,
                "error_message": d.error_message,
                "indexed_at_utc": d.indexed_at_utc,
            }
            for d in mgr.rag_manager.list_documents(limit=500)
        ]
        return JSONResponse(
            {
                "stats": mgr.rag_manager.stats(),
                "auto_inject": mgr.settings.rag.auto_inject_context,
                "documents": docs,
            }
        )

    async def rag_action(request: Request) -> Response:
        action = request.path_params["action"]
        body = await _json_body(request)
        if action == "index":
            raw_path = str(body.get("path") or "").strip()
            if not raw_path:
                return JSONResponse({"error": "Provide a file or folder path."}, status_code=400)
            try:
                summary = await mgr.rag_manager.index_path(
                    raw_path, recursive=bool(body.get("recursive", True))
                )
            except PermissionError as exc:
                return JSONResponse({"error": str(exc)}, status_code=403)
            except FileNotFoundError as exc:
                return JSONResponse({"error": str(exc)}, status_code=404)
            return JSONResponse(
                {
                    "indexed_count": summary.indexed_count,
                    "unchanged_count": summary.unchanged_count,
                    "failed_count": summary.failed_count,
                    "total_chunks": summary.total_chunks,
                    "errors": list(summary.errors),
                }
            )
        if action == "reindex":
            summary = await mgr.rag_manager.reindex_all()
            return JSONResponse(
                {
                    "indexed_count": summary.indexed_count,
                    "unchanged_count": summary.unchanged_count,
                    "total_chunks": summary.total_chunks,
                }
            )
        if action == "search":
            q = str(body.get("query") or "").strip()
            matches = await mgr.rag_manager.search(q, limit=10)
            return JSONResponse(
                {
                    "matches": [
                        {
                            "chunk_id": m.chunk_id,
                            "doc_id": m.doc_id,
                            "filename": m.filename,
                            "section": m.section_label,
                            "page": m.page_number,
                            "citation": m.citation,
                            "score": m.score,
                            "text": m.text,
                        }
                        for m in matches
                    ]
                }
            )
        if action == "auto_inject":
            mgr.settings.rag.auto_inject_context = bool(body.get("enabled", False))
            return JSONResponse({"auto_inject": mgr.settings.rag.auto_inject_context})
        return JSONResponse({"error": f"Unknown rag action '{action}'."}, status_code=404)

    async def delete_rag_doc(request: Request) -> Response:
        target = request.path_params["doc_id"]
        res = await mgr.rag_manager.remove_document(int(target) if target.isdigit() else target)
        return JSONResponse(res)

    # ---- Vision & Interactive Tool Playground ----
    async def get_vision_status(_request: Request) -> Response:
        _jpeg, meta = mgr.vision_controller.last_preview
        return JSONResponse(
            {
                **mgr.vision_controller.stats,
                "config": mgr.settings.vision.model_dump(mode="json"),
                "preview_meta": meta,
                "has_preview": _jpeg is not None,
            }
        )

    async def vision_action(request: Request) -> Response:
        action = request.path_params["action"]
        body = await _json_body(request)
        if action == "toggle":
            want = bool(body.get("enabled", not mgr.vision_controller.enabled))
            target = body.get("target")
            if want:
                stats = await mgr.vision_controller.enable(
                    target=str(target) if target else None,
                    streaming=bool(body.get("streaming", True)),
                    reason="web_panel",
                )
            else:
                stats = await mgr.vision_controller.disable(reason="web_panel")
            return JSONResponse(stats)
        if action == "snap":
            if not mgr.vision_controller.enabled:
                return JSONResponse(
                    {"error": "Enable Screen Vision opt-in first before snapping."}, status_code=409
                )
            target = str(body.get("target") or "").strip() or None
            outcome = await mgr.vision_controller.capture_preview_now(target_override=target)
            if outcome.status == "captured" and mgr.engine_connected:
                with contextlib.suppress(Exception):
                    await mgr.vision_controller.capture_and_send(target_override=target, force=True)
            return JSONResponse(
                {
                    "status": outcome.status,
                    "target": outcome.target,
                    "width": outcome.width,
                    "height": outcome.height,
                    "reason": outcome.reason,
                }
            )
        if action == "config":
            if "default_target" in body and body["default_target"] in {"primary", "active_window"}:
                mgr.settings.vision.default_target = body["default_target"]
            if "media_resolution" in body and body["media_resolution"] in {"low", "medium", "high"}:
                mgr.settings.vision.media_resolution = body["media_resolution"]
            if "max_fps" in body:
                mgr.settings.vision.max_fps = max(0.2, min(2.0, float(body["max_fps"])))
            if isinstance(body.get("blocked_window_patterns"), list):
                mgr.settings.vision.blocked_window_patterns = [
                    str(p).strip() for p in body["blocked_window_patterns"] if str(p).strip()
                ]
            if body.get("target"):
                with contextlib.suppress(ValueError):
                    parse_vision_target(str(body["target"]))
                    await mgr.vision_controller.set_target(str(body["target"]))
            return JSONResponse({"config": mgr.settings.vision.model_dump(mode="json")})
        return JSONResponse({"error": f"Unknown vision action '{action}'."}, status_code=404)

    async def get_vision_preview(_request: Request) -> Response:
        jpeg, _meta = mgr.vision_controller.last_preview
        if jpeg is None:
            return Response(status_code=404, content=b"No preview captured")
        return Response(content=jpeg, media_type="image/jpeg")

    async def list_tools(request: Request) -> Response:
        q = request.query_params.get("q", "").strip().lower()
        overrides = mgr.policy_engine.get_tool_tier_overrides()
        rows: list[dict[str, Any]] = []
        for tool in mgr.tool_registry.list_tools():
            category = type(tool).__module__.rsplit(".", 1)[-1].replace("_", " ")
            ov = overrides.get(tool.name, "default")
            eff = mgr.policy_engine.get_effective_tier(tool.name, tool.risk_tier)
            if (
                q
                and q not in tool.name.lower()
                and q not in tool.description.lower()
                and q not in category.lower()
            ):
                continue
            rows.append(
                {
                    "name": tool.name,
                    "category": category,
                    "description": tool.description,
                    "default_tier": tool.risk_tier.value,
                    "override_tier": ov,
                    "effective_tier": eff,
                    "untrusted_output": bool(tool.untrusted_external_output),
                    "schema": tool.args_schema.model_json_schema(),
                }
            )
        return JSONResponse({"count": len(rows), "tools": rows})

    async def execute_tool_playground(request: Request) -> Response:
        """Execute a tool strictly through ToolExecutor -> SecurityPolicy -> Confirmation."""
        body = await _json_body(request)
        tool_name = str(body.get("tool_name") or "").strip()
        args = body.get("args")
        if not tool_name:
            return JSONResponse({"error": "Specify tool_name."}, status_code=400)
        if args is None:
            args = {}
        if not isinstance(args, dict):
            return JSONResponse({"error": "Tool args must be a JSON object."}, status_code=400)

        call = ToolCallPayload(call_id=f"web-{uuid4().hex[:10]}", name=tool_name, args=args)
        results = await mgr.tool_executor.execute_batch([call])
        payload = results[0].response if results else {"error": "No result returned."}
        return JSONResponse({"tool_name": tool_name, "response": payload})

    # ---- Security Guardrails & Audit Viewer ----
    async def security_guardrails(request: Request) -> Response:
        if request.method == "GET":
            return JSONResponse(
                {
                    **mgr.policy_engine.get_guardrails(),
                    "tool_tier_overrides": mgr.policy_engine.get_tool_tier_overrides(),
                    "offline_allowlist": list(mgr.settings.offline.local_tool_allowlist),
                }
            )
        body = await _json_body(request)
        updated = mgr.update_security_guardrails(
            allowed_roots=body.get("allowed_roots"),
            blocked_paths=body.get("blocked_paths"),
            blocked_shell_patterns=body.get("blocked_shell_patterns"),
        )
        if body.get("persist", True):
            await asyncio.to_thread(save_user_settings, mgr.settings)
        return JSONResponse({**updated, "saved": bool(body.get("persist", True))})

    async def set_tool_tier(request: Request) -> Response:
        body = await _json_body(request)
        if body.get("reset_all"):
            await mgr.reset_tool_risk_tiers()
            return JSONResponse({"reset": True, "overrides": {}})
        name = str(body.get("tool_name") or "").strip()
        tier = str(body.get("tier") or "default").strip().lower()
        try:
            applied = await mgr.set_tool_risk_tier(name, tier)
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        return JSONResponse(
            {
                "tool_name": name,
                "applied": applied,
                "overrides": mgr.policy_engine.get_tool_tier_overrides(),
            }
        )

    async def query_audit(request: Request) -> Response:
        q = request.query_params.get("q", "").strip()
        tier = request.query_params.get("tier", "")
        decision = request.query_params.get("decision", "")
        limit = min(500, max(10, int(request.query_params.get("limit", "150"))))
        entries = await asyncio.to_thread(
            mgr.audit_logger.search,
            query=q,
            risk_tier="" if tier in {"", "all"} else tier,
            decision="" if decision in {"", "all"} else decision,
            limit=limit,
        )
        counts = await asyncio.to_thread(mgr.audit_logger.summary_counts)
        rows = [
            {
                "id": e.id,
                "timestamp": e.timestamp,
                "session_id": e.session_id,
                "tool_name": e.tool_name,
                "args_json": e.args_json,
                "risk_tier": e.risk_tier,
                "decision": e.decision,
                "channel": e.channel,
                "outcome": e.outcome,
                "duration_ms": round(float(e.duration_ms), 2),
            }
            for e in entries
        ]
        return JSONResponse({"counts": counts, "entries": rows})

    async def query_audit_stats(_request: Request) -> Response:
        counts, series = await asyncio.to_thread(
            lambda: (
                mgr.audit_logger.summary_counts(),
                mgr.audit_logger.telemetry_series(days=14),
            )
        )
        return JSONResponse({"counts": counts, **series})

    async def export_audit(request: Request) -> Response:
        fmt = request.query_params.get("format", "json").lower()
        entries = await asyncio.to_thread(mgr.audit_logger.search, limit=1000)
        if fmt == "csv":
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerow(
                [
                    "id",
                    "timestamp",
                    "session_id",
                    "tool_name",
                    "risk_tier",
                    "decision",
                    "channel",
                    "outcome",
                    "duration_ms",
                ]
            )
            for e in entries:
                writer.writerow(
                    [
                        e.id,
                        e.timestamp,
                        e.session_id,
                        e.tool_name,
                        e.risk_tier,
                        e.decision,
                        e.channel,
                        e.outcome,
                        round(float(e.duration_ms), 2),
                    ]
                )
            return Response(
                content=buf.getvalue(),
                media_type="text/csv",
                headers={"Content-Disposition": 'attachment; filename="jarvis_audit.csv"'},
            )
        payload = [
            {
                "id": e.id,
                "timestamp": e.timestamp,
                "session_id": e.session_id,
                "tool_name": e.tool_name,
                "args_json": e.args_json,
                "risk_tier": e.risk_tier,
                "decision": e.decision,
                "channel": e.channel,
                "outcome": e.outcome,
                "duration_ms": round(float(e.duration_ms), 2),
            }
            for e in entries
        ]
        return Response(
            content=json.dumps(payload, indent=2, ensure_ascii=False),
            media_type="application/json",
            headers={"Content-Disposition": 'attachment; filename="jarvis_audit.json"'},
        )

    return [
        Route("/api/telemetry", get_telemetry, methods=["GET"]),
        Route("/api/diagnostics/env", get_env_diagnostics, methods=["GET"]),
        Route("/api/logs", get_logs, methods=["GET"]),
        Route("/api/productivity", list_productivity, methods=["GET"]),
        Route("/api/productivity/alerts", create_alert, methods=["POST"]),
        Route(
            "/api/productivity/alerts/{alert_id}",
            update_or_delete_alert,
            methods=["POST", "DELETE"],
        ),
        Route("/api/productivity/notes", create_note_task, methods=["POST"]),
        Route(
            "/api/productivity/notes/{item_id}",
            modify_note_task,
            methods=["PATCH", "POST", "DELETE"],
        ),
        Route("/api/memory", list_or_search_memory, methods=["GET"]),
        Route("/api/memory/fact", upsert_memory_fact, methods=["POST"]),
        Route("/api/memory/{memory_id}", delete_memory_item, methods=["DELETE"]),
        Route("/api/memory/action/{action}", memory_action, methods=["POST"]),
        Route("/api/rag", list_rag_workspace, methods=["GET"]),
        Route("/api/rag/{action}", rag_action, methods=["POST"]),
        Route("/api/rag/{doc_id}", delete_rag_doc, methods=["DELETE"]),
        Route("/api/vision/status", get_vision_status, methods=["GET"]),
        Route("/api/vision/{action}", vision_action, methods=["POST"]),
        Route("/api/vision/preview.jpg", get_vision_preview, methods=["GET"]),
        Route("/api/tools", list_tools, methods=["GET"]),
        Route("/api/tools/execute", execute_tool_playground, methods=["POST"]),
        Route("/api/security/guardrails", security_guardrails, methods=["GET", "PUT", "POST"]),
        Route("/api/security/tool-tier", set_tool_tier, methods=["POST"]),
        Route("/api/audit", query_audit, methods=["GET"]),
        Route("/api/audit/stats", query_audit_stats, methods=["GET"]),
        Route("/api/audit/export", export_audit, methods=["GET"]),
    ]


__all__ = ["build_system_routes", "collect_telemetry_sync"]

"""Workflows, Plugins, MCP, Gallery, REST Connectors, Browser CDP, Settings & Onboarding routes."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

from pydantic import SecretStr
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from jarvis.audio import list_audio_devices
from jarvis.brain.voices import list_prebuilt_voices
from jarvis.config import describe_gemini_key_source, save_user_settings
from jarvis.connectors import CustomConnectorConfig
from jarvis.mcp_client import MCPServerConfig
from jarvis.onboarding import DesktopOnboardingService
from jarvis.security.dpapi_secrets import DPAPISecretStore
from jarvis.security.presets import apply_safety_preset_for_manager
from jarvis.workflows import WorkflowDefinition, list_workflow_templates

if TYPE_CHECKING:
    from jarvis.web.server import WebControlServer


async def _apply_safety_preset(mgr: Any, preset: str) -> None:
    """Apply Strict / Balanced / Autonomous safety presets without relaxing hard rails."""
    await apply_safety_preset_for_manager(mgr, preset)


async def _json_body(request: Request) -> dict[str, Any]:
    try:
        data = await request.json()
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def build_extension_routes(panel: WebControlServer) -> list[Route]:
    """Build REST routes for Workflows, Extensions, Browser, Settings & Onboarding."""
    mgr = panel.session_manager

    # ---- Workflows & Run History ----
    async def list_workflows(_request: Request) -> Response:
        snaps = mgr.workflow_engine.list_workflows()
        runs = mgr.workflow_engine.recent_runs(limit=60)
        templates = [
            {"id": t.id, "name": t.name, "category": t.category, "description": t.description}
            for t in list_workflow_templates()
        ]
        return JSONResponse(
            {
                "templates": templates,
                "workflows": [
                    {
                        "id": s.id,
                        "name": s.name,
                        "description": s.description,
                        "enabled": s.enabled,
                        "allow_unattended_tier2": s.allow_unattended_tier2,
                        "cooldown_seconds": s.cooldown_seconds,
                        "quiet_hours_bypass": s.quiet_hours_bypass,
                        "trigger_type": s.trigger_type,
                        "trigger_summary": s.trigger_summary,
                        "steps_count": s.steps_count,
                        "next_run_local": s.next_run_local,
                        "last_run_utc": s.last_run_utc,
                        "last_status": s.last_status,
                        "config": s.config.model_dump(mode="json"),
                    }
                    for s in snaps
                ],
                "runs": [
                    {
                        "run_id": r.id,
                        "workflow_id": r.workflow_id,
                        "workflow_name": r.workflow_name,
                        "trigger_source": r.trigger_source,
                        "started_at_utc": r.started_at_utc,
                        "finished_at_utc": r.finished_at_utc,
                        "status": r.status,
                        "summary": r.summary,
                        "error_message": r.error or "",
                    }
                    for r in runs
                ],
            }
        )

    async def save_or_install_workflow(request: Request) -> Response:
        body = await _json_body(request)
        if body.get("template_id"):
            tpl_id = str(body["template_id"]).strip()
            try:
                snap = await mgr.workflow_engine.install_template(
                    tpl_id, enabled=bool(body.get("enabled", True))
                )
            except KeyError as exc:
                return JSONResponse({"error": str(exc)}, status_code=404)
            return JSONResponse({"workflow_id": snap.id, "enabled": snap.enabled})
        try:
            wf = WorkflowDefinition.model_validate(body.get("config") or body)
            snap = await mgr.workflow_engine.add_or_update_workflow(wf)
            return JSONResponse({"workflow_id": snap.id, "enabled": snap.enabled})
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    async def workflow_item_action(request: Request) -> Response:
        wid = request.path_params["workflow_id"]
        if request.method == "DELETE":
            removed = await mgr.workflow_engine.remove_workflow(wid)
            return JSONResponse({"removed": removed, "workflow_id": wid})
        body = await _json_body(request)
        action = str(body.get("action") or "").lower()
        try:
            if action == "toggle":
                snap = await mgr.workflow_engine.toggle_workflow(
                    wid, bool(body.get("enabled", True))
                )
                return JSONResponse({"workflow_id": snap.id, "enabled": snap.enabled})
            if action == "unattended":
                snap = await mgr.workflow_engine.set_unattended_tier2(
                    wid, bool(body.get("allow_unattended", False))
                )
                return JSONResponse(
                    {"workflow_id": snap.id, "allow_unattended_tier2": snap.allow_unattended_tier2}
                )
            if action == "run":
                rec = await mgr.workflow_engine.run_now(wid)
                return JSONResponse(
                    {"run_id": rec.id, "status": rec.status, "summary": rec.summary}
                )
        except KeyError as exc:
            return JSONResponse({"error": str(exc)}, status_code=404)
        return JSONResponse({"error": f"Unknown workflow action '{action}'."}, status_code=400)

    # ---- Plugins ----
    async def list_plugins(_request: Request) -> Response:
        recs = mgr.plugin_manager.list_plugins()
        return JSONResponse(
            {
                "plugins": [
                    {
                        "id": r.plugin_id,
                        "plugin_id": r.plugin_id,
                        "name": r.name,
                        "version": r.version,
                        "description": r.description,
                        "author": r.author,
                        "enabled": r.enabled,
                        "status": r.status,
                        "risk_tier": (
                            r.effective_tier.value
                            if hasattr(r.effective_tier, "value")
                            else str(r.effective_tier)
                        ),
                        "requested_tier": (
                            r.requested_tier.value
                            if hasattr(r.requested_tier, "value")
                            else str(r.requested_tier)
                        ),
                        "tier_override": r.tier_override,
                        "effective_tier": (
                            r.effective_tier.value
                            if hasattr(r.effective_tier, "value")
                            else str(r.effective_tier)
                        ),
                        "tools": list(r.tools),
                        "error": r.error or "",
                    }
                    for r in recs
                ]
            }
        )

    async def plugin_action(request: Request) -> Response:
        body = await _json_body(request)
        action = str(body.get("action") or "reload").lower()
        pid = str(body.get("plugin_id") or "").strip()
        try:
            if action == "enable":
                rec = await mgr.plugin_manager.enable_plugin(pid)
                return JSONResponse({"id": rec.plugin_id, "status": rec.status})
            if action == "disable":
                rec = await mgr.plugin_manager.disable_plugin(pid)
                return JSONResponse({"id": rec.plugin_id, "status": rec.status})
            if action == "tier":
                rec = await mgr.plugin_manager.set_tier_override(
                    pid, str(body.get("tier") or "confirm")
                )
                eff = rec.effective_tier
                tier_str = eff.value if hasattr(eff, "value") else str(eff)
                return JSONResponse({"id": rec.plugin_id, "risk_tier": tier_str})
            if pid:
                rec = await mgr.plugin_manager.reload_plugin(pid)
                return JSONResponse({"id": rec.plugin_id, "status": rec.status})
            recs = await mgr.plugin_manager.reload_all()
            return JSONResponse({"count": len(recs)})
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    # ---- MCP Servers ----
    async def mcp_servers(request: Request) -> Response:
        if request.method == "GET":
            srvs = mgr.mcp_manager.list_servers()
            return JSONResponse(
                {
                    "servers": [
                        {
                            "id": s.server_id,
                            "transport": s.config.transport,
                            "enabled": s.config.enabled,
                            "status": s.status,
                            "risk_tier": (
                                s.risk_tier.value
                                if hasattr(s.risk_tier, "value")
                                else str(s.risk_tier)
                            ),
                            "tool_count": len(s.tools),
                            "tools": list(s.tools),
                            "target": s.config.command
                            if s.config.transport == "stdio"
                            else (s.config.url or ""),
                            "error": s.error or "",
                            "config": s.config.model_dump(mode="json"),
                        }
                        for s in srvs
                    ]
                }
            )
        body = await _json_body(request)
        try:
            raw_cfg = dict(body.get("config") or body)
            server_id = str(raw_cfg.get("id") or "").strip()
            existing = mgr.mcp_manager.get_server(server_id) if server_id else None
            if existing is not None:
                merged = existing.config.model_dump(mode="json")
                for key, val in raw_cfg.items():
                    if key in {"env", "headers"} and isinstance(val, dict):
                        prev_map = dict(merged.get(key) or {})
                        next_map: dict[str, str] = {}
                        for k, v in val.items():
                            k_str = str(k).strip()
                            if not k_str:
                                continue
                            v_str = str(v)
                            next_map[k_str] = prev_map.get(k_str, "") if v_str == "***" else v_str
                        merged[key] = next_map
                    else:
                        merged[key] = val
                raw_cfg = merged
            cfg = MCPServerConfig.model_validate(raw_cfg)
            rec = await mgr.mcp_manager.add_or_update_server(cfg)
            return JSONResponse({"server_id": rec.server_id, "status": rec.status})
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    async def mcp_item_action(request: Request) -> Response:
        sid = request.path_params["server_id"]
        if request.method == "DELETE":
            ok = await mgr.mcp_manager.remove_server(sid)
            return JSONResponse({"removed": ok, "server_id": sid})
        body = await _json_body(request)
        action = str(body.get("action") or "reconnect").lower()
        try:
            if action == "enable":
                rec = await mgr.mcp_manager.enable_server(sid)
            elif action == "disable":
                rec = await mgr.mcp_manager.disable_server(sid)
            elif action == "tier":
                rec = await mgr.mcp_manager.set_server_tier(sid, str(body.get("tier") or "confirm"))
            else:
                rec = await mgr.mcp_manager.reconnect_server(sid)
            return JSONResponse(
                {
                    "server_id": rec.server_id,
                    "status": rec.status,
                    "risk_tier": (
                        rec.risk_tier.value
                        if hasattr(rec.risk_tier, "value")
                        else str(rec.risk_tier)
                    ),
                }
            )
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    # ---- App Connector Gallery, Custom REST & Browser CDP ----
    async def gallery_and_connectors(_request: Request) -> Response:
        gallery = await asyncio.to_thread(mgr.connector_manager.list_gallery_statuses)
        rest = [
            {
                "id": r.config.id,
                "name": r.config.name,
                "description": r.description,
                "base_url": r.config.base_url,
                "enabled": r.config.enabled,
                "allow_local": r.allow_local,
                "risk_tier": r.risk_tier,
                "secret_keys": list(r.secret_keys),
                "missing_secrets": list(r.missing_secrets),
                "actions_count": r.actions_count,
                "status": (
                    "error"
                    if r.error
                    else (
                        "connected"
                        if r.enabled and not r.missing_secrets
                        else ("missing_secrets" if r.enabled else "disabled")
                    )
                ),
                "tools": list(r.tool_names),
                "tool_names": list(r.tool_names),
                "error": r.error or "",
                "config": r.config.model_dump(mode="json"),
            }
            for r in mgr.connector_manager.list_custom_connectors()
        ]
        cdp_status = mgr.browser_manager.status()
        cdp_tabs = mgr.browser_manager.list_tabs() if cdp_status.get("connected") else []
        return JSONResponse(
            {
                "gallery": gallery,
                "rest_connectors": rest,
                "browser_cdp": {**cdp_status, "tabs": cdp_tabs},
            }
        )

    async def gallery_action(request: Request) -> Response:
        body = await _json_body(request)
        action = str(body.get("action") or "").lower()
        pid = str(body.get("preset_id") or "").strip()
        try:
            if action == "toggle":
                res = await mgr.connector_manager.toggle_gallery_preset(
                    pid, bool(body.get("enabled", True))
                )
                return JSONResponse(res)
            if action == "secrets":
                values = body.get("values") or body.get("secrets") or {}
                res = await mgr.connector_manager.configure_gallery_secrets(
                    pid,
                    {str(k): str(v) for k, v in values.items()},
                    enable=bool(body.get("enable", True)),
                )
                return JSONResponse(res)
            if action == "install_mcp":
                params = body.get("params") or {}
                res = await mgr.connector_manager.install_mcp_preset(
                    pid, {str(k): str(v) for k, v in params.items()}
                )
                return JSONResponse(res)
            if action == "google_oauth":
                res = await mgr.connector_manager.start_google_oauth(
                    client_id=str(body.get("client_id") or "").strip() or None,
                    client_secret=str(body.get("client_secret") or "").strip() or None,
                    open_browser=bool(body.get("open_browser", True)),
                )
                return JSONResponse(res)
            if action == "google_disconnect":
                res = await mgr.connector_manager.disconnect_google_workspace()
                return JSONResponse(res)
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        return JSONResponse({"error": f"Unknown gallery action '{action}'."}, status_code=400)

    async def rest_connectors_handler(request: Request) -> Response:
        body = await _json_body(request)
        try:
            cfg = CustomConnectorConfig.model_validate(body.get("config") or body)
            secrets_raw = body.get("secrets") or {}
            secrets = {str(k): str(v) for k, v in secrets_raw.items() if str(v).strip()} or None
            rec = await mgr.connector_manager.add_or_update_custom_connector(cfg, secrets=secrets)
            rest_status = (
                "error"
                if rec.error
                else (
                    "connected"
                    if rec.enabled and not rec.missing_secrets
                    else ("missing_secrets" if rec.enabled else "disabled")
                )
            )
            return JSONResponse(
                {"id": rec.config.id, "status": rest_status, "tools": list(rec.tool_names)}
            )
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    async def rest_connector_item(request: Request) -> Response:
        cid = request.path_params["connector_id"]
        if request.method == "DELETE":
            ok = await mgr.connector_manager.remove_custom_connector(cid)
            return JSONResponse({"removed": ok, "id": cid})
        body = await _json_body(request)
        try:
            rec = await mgr.connector_manager.toggle_custom_connector(
                cid, bool(body.get("enabled", True))
            )
            rest_status = (
                "error"
                if rec.error
                else ("connected" if rec.enabled and not rec.missing_secrets else "disabled")
            )
            return JSONResponse(
                {"id": rec.config.id, "status": rest_status, "enabled": rec.config.enabled}
            )
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    # ---- Settings, Audio, Voices, Secrets & Onboarding ----
    async def settings_handler(request: Request) -> Response:
        s = mgr.settings
        if request.method == "GET":
            src, conflict = describe_gemini_key_source(
                s.env_file_path, dpapi_path=s.secrets_dpapi_path
            )
            return JSONResponse(
                {
                    "audio": s.audio.model_dump(mode="json"),
                    "brain": s.brain.model_dump(mode="json"),
                    "lifecycle": s.lifecycle.model_dump(mode="json"),
                    "memory": s.memory.model_dump(mode="json"),
                    "gui": s.gui.model_dump(mode="json"),
                    "vision": s.vision.model_dump(mode="json"),
                    "offline": s.offline.model_dump(mode="json"),
                    "browser": s.browser.model_dump(mode="json"),
                    "workflows": s.workflows.model_dump(mode="json"),
                    "rag": s.rag.model_dump(mode="json"),
                    "onboarding": s.onboarding.model_dump(mode="json"),
                    "web": s.web.model_dump(mode="json"),
                    "has_gemini_api_key": s.has_gemini_api_key,
                    "gemini_key_source": src,
                    "gemini_key_conflict": conflict,
                }
            )

        body = await _json_body(request)
        reconnect_brain = False
        if isinstance(body.get("audio"), dict):
            a = body["audio"]
            in_spec = a.get("input_device")
            out_spec = a.get("output_device")
            echo_mode = str(a.get("echo_guard_mode") or s.audio.echo_guard_mode)
            if in_spec is not None or out_spec is not None:
                await mgr.switch_audio_devices(
                    input_device=None if in_spec == "" else in_spec,
                    output_device=None if out_spec == "" else out_spec,
                )
            if echo_mode in {"full_duplex", "adaptive_vad", "half_duplex"}:
                mgr.echo_guard.mode = echo_mode  # type: ignore[assignment]
                s.audio.echo_guard_mode = echo_mode  # type: ignore[assignment]

        if isinstance(body.get("brain"), dict):
            b = body["brain"]
            if b.get("language_mode") in {"adaptive", "english", "tamil"}:
                await mgr.update_language_mode(b["language_mode"])
            if b.get("persona_register") in {
                "direct",
                "respectful_tanglish",
                "casual_buddy",
                "formal_butler",
            }:
                s.brain.persona_register = b["persona_register"]
                reconnect_brain = True
            if b.get("gemini_safety_mode") in {"off", "relaxed", "default"} and (
                s.brain.gemini_safety_mode != b["gemini_safety_mode"]
            ):
                s.brain.gemini_safety_mode = b["gemini_safety_mode"]
                reconnect_brain = True
            if "custom_instructions" in b:
                new_ci = str(b["custom_instructions"] or "").strip()
                if s.brain.custom_instructions != new_ci:
                    s.brain.custom_instructions = new_ci
                    reconnect_brain = True
            if (
                b.get("thinking_level") in {"minimal", "low", "medium", "high"}
                and s.brain.thinking_level != b["thinking_level"]
            ):
                s.brain.thinking_level = b["thinking_level"]
                reconnect_brain = True
            if "voice_name" in b:
                new_voice = str(b["voice_name"]).strip()
                if new_voice and s.brain.voice_name != new_voice:
                    s.brain.voice_name = new_voice
                    reconnect_brain = True
            if "enable_google_search" in b and (
                s.brain.enable_google_search != bool(b["enable_google_search"])
            ):
                s.brain.enable_google_search = bool(b["enable_google_search"])
                reconnect_brain = True
            if "enable_affective_dialog" in b and (
                s.brain.enable_affective_dialog != bool(b["enable_affective_dialog"])
            ):
                s.brain.enable_affective_dialog = bool(b["enable_affective_dialog"])
                reconnect_brain = True
            if "enable_proactive_audio" in b and (
                s.brain.enable_proactive_audio != bool(b["enable_proactive_audio"])
            ):
                s.brain.enable_proactive_audio = bool(b["enable_proactive_audio"])
                reconnect_brain = True

        if isinstance(body.get("offline"), dict):
            o = body["offline"]
            if "ollama_model" in o and str(o["ollama_model"]).strip():
                s.offline.ollama_model = str(o["ollama_model"]).strip()
            if "ollama_vision_model" in o:
                s.offline.ollama_vision_model = str(o["ollama_vision_model"]).strip()
            if o.get("stt_backend") in {"auto", "faster_whisper", "sapi5", "none"}:
                s.offline.stt_backend = o["stt_backend"]
            if o.get("tts_backend") in {"auto", "kokoro_onnx", "winrt_warm", "sapi5", "none"}:
                s.offline.tts_backend = o["tts_backend"]
            if "kokoro_voice" in o and str(o["kokoro_voice"]).strip():
                s.offline.kokoro_voice = str(o["kokoro_voice"]).strip()
            if "stream_sentences" in o:
                s.offline.stream_sentences = bool(o["stream_sentences"])

        if isinstance(body.get("workflows"), dict):
            wf_cfg = body["workflows"]
            if "quiet_hours_start" in wf_cfg:
                s.workflows.quiet_hours_start = str(wf_cfg["quiet_hours_start"]).strip()
            if "quiet_hours_end" in wf_cfg:
                s.workflows.quiet_hours_end = str(wf_cfg["quiet_hours_end"]).strip()
            if wf_cfg.get("ai_provider") in {"auto", "ollama", "gemini"}:
                s.workflows.ai_provider = wf_cfg["ai_provider"]

        if isinstance(body.get("web"), dict):
            wc = body["web"]
            raw_theme = str(wc.get("theme") or "").strip().lower()
            if raw_theme in {"obsidian", "onyx_slate", "arc_cyan", "daylight"}:
                raw_theme = "cyan"
            if raw_theme in {"cyan", "blue", "ember", "ice"}:
                s.web.theme = raw_theme
            if "reduced_motion" in wc:
                s.web.reduced_motion = bool(wc["reduced_motion"])
            if "hud_sfx_enabled" in wc:
                s.web.hud_sfx_enabled = bool(wc["hud_sfx_enabled"])
            if "sidebar_collapsed" in wc:
                s.web.sidebar_collapsed = bool(wc["sidebar_collapsed"])
            if "developer_mode" in wc:
                s.web.developer_mode = bool(wc["developer_mode"])
            preset = wc.get("safety_preset")
            if preset in {"strict", "balanced", "autonomous"}:
                s.web.safety_preset = preset
                await _apply_safety_preset(mgr, preset)

        if reconnect_brain:
            await mgr.reconnect_with_updated_config()

        if body.get("save_defaults", True):
            await asyncio.to_thread(save_user_settings, s)

        return JSONResponse({"saved": True, "reconnected_brain": reconnect_brain})

    async def get_audio_devices(_request: Request) -> Response:
        devs = await asyncio.to_thread(list_audio_devices)
        return JSONResponse(
            {
                "inputs": [
                    {"index": d.index, "name": d.name, "hostapi": d.hostapi, "spec": str(d.index)}
                    for d in devs
                    if d.max_input_channels > 0
                ],
                "outputs": [
                    {"index": d.index, "name": d.name, "hostapi": d.hostapi, "spec": str(d.index)}
                    for d in devs
                    if d.max_output_channels > 0
                ],
            }
        )

    async def get_voices(request: Request) -> Response:
        lang = request.query_params.get("lang", "").strip() or None
        query = request.query_params.get("q", "").strip() or None
        try:
            voices = await asyncio.to_thread(
                list_prebuilt_voices, mgr.settings, language_filter=lang, query=query
            )
            return JSONResponse(
                {
                    "voices": [
                        {
                            "id": v.voice_id,
                            "name": v.display_name,
                            "lang": v.language_code,
                            "gender": v.gender,
                            "persona": v.persona,
                        }
                        for v in voices[:250]
                    ]
                }
            )
        except Exception as exc:
            return JSONResponse({"error": str(exc), "voices": []}, status_code=400)

    async def secrets_gemini_key(request: Request) -> Response:
        if request.method == "DELETE":
            removed = await asyncio.to_thread(
                DPAPISecretStore(mgr.settings.secrets_dpapi_path).delete_secret,
                "GEMINI_API_KEY",
            )
            return JSONResponse({"removed": removed})
        body = await _json_body(request)
        raw_key = str(body.get("api_key") or "").strip()
        if not raw_key:
            return JSONResponse({"error": "Provide a non-empty API key."}, status_code=400)
        await asyncio.to_thread(
            DPAPISecretStore(mgr.settings.secrets_dpapi_path).set_secret,
            "GEMINI_API_KEY",
            raw_key,
        )
        mgr.settings.gemini_api_key = SecretStr(raw_key)
        src, conflict = describe_gemini_key_source(
            mgr.settings.env_file_path, dpapi_path=mgr.settings.secrets_dpapi_path
        )
        return JSONResponse({"saved": True, "source": src, "conflict": conflict})

    async def onboarding_status(_request: Request) -> Response:
        svc = DesktopOnboardingService(mgr.settings)
        checks = await asyncio.to_thread(svc.collect_preflight_checks)
        return JSONResponse(
            {
                "completed": mgr.settings.onboarding.completed,
                "desktop_shortcut_exists": svc.resolve_desktop_shortcut_path().exists(),
                "autostart_enabled": svc.is_autostart_enabled(),
                "checks": [c.to_dict() for c in checks],
            }
        )

    async def onboarding_action(request: Request) -> Response:
        action = request.path_params["action"]
        body = await _json_body(request)
        svc = DesktopOnboardingService(mgr.settings)
        if action == "shortcuts":
            res = await asyncio.to_thread(
                svc.install_shortcuts,
                desktop=bool(body.get("desktop", True)),
                start_menu=bool(body.get("start_menu", True)),
                start_sleeping=bool(body.get("start_sleeping", False)),
            )
            return JSONResponse({"message": res.message, "icon_path": str(res.icon_path)})
        if action == "autostart":
            enabled = await asyncio.to_thread(svc.set_autostart, bool(body.get("enabled", False)))
            return JSONResponse({"autostart_enabled": enabled})
        if action == "complete":
            saved = await asyncio.to_thread(svc.mark_completed, True)
            return JSONResponse({"completed": True, "saved_path": str(saved)})
        return JSONResponse({"error": f"Unknown onboarding action '{action}'."}, status_code=404)

    return [
        Route("/api/workflows", list_workflows, methods=["GET"]),
        Route("/api/workflows", save_or_install_workflow, methods=["POST"]),
        Route("/api/workflows/{workflow_id}", workflow_item_action, methods=["POST", "DELETE"]),
        Route("/api/plugins", list_plugins, methods=["GET"]),
        Route("/api/plugins/action", plugin_action, methods=["POST"]),
        Route("/api/mcp", mcp_servers, methods=["GET", "POST"]),
        Route("/api/mcp/{server_id}", mcp_item_action, methods=["POST", "DELETE"]),
        Route("/api/extensions/overview", gallery_and_connectors, methods=["GET"]),
        Route("/api/gallery/action", gallery_action, methods=["POST"]),
        Route("/api/rest-connectors", rest_connectors_handler, methods=["POST"]),
        Route(
            "/api/rest-connectors/{connector_id}", rest_connector_item, methods=["POST", "DELETE"]
        ),
        Route("/api/settings", settings_handler, methods=["GET", "PATCH", "POST"]),
        Route("/api/audio/devices", get_audio_devices, methods=["GET"]),
        Route("/api/voices", get_voices, methods=["GET"]),
        Route("/api/secrets/gemini-key", secrets_gemini_key, methods=["POST", "DELETE"]),
        Route("/api/onboarding", onboarding_status, methods=["GET"]),
        Route("/api/onboarding/{action}", onboarding_action, methods=["POST"]),
    ]


__all__ = ["build_extension_routes"]

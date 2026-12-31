"""Audio Devices & Bluetooth Earbuds CLI command handlers."""

from __future__ import annotations

import argparse
import asyncio
from typing import Any

from jarvis.audio.bt_hfp import activate_handsfree_service, diagnose_hfp_endpoint
from jarvis.audio.earbuds import (
    detect_bluetooth_earbuds,
    resolve_mode_devices,
    test_microphone_sync,
    test_speaker_sync,
)
from jarvis.cli.formatters import render_kv, render_table
from jarvis.cli.handlers._base import DispatcherMixinBase
from jarvis.config.settings import load_settings, save_user_settings


class AudioHandlersMixin(DispatcherMixinBase):
    """Handles `audio` command group (status, earbuds, mode, test-mic, test-speaker)."""

    def _resolve_audio_settings(self) -> tuple[Any, Any]:
        mgr = getattr(self._client, "_manager", None)
        if mgr is not None and getattr(mgr, "settings", None) is not None:
            return mgr, mgr.settings
        return None, load_settings(anchor_caches=False)

    async def _cmd_audio(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        mgr, settings = self._resolve_audio_settings()

        if act == "earbuds":
            target = settings.audio.earbuds.target_device_name
            found = await asyncio.to_thread(detect_bluetooth_earbuds, target)
            rows = [d.to_dict() for d in found]
            self._emit(
                ns,
                {"target": target, "earbuds": rows},
                lambda _d: render_table(
                    ["Target", "Name", "Status", "Host API", "Output", "Mic"],
                    [
                        [
                            "*" if r["is_target"] else "",
                            r["name"],
                            r["status"],
                            r["hostapi"] or "-",
                            "ready" if r["output_active"] else "off",
                            "ready" if r["input_active"] else "inactive",
                        ]
                        for r in rows
                    ],
                    title=f"BLUETOOTH EARBUDS (Target: {target})",
                ),
            )
            return

        if act == "mode":
            target_mode = str(ns.mode).strip().lower()
            dev_override = str(getattr(ns, "device", "") or "").strip() or None
            if mgr is not None and hasattr(mgr, "set_audio_mode"):
                route = await mgr.set_audio_mode(
                    target_mode,
                    target_device_name=dev_override,
                )
                save_user_settings(mgr.settings)
            else:
                settings.audio.earbuds.mode = target_mode  # type: ignore[assignment]
                if dev_override is not None:
                    settings.audio.earbuds.target_device_name = dev_override
                route = await asyncio.to_thread(resolve_mode_devices, settings)
                save_user_settings(settings)

            payload = {
                "mode": route.mode,
                "input": route.input_label,
                "output": route.output_label,
                "hybrid_mic_fallback": route.hybrid_mic_fallback,
                "disconnected_fallback": route.disconnected_fallback,
                "message": route.message,
            }
            self._emit(
                ns,
                payload,
                lambda d: render_kv(
                    [
                        ("Mode", d["mode"]),
                        ("Active Mic", d["input"]),
                        ("Active Speaker", d["output"]),
                        ("Hybrid Mic Fallback", d["hybrid_mic_fallback"]),
                        ("Disconnected Fallback", d["disconnected_fallback"]),
                        ("Note", d["message"]),
                    ],
                    title="AUDIO MODE UPDATED",
                ),
            )
            return

        if act == "test-mic":
            raw_dev = str(getattr(ns, "device", "") or "").strip()
            spec: int | str | None = (
                int(raw_dev) if raw_dev.lstrip("-").isdigit() else (raw_dev or None)
            )
            if spec is None and settings.audio.earbuds.mode == "earbuds":
                route = await asyncio.to_thread(resolve_mode_devices, settings)
                spec = route.input_spec
            res = await asyncio.to_thread(test_microphone_sync, spec, duration_s=1.0)
            self._emit(
                ns,
                res,
                lambda d: render_kv(
                    [
                        ("OK", d["ok"]),
                        ("Device", d["device"]),
                        ("RMS", d["rms"]),
                        ("Peak", d["peak"]),
                        ("Message", d["message"]),
                    ],
                    title="MICROPHONE TEST",
                ),
            )
            return

        if act == "test-speaker":
            raw_dev = str(getattr(ns, "device", "") or "").strip()
            spec = int(raw_dev) if raw_dev.lstrip("-").isdigit() else (raw_dev or None)
            if spec is None and settings.audio.earbuds.mode == "earbuds":
                route = await asyncio.to_thread(resolve_mode_devices, settings)
                spec = route.output_spec
            res = await asyncio.to_thread(test_speaker_sync, spec)
            self._emit(
                ns,
                res,
                lambda d: render_kv(
                    [("OK", d["ok"]), ("Device", d["device"]), ("Message", d["message"])],
                    title="SPEAKER TEST",
                ),
            )
            return

        if act == "connect-mic":
            target = settings.audio.earbuds.target_device_name
            if mgr is not None and hasattr(mgr, "connect_earbuds_mic"):
                ready, diag, route = await mgr.connect_earbuds_mic()
                payload = {
                    "ok": ready,
                    "hfp_state": diag.capture_state,
                    "summary": diag.summary,
                    "hint": diag.hint,
                    "active_input": route.input_label,
                    "active_output": route.output_label,
                }
            else:
                ok, diag = await asyncio.to_thread(activate_handsfree_service, target)
                payload = {
                    "ok": ok,
                    "hfp_state": diag.capture_state,
                    "summary": diag.summary,
                    "hint": diag.hint,
                    "active_input": diag.capture_label or "unavailable",
                    "active_output": "",
                }
            self._emit(
                ns,
                payload,
                lambda d: render_kv(
                    [
                        ("Ready", d["ok"]),
                        ("HFP State", d["hfp_state"]),
                        ("Active Mic", d["active_input"]),
                        ("Summary", d["summary"]),
                        ("Hint", d["hint"]),
                    ],
                    title="CONNECT EARBUDS MIC (HFP)",
                ),
            )
            return

        if act == "mic-mode":
            clean = str(ns.mic_mode).strip().lower()
            if mgr is not None and hasattr(mgr, "set_earbuds_mic_mode"):
                route = await mgr.set_earbuds_mic_mode(clean)
                save_user_settings(mgr.settings)
            else:
                settings.audio.earbuds.mic_mode = clean  # type: ignore[assignment]
                route = await asyncio.to_thread(resolve_mode_devices, settings)
                save_user_settings(settings)
            payload = {
                "mic_mode": route.mic_mode,
                "active_input": route.input_label,
                "active_output": route.output_label,
                "waiting_for_hfp_mic": route.waiting_for_hfp_mic,
                "message": route.message,
            }
            self._emit(
                ns,
                payload,
                lambda d: render_kv(
                    [
                        ("Mic Mode", d["mic_mode"]),
                        ("Active Mic", d["active_input"]),
                        ("Active Speaker", d["active_output"]),
                        ("Waiting For HFP", d["waiting_for_hfp_mic"]),
                        ("Note", d["message"]),
                    ],
                    title="EARBUDS LISTENING MODE",
                ),
            )
            return

        if act == "ptt":
            if mgr is None or not hasattr(mgr, "trigger_earbuds_ptt"):
                payload = {
                    "ok": False,
                    "message": "Tap-to-talk requires an active JARVIS voice session (--attach).",
                }
            else:
                route = await mgr.trigger_earbuds_ptt()
                payload = {
                    "ok": True,
                    "active_input": route.input_label,
                    "active_output": route.output_label,
                    "waiting_for_hfp_mic": route.waiting_for_hfp_mic,
                    "message": route.message,
                }
            self._emit(
                ns,
                payload,
                lambda d: render_kv(
                    [(k, v) for k, v in d.items()],
                    title="EARBUDS TAP-TO-TALK",
                ),
            )
            return

        route = await asyncio.to_thread(resolve_mode_devices, settings)
        eb = settings.audio.earbuds
        hfp_diag = await asyncio.to_thread(diagnose_hfp_endpoint, eb.target_device_name)
        payload = {
            "configured_mode": eb.mode,
            "active_mode": route.mode,
            "mic_mode": eb.mic_mode,
            "ptt_hotkey": eb.ptt_hotkey,
            "target_device_name": eb.target_device_name,
            "hfp_state": hfp_diag.capture_state,
            "hfp_hint": hfp_diag.hint,
            "auto_fallback_to_system": eb.auto_fallback_to_system,
            "system_input_device": settings.audio.input_device,
            "system_output_device": settings.audio.output_device,
            "active_input": route.input_label,
            "active_output": route.output_label,
            "hybrid_mic_fallback": route.hybrid_mic_fallback,
            "disconnected_fallback": route.disconnected_fallback,
            "waiting_for_hfp_mic": route.waiting_for_hfp_mic,
            "message": route.message,
        }
        self._emit(
            ns,
            payload,
            lambda d: render_kv(
                [
                    ("Configured Mode", d["configured_mode"]),
                    ("Active Mode", d["active_mode"]),
                    ("Listening Mode", d["mic_mode"]),
                    ("PTT Hotkey", d["ptt_hotkey"]),
                    ("Target Earbuds", d["target_device_name"]),
                    ("HFP Mic State", d["hfp_state"]),
                    ("Auto Fallback", d["auto_fallback_to_system"]),
                    ("System Mic Spec", d["system_input_device"]),
                    ("System Speaker Spec", d["system_output_device"]),
                    ("Active Mic", d["active_input"]),
                    ("Active Speaker", d["active_output"]),
                    ("Hint", d["hfp_hint"]),
                    ("Note", d["message"]),
                ],
                title="AUDIO DEVICES STATUS",
            ),
        )

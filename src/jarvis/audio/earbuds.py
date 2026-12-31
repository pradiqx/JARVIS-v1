"""Independent Bluetooth earbuds detection, routing, and mic/speaker test helpers."""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

import numpy as np
import sounddevice as sd

from jarvis.audio.devices import AudioDeviceError, AudioDeviceInfo, StreamKind, list_audio_devices
from jarvis.audio.pcm import compute_rms, generate_tone_pcm16
from jarvis.config.logging_setup import get_logger
from jarvis.config.settings import resolve_powershell_executable

if TYPE_CHECKING:
    from jarvis.config.settings import JarvisSettings

logger = get_logger("jarvis.audio.earbuds")

_HOSTAPI_RANK: dict[str, int] = {
    "windows wasapi": 0,
    "windows directsound": 1,
    "mme": 2,
}
_BT_NAME_HINT_RE = re.compile(
    r"(buds|airpods|earbuds|headset|headphones|hands-free|wh-|wf-|sony|bose|jbl|boat|"
    r"oneplus|nord|realme|pixel buds|galaxy buds|freebuds|soundcore|beats|sennheiser)",
    flags=re.IGNORECASE,
)
_ENDPOINT_PREFIX_RE = re.compile(
    r"^(headphones|headset|speakers|microphone)\s*\(([^)]+)\)?\s*$", re.I
)
_BT_SUFFIX_NOISE_RE = re.compile(
    r"\s+(avrcp transport|hands-free ag audio|hands-free hf audio|hands-free|stereo|audio)$",
    flags=re.IGNORECASE,
)


@dataclass(frozen=True)
class BluetoothDeviceInfo:
    """Normalized Bluetooth earbuds status merged from Windows PnP and PortAudio."""

    name: str
    status: str
    is_connected: bool
    is_target: bool
    output_endpoint: str = ""
    input_endpoint: str = ""
    hfp_output_endpoint: str = ""
    output_device_index: int | None = None
    input_device_index: int | None = None
    hfp_output_device_index: int | None = None
    output_active: bool = False
    input_active: bool = False
    hfp_output_active: bool = False
    hostapi: str = ""
    profile_note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "status": self.status,
            "is_connected": self.is_connected,
            "is_target": self.is_target,
            "output_endpoint": self.output_endpoint,
            "input_endpoint": self.input_endpoint,
            "hfp_output_endpoint": self.hfp_output_endpoint,
            "output_device_index": self.output_device_index,
            "input_device_index": self.input_device_index,
            "hfp_output_device_index": self.hfp_output_device_index,
            "output_active": self.output_active,
            "input_active": self.input_active,
            "hfp_output_active": self.hfp_output_active,
            "hostapi": self.hostapi,
            "profile_note": self.profile_note,
        }


@dataclass(frozen=True)
class ResolvedAudioRoute:
    """Active live audio stream route resolved without overwriting System Audio config."""

    mode: Literal["system", "earbuds"]
    input_spec: str | int | None
    output_spec: str | int | None
    input_label: str
    output_label: str
    hybrid_mic_fallback: bool = False
    disconnected_fallback: bool = False
    target_device_name: str = ""
    message: str = ""
    mic_mode: Literal["always_on", "push_to_talk"] = "always_on"
    ptt_active: bool = False
    waiting_for_hfp_mic: bool = False


def _hostapi_priority(hostapi: str) -> int:
    low = (hostapi or "").strip().lower()
    if "wdm-ks" in low:
        return 99
    return _HOSTAPI_RANK.get(low, 10)


def is_clean_endpoint(dev: AudioDeviceInfo) -> bool:
    """Exclude raw WDM-KS driver entries and internal system driver paths."""
    if _hostapi_priority(dev.hostapi) >= 99:
        return False
    low = dev.name.lower()
    return "@system32" not in low and "drivers\\" not in low


def _canonical_bt_name(raw_name: str) -> str:
    clean = " ".join((raw_name or "").strip().split())
    m = _ENDPOINT_PREFIX_RE.match(clean)
    if m:
        clean = m.group(2).strip()
    clean = _BT_SUFFIX_NOISE_RE.sub("", clean).strip()
    return clean


def _names_match(candidate: str, target: str) -> bool:
    c_low = candidate.strip().lower()
    t_low = target.strip().lower()
    if not c_low or not t_low:
        return False
    if c_low == t_low:
        return True
    # Avoid matching MME-truncated prefixes like "OnePlus Nord Buds 4" against "2r"
    return t_low in c_low or (len(c_low) >= 8 and c_low in t_low and not c_low.endswith("buds"))


def _query_pnp_bluetooth_rows(timeout_s: float = 4.0) -> list[dict[str, str]]:
    """Query Windows PnP Bluetooth & AudioEndpoint state safely (soft-fails if unavailable)."""
    try:
        ps_exe = resolve_powershell_executable()
        script = (
            "Get-PnpDevice -Class Bluetooth,AudioEndpoint -ErrorAction SilentlyContinue "
            "| Select-Object Status,Class,FriendlyName "
            "| ConvertTo-Json -Compress -Depth 2"
        )
        completed = subprocess.run(  # noqa: S603 - resolved PowerShell binary + fixed script
            [ps_exe, "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=False,
        )
        raw = (completed.stdout or "").strip()
        if not raw:
            return []
        parsed = json.loads(raw)
        rows = (
            parsed if isinstance(parsed, list) else ([parsed] if isinstance(parsed, dict) else [])
        )
        out: list[dict[str, str]] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            fname = str(row.get("FriendlyName") or "").strip()
            if not fname:
                continue
            out.append(
                {
                    "Status": str(row.get("Status") or "").strip(),
                    "Class": str(row.get("Class") or "").strip(),
                    "FriendlyName": fname,
                }
            )
        return out
    except Exception as exc:
        logger.debug("pnp_bluetooth_probe_skipped", error=str(exc))
        return []


def filter_clean_endpoints(
    kind: StreamKind,
    *,
    devices: list[AudioDeviceInfo] | None = None,
) -> list[dict[str, Any]]:
    """Return deduplicated WASAPI-preferred audio endpoints excluding noisy WDM-KS rows."""
    catalog = devices if devices is not None else list_audio_devices()
    candidates = [d for d in catalog if d.supports(kind) and is_clean_endpoint(d)]
    candidates.sort(key=lambda d: (_hostapi_priority(d.hostapi), d.index))

    seen_names: set[str] = set()
    rows: list[dict[str, Any]] = []
    for dev in candidates:
        # Collapse truncated MME duplicates when full WASAPI/DirectSound name already seen.
        key = dev.name.strip().lower()
        if key in seen_names:
            continue
        if _hostapi_priority(dev.hostapi) >= 2 and any(
            existing.startswith(key) for existing in seen_names
        ):
            continue
        seen_names.add(key)
        rows.append(
            {
                "deviceId": dev.index,
                "name": dev.name,
                "hostapi": dev.hostapi,
                "rate": int(dev.default_samplerate),
                "isDefault": bool(
                    dev.is_default_input if kind == "input" else dev.is_default_output
                ),
            }
        )
    return rows


def detect_bluetooth_earbuds(
    target_name: str = "OnePlus Nord Buds 4 Pro",
    *,
    devices: list[AudioDeviceInfo] | None = None,
    pnp_rows: list[dict[str, str]] | None = None,
) -> list[BluetoothDeviceInfo]:
    """Detect paired/connected Bluetooth earbuds combining Windows PnP and PortAudio."""
    try:
        catalog = devices if devices is not None else list_audio_devices()
    except Exception as exc:
        logger.debug("earbuds_portaudio_list_failed", error=str(exc))
        catalog = []

    pnp = pnp_rows if pnp_rows is not None else _query_pnp_bluetooth_rows()
    clean_devs = [d for d in catalog if is_clean_endpoint(d)]
    clean_devs.sort(key=lambda d: (_hostapi_priority(d.hostapi), d.index))

    grouped: dict[str, dict[str, Any]] = {}

    def _ensure_bucket(raw_label: str) -> dict[str, Any] | None:
        canon = _canonical_bt_name(raw_label)
        if not canon or canon.lower() in {"microsoft bluetooth enumerator", "bluetooth"}:
            return None
        key = canon.lower()
        if key not in grouped:
            grouped[key] = {
                "name": canon,
                "pnp_paired": False,
                "pnp_out_ok": False,
                "pnp_in_ok": False,
                "out_dev": None,
                "hfp_out_dev": None,
                "in_dev": None,
            }
        return grouped[key]

    # 1. Seed from Windows PnP rows (filters to likely earbuds/headsets or exact target).
    for row in pnp:
        fname = str(row.get("FriendlyName") or "").strip()
        cls_name = str(row.get("Class") or "").strip().lower()
        status_ok = str(row.get("Status") or "").strip().lower() == "ok"
        if not fname:
            continue
        if not _BT_NAME_HINT_RE.search(fname) and not _names_match(fname, target_name):
            continue
        bucket = _ensure_bucket(fname)
        if bucket is None:
            continue
        low_fname = fname.lower()
        if cls_name == "bluetooth" and status_ok:
            bucket["pnp_paired"] = True
        elif cls_name == "audioendpoint":
            if low_fname.startswith("headphones") and status_ok:
                bucket["pnp_out_ok"] = True
            elif (low_fname.startswith("headset") or "hands-free" in low_fname) and status_ok:
                bucket["pnp_in_ok"] = True

    # 2. Match live PortAudio endpoints (WASAPI preferred over DirectSound / MME).
    for dev in clean_devs:
        low_name = dev.name.lower()
        is_bt_audio = (
            low_name.startswith("headphones")
            or low_name.startswith("headset")
            or "hands-free" in low_name
            or _names_match(dev.name, target_name)
        )
        if not is_bt_audio:
            continue
        canon = _canonical_bt_name(dev.name)
        # Skip MME-truncated 31-char name if it matches an already-grouped longer name.
        matched_key = None
        for existing_key in grouped:
            if existing_key == canon.lower() or (
                len(canon) >= 12
                and existing_key.startswith(canon.lower())
                and _hostapi_priority(dev.hostapi) >= 2
            ):
                matched_key = existing_key
                break
        bucket = grouped[matched_key] if matched_key is not None else _ensure_bucket(dev.name)
        if bucket is None:
            continue
        if dev.supports("output"):
            if "hands-free" in low_name or low_name.startswith("headset"):
                if bucket["hfp_out_dev"] is None:
                    bucket["hfp_out_dev"] = dev
            elif bucket["out_dev"] is None:
                bucket["out_dev"] = dev
        if dev.supports("input") and bucket["in_dev"] is None:
            bucket["in_dev"] = dev

    results: list[BluetoothDeviceInfo] = []
    for bucket in grouped.values():
        a2dp_dev: AudioDeviceInfo | None = bucket["out_dev"]
        hfp_out_dev: AudioDeviceInfo | None = bucket["hfp_out_dev"]
        out_dev: AudioDeviceInfo | None = a2dp_dev or hfp_out_dev
        in_dev: AudioDeviceInfo | None = bucket["in_dev"]
        out_active = out_dev is not None
        hfp_out_active = hfp_out_dev is not None
        in_active = in_dev is not None
        is_connected = out_active or in_active or bucket["pnp_out_ok"] or bucket["pnp_in_ok"]
        is_target = _names_match(bucket["name"], target_name)

        if out_active and in_active:
            status = "Connected (Mic + Stereo)" if a2dp_dev else "Connected (Hands-Free)"
            note = "Both earbuds speaker and Hands-Free microphone are active."
        elif out_active and not in_active:
            status = "Connected (Stereo)"
            note = (
                "A2DP stereo output is active; Hands-Free mic endpoint is inactive on Windows "
                "(Earbuds Mode uses System mic automatically)."
            )
        elif in_active:
            status = "Connected (Mic Only)"
            note = "Hands-Free microphone is active; output endpoint unavailable."
        elif bucket["pnp_paired"]:
            status = "Paired (Disconnected)"
            note = "Paired via Bluetooth — turn on or connect earbuds to activate audio."
        else:
            status = "Disconnected"
            note = "Audio endpoint not currently active."

        results.append(
            BluetoothDeviceInfo(
                name=bucket["name"],
                status=status,
                is_connected=is_connected,
                is_target=is_target,
                output_endpoint=out_dev.name if out_dev else "",
                input_endpoint=in_dev.name if in_dev else "",
                hfp_output_endpoint=hfp_out_dev.name if hfp_out_dev else "",
                output_device_index=out_dev.index if out_dev else None,
                input_device_index=in_dev.index if in_dev else None,
                hfp_output_device_index=hfp_out_dev.index if hfp_out_dev else None,
                output_active=out_active,
                input_active=in_active,
                hfp_output_active=hfp_out_active,
                hostapi=(out_dev.hostapi if out_dev else (in_dev.hostapi if in_dev else "")),
                profile_note=note,
            )
        )

    results.sort(
        key=lambda d: (0 if d.is_target else 1, 0 if d.is_connected else 1, d.name.lower())
    )
    return results


def _promote_to_wasapi(
    device: AudioDeviceInfo,
    candidates: list[AudioDeviceInfo],
    kind: StreamKind,
) -> AudioDeviceInfo:
    """Promote a DirectSound/MME endpoint to its matching clean Windows WASAPI endpoint."""
    if _hostapi_priority(device.hostapi) not in {1, 2}:
        return device
    dev_norm = " ".join(device.name.lower().split())
    if not dev_norm:
        return device
    allow_prefix = len(device.name) >= 30 or ("(" in dev_norm and not dev_norm.endswith(")"))

    matches: list[tuple[tuple[int, int, int, int], AudioDeviceInfo]] = []
    for cand in candidates:
        if _hostapi_priority(cand.hostapi) != 0:
            continue
        cand_norm = " ".join(cand.name.lower().split())
        is_exact = cand_norm == dev_norm
        if not is_exact and not (allow_prefix and cand_norm.startswith(dev_norm)):
            continue
        is_default = cand.is_default_input if kind == "input" else cand.is_default_output
        matches.append(
            (
                (
                    0 if is_exact else 1,
                    0 if is_default else 1,
                    abs(len(cand_norm) - len(dev_norm)),
                    cand.index,
                ),
                cand,
            )
        )
    if not matches:
        return device
    matches.sort(key=lambda item: item[0])
    promoted = matches[0][1]
    if promoted.index != device.index:
        logger.debug(
            "earbuds_endpoint_promoted_to_wasapi",
            kind=kind,
            from_index=device.index,
            from_hostapi=device.hostapi,
            to_index=promoted.index,
            to_name=promoted.name,
        )
    return promoted


def _find_explicit_device(
    spec: str | int | None,
    kind: StreamKind,
    catalog: list[AudioDeviceInfo],
) -> AudioDeviceInfo | None:
    if spec is None or (isinstance(spec, str) and not spec.strip()):
        return None
    candidates = [d for d in catalog if d.supports(kind) and is_clean_endpoint(d)]
    candidates.sort(key=lambda d: (_hostapi_priority(d.hostapi), d.index))
    if isinstance(spec, int) or (isinstance(spec, str) and spec.strip().lstrip("-").isdigit()):
        idx = int(spec)
        found = next((d for d in candidates if d.index == idx), None)
        if found is None or _hostapi_priority(found.hostapi) == 0:
            return found
        return _promote_to_wasapi(found, candidates, kind)
    needle = str(spec).strip().lower()
    return next((d for d in candidates if needle in d.name.lower()), None)


def resolve_system_fallback_specs(
    settings: JarvisSettings,
    *,
    devices: list[AudioDeviceInfo] | None = None,
) -> tuple[str | int | None, str | int | None, bool, bool]:
    """Return usable system audio (input_spec, output_spec, in_replaced, out_replaced)."""
    try:
        catalog = devices if devices is not None else list_audio_devices()
    except Exception:
        catalog = []

    def _sanitize(spec: str | int | None, kind: StreamKind) -> tuple[str | int | None, bool]:
        if spec is None or (isinstance(spec, str) and not spec.strip()) or not catalog:
            return spec, False
        if _find_explicit_device(spec, kind, catalog) is not None:
            return spec, False
        return None, True

    in_spec, in_replaced = _sanitize(settings.audio.input_device, "input")
    out_spec, out_replaced = _sanitize(settings.audio.output_device, "output")
    return in_spec, out_spec, in_replaced, out_replaced


def resolve_mode_devices(
    settings: JarvisSettings,
    *,
    devices: list[AudioDeviceInfo] | None = None,
    pnp_rows: list[dict[str, str]] | None = None,
    ptt_active: bool = False,
) -> ResolvedAudioRoute:
    """Resolve active live input/output device specs for System Audio or Earbuds Mode."""
    eb = settings.audio.earbuds
    sys_in = settings.audio.input_device
    sys_out = settings.audio.output_device
    target = (eb.target_device_name or "OnePlus Nord Buds 4 Pro").strip()

    try:
        catalog = devices if devices is not None else list_audio_devices()
    except Exception:
        catalog = []

    eff_sys_in, eff_sys_out, sys_in_replaced, sys_out_replaced = resolve_system_fallback_specs(
        settings, devices=catalog
    )

    def _label(
        spec: str | int | None,
        kind: StreamKind,
        fallback: str,
        *,
        saved_spec: str | int | None = None,
        replaced: bool = False,
    ) -> str:
        found = _find_explicit_device(spec, kind, catalog)
        if found is not None:
            return found.name
        if spec is None:
            default_dev = next(
                (
                    d
                    for d in catalog
                    if d.supports(kind)
                    and (d.is_default_input if kind == "input" else d.is_default_output)
                ),
                None,
            )
            base = default_dev.name if default_dev else fallback
            if replaced and saved_spec is not None:
                return f"{base} (saved #{saved_spec} unavailable)"
            return base
        return str(spec)

    sys_in_label = _label(
        eff_sys_in,
        "input",
        "System Default Microphone",
        saved_spec=sys_in,
        replaced=sys_in_replaced,
    )
    sys_out_label = _label(
        eff_sys_out,
        "output",
        "System Default Speaker",
        saved_spec=sys_out,
        replaced=sys_out_replaced,
    )

    if eb.mode != "earbuds":
        sys_msg = (
            f"Using System Audio ({sys_in_label} / {sys_out_label})."
            if (sys_in_replaced or sys_out_replaced)
            else "Using System Audio microphone and speaker."
        )
        return ResolvedAudioRoute(
            mode="system",
            input_spec=eff_sys_in,
            output_spec=eff_sys_out,
            input_label=sys_in_label,
            output_label=sys_out_label,
            target_device_name=target,
            message=sys_msg,
        )

    detected = detect_bluetooth_earbuds(target_name=target, devices=catalog, pnp_rows=pnp_rows)
    target_info = next((d for d in detected if d.is_target), None)
    mic_mode: Literal["always_on", "push_to_talk"] = (
        "push_to_talk"
        if str(getattr(eb, "mic_mode", "always_on")).strip().lower() == "push_to_talk"
        else "always_on"
    )
    pair_hfp_out = bool(getattr(eb, "pair_hfp_output_with_mic", True))

    explicit_out = _find_explicit_device(eb.output_device, "output", catalog)
    a2dp_out = explicit_out
    if a2dp_out is None and target_info is not None and target_info.output_device_index is not None:
        a2dp_out = next(
            (d for d in catalog if d.index == target_info.output_device_index), None
        )
    hfp_out = None
    if target_info is not None and target_info.hfp_output_device_index is not None:
        hfp_out = next(
            (d for d in catalog if d.index == target_info.hfp_output_device_index), None
        )

    out_dev = a2dp_out or hfp_out
    in_dev = _find_explicit_device(eb.input_device, "input", catalog)
    if (
        in_dev is None
        and eb.prefer_handsfree_mic
        and target_info is not None
        and target_info.input_device_index is not None
    ):
        in_dev = next((d for d in catalog if d.index == target_info.input_device_index), None)

    if out_dev is None:
        if eb.auto_fallback_to_system:
            return ResolvedAudioRoute(
                mode="system",
                input_spec=eff_sys_in,
                output_spec=eff_sys_out,
                input_label=sys_in_label,
                output_label=sys_out_label,
                disconnected_fallback=True,
                target_device_name=target,
                mic_mode=mic_mode,
                ptt_active=False,
                waiting_for_hfp_mic=False,
                message=(
                    f"Bluetooth earbuds '{target}' are disconnected; "
                    "automatically using System Audio."
                ),
            )
        raise AudioDeviceError(
            f"Bluetooth earbuds '{target}' are not connected as an active audio output device."
        )

    if mic_mode == "push_to_talk" and not ptt_active:
        return ResolvedAudioRoute(
            mode="earbuds",
            input_spec=eff_sys_in,
            output_spec=out_dev.index,
            input_label=sys_in_label,
            output_label=out_dev.name,
            target_device_name=target,
            mic_mode="push_to_talk",
            ptt_active=False,
            waiting_for_hfp_mic=(in_dev is None),
            message=(
                f"Earbuds stereo idle ({out_dev.name}); press {eb.ptt_hotkey} "
                "or click Talk Now to speak through your earbuds mic."
            ),
        )

    if in_dev is None:
        return ResolvedAudioRoute(
            mode="earbuds",
            input_spec=eff_sys_in,
            output_spec=out_dev.index,
            input_label=sys_in_label,
            output_label=out_dev.name,
            hybrid_mic_fallback=True,
            target_device_name=target,
            mic_mode=mic_mode,
            ptt_active=ptt_active,
            waiting_for_hfp_mic=True,
            message=(
                f"Earbuds speaker active ({out_dev.name}); Hands-Free mic is inactive on Windows "
                f"— using System mic ({sys_in_label})."
            ),
        )

    chosen_out = (
        hfp_out
        if (explicit_out is None and pair_hfp_out and hfp_out is not None)
        else out_dev
    )
    return ResolvedAudioRoute(
        mode="earbuds",
        input_spec=in_dev.index,
        output_spec=chosen_out.index,
        input_label=in_dev.name,
        output_label=chosen_out.name,
        target_device_name=target,
        mic_mode=mic_mode,
        ptt_active=ptt_active,
        waiting_for_hfp_mic=False,
        message=f"Earbuds Mode active: {in_dev.name} / {chosen_out.name}.",
    )


def test_microphone_sync(
    device_spec: str | int | None = None,
    *,
    duration_s: float = 1.0,
) -> dict[str, Any]:
    """Capture a brief sample from the specified microphone and return RMS/peak diagnostics."""
    try:
        catalog = list_audio_devices()
        dev = _find_explicit_device(device_spec, "input", catalog)
        if dev is None:
            if device_spec is not None and str(device_spec).strip():
                return {
                    "ok": False,
                    "device": str(device_spec),
                    "rms": 0.0,
                    "peak": 0.0,
                    "message": f"Microphone '{device_spec}' is not connected or inactive.",
                }
            dev = next((d for d in catalog if d.is_default_input and d.supports("input")), None)
        if dev is None:
            return {
                "ok": False,
                "device": "",
                "rms": 0.0,
                "peak": 0.0,
                "message": "No active microphone detected.",
            }
        sr = int(dev.default_samplerate or 16000)
        frames = max(1, round(sr * max(0.25, min(duration_s, 3.0))))
        recording = sd.rec(frames, samplerate=sr, channels=1, dtype="int16", device=dev.index)
        sd.wait()
        mono = np.asarray(recording, dtype=np.int16).reshape(-1)
        rms = compute_rms(mono)
        peak = float(np.max(np.abs(mono.astype(np.float32))) / 32768.0) if mono.size else 0.0
        heard = "Signal detected!" if rms >= 0.005 else "Quiet — speak closer or check mute."
        return {
            "ok": True,
            "device": dev.name,
            "rms": round(rms, 4),
            "peak": round(min(1.0, peak), 4),
            "message": f"Mic test OK on {dev.name} (RMS {rms:.3f}, Peak {peak:.3f}). {heard}",
        }
    except Exception as exc:
        return {
            "ok": False,
            "device": str(device_spec or ""),
            "rms": 0.0,
            "peak": 0.0,
            "message": f"Microphone test failed: {exc}",
        }


def test_speaker_sync(
    device_spec: str | int | None = None,
    *,
    freq_hz: float = 587.33,
    duration_s: float = 0.35,
) -> dict[str, Any]:
    """Play a gentle test chime directly on the chosen speaker without altering active mode."""
    try:
        catalog = list_audio_devices()
        dev = _find_explicit_device(device_spec, "output", catalog)
        if dev is None:
            if device_spec is not None and str(device_spec).strip():
                return {
                    "ok": False,
                    "device": str(device_spec),
                    "message": f"Speaker '{device_spec}' is not connected or inactive.",
                }
            dev = next((d for d in catalog if d.is_default_output and d.supports("output")), None)
        if dev is None:
            return {
                "ok": False,
                "device": "",
                "message": "No active speaker detected.",
            }
        sr = int(dev.default_samplerate or 48000)
        pcm1 = generate_tone_pcm16(freq_hz, duration_s * 0.55, sample_rate=sr, amplitude=0.22)
        pcm2 = generate_tone_pcm16(freq_hz * 1.5, duration_s * 0.65, sample_rate=sr, amplitude=0.2)
        mono = np.frombuffer(pcm1 + pcm2, dtype="<i2")
        ch = 2 if dev.max_output_channels >= 2 else 1
        data = np.column_stack([mono, mono]) if ch == 2 else mono
        sd.play(data, samplerate=sr, device=dev.index, blocking=True)
        return {
            "ok": True,
            "device": dev.name,
            "message": f"Played test chime on {dev.name}.",
        }
    except Exception as exc:
        return {
            "ok": False,
            "device": str(device_spec or ""),
            "message": f"Speaker test failed: {exc}",
        }


__all__ = [
    "BluetoothDeviceInfo",
    "ResolvedAudioRoute",
    "detect_bluetooth_earbuds",
    "filter_clean_endpoints",
    "is_clean_endpoint",
    "resolve_mode_devices",
    "resolve_system_fallback_specs",
    "test_microphone_sync",
    "test_speaker_sync",
]

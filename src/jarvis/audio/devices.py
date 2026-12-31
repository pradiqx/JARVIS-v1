"""Windows audio device discovery, smart fallback resolution, and rate negotiation."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

import sounddevice as sd

from jarvis.config.logging_setup import get_logger
from jarvis.core.event_bus import EventBus
from jarvis.core.events import SystemAlertEvent

logger = get_logger("jarvis.audio.devices")

StreamKind = Literal["input", "output"]
_PA_REINIT_LOCK = threading.Lock()


def reinitialize_portaudio() -> bool:
    """Re-initialize PortAudio so newly connected Bluetooth endpoints appear live.

    Callers MUST stop and close all active InputStream/OutputStream handles before
    calling this function.
    """
    with _PA_REINIT_LOCK:
        term = getattr(sd, "_terminate", None)
        init = getattr(sd, "_initialize", None)
        if not callable(term) or not callable(init):
            return False
        try:
            term()
            init()
            logger.info("portaudio_reinitialized")
            return True
        except Exception as exc:
            logger.warning("portaudio_reinit_failed", error=str(exc))
            return False


class AudioDeviceError(RuntimeError):
    """Raised when no usable audio input or output device can be opened."""


@dataclass(frozen=True)
class AudioDeviceInfo:
    """Normalized metadata for a PortAudio input/output endpoint."""

    index: int
    name: str
    hostapi: str
    max_input_channels: int
    max_output_channels: int
    default_samplerate: int
    is_default_input: bool
    is_default_output: bool

    def supports(self, kind: StreamKind) -> bool:
        """Return True when the endpoint exposes channels for the given direction."""
        return self.max_input_channels > 0 if kind == "input" else self.max_output_channels > 0


def _safe_default_indices() -> tuple[int, int]:
    defaults = sd.default.device
    try:
        in_idx = int(defaults[0]) if defaults[0] is not None else -1
    except (TypeError, ValueError, IndexError):
        in_idx = -1
    try:
        out_idx = int(defaults[1]) if defaults[1] is not None else -1
    except (TypeError, ValueError, IndexError):
        out_idx = -1
    return in_idx, out_idx


def list_audio_devices() -> list[AudioDeviceInfo]:
    """Enumerate all PortAudio input/output endpoints on the host."""
    raw_devices = sd.query_devices()
    raw_hostapis = sd.query_hostapis()
    default_in, default_out = _safe_default_indices()

    hostapi_names = {
        idx: str(api.get("name", f"API-{idx}")) for idx, api in enumerate(raw_hostapis)
    }

    devices: list[AudioDeviceInfo] = []
    for idx, dev in enumerate(raw_devices):
        hostapi_idx = int(dev.get("hostapi", 0))
        devices.append(
            AudioDeviceInfo(
                index=idx,
                name=str(dev.get("name", f"Device-{idx}")),
                hostapi=hostapi_names.get(hostapi_idx, f"API-{hostapi_idx}"),
                max_input_channels=int(dev.get("max_input_channels", 0)),
                max_output_channels=int(dev.get("max_output_channels", 0)),
                default_samplerate=round(float(dev.get("default_samplerate", 48000))),
                is_default_input=(idx == default_in),
                is_default_output=(idx == default_out),
            )
        )
    return devices


def _emit_fallback_alert(
    message: str,
    event_bus: EventBus | None,
    loop: asyncio.AbstractEventLoop | None,
) -> None:
    if event_bus is None:
        return
    alert = SystemAlertEvent(level="warning", message=message, source="audio.devices")
    if loop is not None:
        event_bus.publish_threadsafe(alert, loop)


def _hostapi_rank(hostapi: str) -> int:
    """Rank Windows host APIs so clean low-latency WASAPI wins and WDM-KS is avoided."""
    lower = hostapi.lower()
    if "wasapi" in lower:
        return 0
    if "directsound" in lower:
        return 1
    if "wdm-ks" in lower or "wdm_ks" in lower:
        return 99
    if "mme" in lower:
        return 2
    return 10


def _rank_match(device: AudioDeviceInfo, kind: StreamKind) -> tuple[int, int, int]:
    is_default = device.is_default_input if kind == "input" else device.is_default_output
    return (_hostapi_rank(device.hostapi), 0 if is_default else 1, device.index)


def _prefer_wasapi_default(
    default_dev: AudioDeviceInfo,
    candidates: list[AudioDeviceInfo],
    kind: StreamKind,
) -> AudioDeviceInfo:
    """Promote an MME/non-WASAPI OS default to its matching clean WASAPI endpoint."""
    if _hostapi_rank(default_dev.hostapi) == 0:
        return default_dev

    default_norm = " ".join(default_dev.name.lower().split())
    if not default_norm:
        return default_dev

    # Windows MME caps szPname at 31 chars (MAXPNAMELEN - 1), often mid-word or mid-paren.
    allow_prefix = len(default_dev.name) >= 30 or (
        "(" in default_norm and not default_norm.endswith(")")
    )

    wasapi_matches: list[tuple[tuple[int, int, int, int], AudioDeviceInfo]] = []
    for dev in candidates:
        if _hostapi_rank(dev.hostapi) != 0:
            continue
        cand_norm = " ".join(dev.name.lower().split())
        is_exact = cand_norm == default_norm
        if not is_exact and not (allow_prefix and cand_norm.startswith(default_norm)):
            continue
        is_default = dev.is_default_input if kind == "input" else dev.is_default_output
        rank = (
            0 if is_exact else 1,
            0 if is_default else 1,
            abs(len(cand_norm) - len(default_norm)),
            dev.index,
        )
        wasapi_matches.append((rank, dev))

    if not wasapi_matches:
        return default_dev

    wasapi_matches.sort(key=lambda item: item[0])
    promoted = wasapi_matches[0][1]
    if promoted.index != default_dev.index:
        logger.debug(
            "audio_default_promoted_to_wasapi",
            kind=kind,
            from_index=default_dev.index,
            from_hostapi=default_dev.hostapi,
            from_name=default_dev.name,
            to_index=promoted.index,
            to_name=promoted.name,
        )
    return promoted


def resolve_device(
    spec: str | int | None,
    kind: StreamKind,
    event_bus: EventBus | None = None,
    loop: asyncio.AbstractEventLoop | None = None,
    devices: list[AudioDeviceInfo] | None = None,
) -> tuple[AudioDeviceInfo, bool]:
    """Resolve an audio endpoint by index or substring, falling back to OS default."""
    catalog = devices if devices is not None else list_audio_devices()
    candidates = [d for d in catalog if d.supports(kind)]
    if not candidates:
        raise AudioDeviceError(f"No {kind} audio devices detected on this system.")

    fallback_first = next(
        (d for d in candidates if _hostapi_rank(d.hostapi) < 99),
        candidates[0],
    )
    default_dev = next(
        (d for d in candidates if (d.is_default_input if kind == "input" else d.is_default_output)),
        fallback_first,
    )

    if spec is None or (isinstance(spec, str) and not spec.strip()):
        return _prefer_wasapi_default(default_dev, candidates, kind), False

    if isinstance(spec, int) or (isinstance(spec, str) and spec.strip().isdigit()):
        target_idx = int(spec)
        for dev in candidates:
            if dev.index == target_idx:
                return dev, False
        msg = (
            f"Configured {kind} device index {target_idx} is unavailable; "
            f"falling back to '{default_dev.name}' (#{default_dev.index})."
        )
        logger.warning("audio_device_fallback", kind=kind, spec=spec, fallback=default_dev.name)
        _emit_fallback_alert(msg, event_bus, loop)
        return _prefer_wasapi_default(default_dev, candidates, kind), True

    needle = str(spec).strip().lower()
    matches = [d for d in candidates if needle in d.name.lower()]
    if matches:
        matches.sort(key=lambda d: _rank_match(d, kind))
        return matches[0], False

    msg = (
        f"Configured {kind} device '{spec}' not found; "
        f"falling back to '{default_dev.name}' (#{default_dev.index})."
    )
    logger.warning("audio_device_fallback", kind=kind, spec=spec, fallback=default_dev.name)
    _emit_fallback_alert(msg, event_bus, loop)
    return _prefer_wasapi_default(default_dev, candidates, kind), True


def negotiate_stream_format(
    device: AudioDeviceInfo,
    preferred_rate: int,
    kind: StreamKind,
    preferred_channels: int = 1,
    settings_checker: Callable[..., Any] | None = None,
) -> tuple[int, int]:
    """Select the lowest-overhead supported (sample_rate, channels) for a device."""
    checker = settings_checker or (
        sd.check_input_settings if kind == "input" else sd.check_output_settings
    )
    max_ch = device.max_input_channels if kind == "input" else device.max_output_channels

    channel_candidates: list[int] = []
    for ch in (preferred_channels, 1, 2):
        if 1 <= ch <= max_ch and ch not in channel_candidates:
            channel_candidates.append(ch)
    if not channel_candidates and max_ch > 0:
        channel_candidates.append(max_ch)

    rate_candidates: list[int] = []
    for rate in (preferred_rate, device.default_samplerate, 48000, 44100, 16000, 24000):
        if rate > 0 and rate not in rate_candidates:
            rate_candidates.append(rate)

    for channels in channel_candidates:
        for rate in rate_candidates:
            try:
                checker(
                    device=device.index,
                    samplerate=rate,
                    channels=channels,
                    dtype="int16",
                )
                return rate, channels
            except Exception as exc:
                logger.debug(
                    "audio_device_format_probe_failed",
                    device=device.name,
                    rate=rate,
                    channels=channels,
                    error=repr(exc),
                )
                continue

    return device.default_samplerate, max(1, min(preferred_channels, max_ch or 1))

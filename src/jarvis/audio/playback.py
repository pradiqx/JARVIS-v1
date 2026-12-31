"""Non-blocking 24 kHz mono PCM speaker playback with ring buffer and barge-in flush."""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import Callable
from typing import Any

import numpy as np
import sounddevice as sd

from jarvis.audio.devices import (
    AudioDeviceInfo,
    negotiate_stream_format,
    resolve_device,
)
from jarvis.audio.dsp import StreamingResampler
from jarvis.audio.pcm import bytes_to_int16, compute_rms
from jarvis.audio.ring_buffer import PCMByteRingBuffer
from jarvis.config.logging_setup import get_logger
from jarvis.config.settings import AudioConfig
from jarvis.core.event_bus import EventBus, Subscription
from jarvis.core.events import AudioLevelEvent, InterruptPlaybackEvent, SystemAlertEvent

logger = get_logger("jarvis.audio.playback")


class AudioPlayback:
    """Async speaker stream consuming 24 kHz 16-bit LE mono PCM chunks."""

    def __init__(
        self,
        config: AudioConfig,
        event_bus: EventBus | None = None,
        stream_factory: Callable[..., Any] | None = None,
        device_resolver: Callable[..., tuple[AudioDeviceInfo, bool]] | None = None,
        format_negotiator: Callable[..., tuple[int, int]] | None = None,
    ) -> None:
        self._config = config
        self._event_bus = event_bus
        self._stream_factory = stream_factory or sd.OutputStream
        self._device_resolver = device_resolver or resolve_device
        self._format_negotiator = format_negotiator or negotiate_stream_format

        self._loop: asyncio.AbstractEventLoop | None = None
        self._stream: Any = None
        self._device: AudioDeviceInfo | None = None
        self._target_rate = config.output_sample_rate
        self._hw_rate: int = config.output_sample_rate
        self._hw_channels: int = config.channels
        self._ring: PCMByteRingBuffer = self._build_ring_buffer(self._hw_rate)
        self._resampler: StreamingResampler = StreamingResampler(
            src_rate=self._target_rate,
            dst_rate=self._hw_rate,
        )

        self._running = False
        self._recovering = False
        self._recover_task: asyncio.Task[None] | None = None
        self._stream_gen: int = 0
        self._interrupt_sub: Subscription | None = None
        self._last_rms_emit = 0.0
        self._was_playing = False
        self._rms_interval = 1.0 / float(config.rms_emit_hz)
        self._drained_event: asyncio.Event | None = None
        self._active_spec: str | int | None = config.output_device
        self._on_recovery_failed: Callable[[str, BaseException], Any] | None = None
        self._underrun_count = 0
        self._underflow_count = 0

    def _build_ring_buffer(self, sample_rate: int) -> PCMByteRingBuffer:
        bytes_per_sec = sample_rate * 2
        capacity = max(4096, round(self._config.playback_buffer_seconds * bytes_per_sec))
        prebuffer = round((self._config.prebuffer_ms / 1000.0) * bytes_per_sec)
        fade_out = round((self._config.fade_out_ms / 1000.0) * bytes_per_sec)
        return PCMByteRingBuffer(
            capacity_bytes=capacity,
            prebuffer_bytes=prebuffer,
            fade_out_bytes=fade_out,
            sample_width_bytes=2,
        )

    @property
    def is_running(self) -> bool:
        """Return True while speaker playback stream is open."""
        return self._running

    @property
    def device(self) -> AudioDeviceInfo | None:
        """Currently resolved output device metadata."""
        return self._device

    @property
    def hardware_format(self) -> tuple[int, int]:
        """Negotiated hardware (sample_rate, channels)."""
        return self._hw_rate, self._hw_channels

    @property
    def ring_buffer(self) -> PCMByteRingBuffer:
        """Expose underlying ring buffer for diagnostics and testing."""
        return self._ring

    async def start(self) -> None:
        """Resolve the output device, subscribe to barge-in interrupts, and open stream."""
        if self._running:
            return
        self._loop = asyncio.get_running_loop()
        self._drained_event = asyncio.Event()
        self._drained_event.set()
        self._running = True
        if self._event_bus is not None and self._interrupt_sub is None:
            self._interrupt_sub = self._event_bus.subscribe(
                InterruptPlaybackEvent, self._handle_interrupt_event
            )
        self._open_stream(allow_default_fallback=True)

    def set_recovery_failed_callback(
        self, callback: Callable[[str, BaseException], Any] | None
    ) -> None:
        """Register callback invoked when stream recovery fails after disconnect."""
        self._on_recovery_failed = callback

    async def switch_device(
        self, spec: str | int | None, *, persist_to_config: bool = True
    ) -> AudioDeviceInfo | None:
        """Switch the active speaker device live (rolling back on open failure)."""
        prev_active = self._active_spec
        prev_cfg = self._config.output_device
        self._active_spec = spec
        if persist_to_config:
            self._config.output_device = spec
        if not self._running:
            return None
        self._close_stream()
        try:
            self._open_stream()
            return self._device
        except Exception:
            self._active_spec = prev_active
            if persist_to_config:
                self._config.output_device = prev_cfg
            with contextlib.suppress(Exception):
                self._open_stream()
            raise

    def _create_stream(self, **kwargs: Any) -> Any:
        if self._config.low_latency_streams:
            try:
                return self._stream_factory(**kwargs, latency="low")
            except TypeError:
                logger.debug("audio_playback_latency_kwarg_unsupported")
        return self._stream_factory(**kwargs)

    def _log_underrun(self, underruns: int, underflows: int) -> None:
        logger.debug(
            "audio_output_underrun",
            underrun_count=underruns,
            underflow_count=underflows,
        )

    def _open_resolved_device(self, device: AudioDeviceInfo) -> None:
        hw_rate, hw_channels = self._format_negotiator(
            device,
            self._target_rate,
            "output",
            preferred_channels=self._config.channels,
        )
        blocksize = (
            0
            if self._config.low_latency_streams
            else max(1, (hw_rate * self._config.chunk_ms) // 1000)
        )

        self._device = device
        self._hw_rate = hw_rate
        self._hw_channels = hw_channels
        self._ring = self._build_ring_buffer(hw_rate)
        self._resampler = StreamingResampler(
            src_rate=self._target_rate,
            dst_rate=hw_rate,
        )
        self._underrun_count = 0
        self._underflow_count = 0

        self._stream_gen += 1
        gen = self._stream_gen
        stream = self._create_stream(
            device=device.index,
            samplerate=hw_rate,
            channels=hw_channels,
            dtype="int16",
            blocksize=blocksize,
            callback=self._audio_callback,
            finished_callback=lambda g=gen: self._on_stream_finished(g),
        )
        try:
            stream.start()
        except Exception:
            with contextlib.suppress(Exception):
                stream.close()
            raise
        self._stream = stream
        raw_latency = getattr(stream, "latency", None)
        actual_latency_ms = (
            round(float(raw_latency) * 1000.0, 2)
            if isinstance(raw_latency, (int, float)) and not isinstance(raw_latency, bool)
            else None
        )
        logger.info(
            "audio_playback_started",
            device=device.name,
            device_index=device.index,
            hostapi=device.hostapi,
            hw_rate=hw_rate,
            hw_channels=hw_channels,
            source_rate=self._target_rate,
            blocksize=blocksize,
            actual_latency_ms=actual_latency_ms,
            low_latency=self._config.low_latency_streams,
        )

    def _open_stream(self, *, allow_default_fallback: bool = False) -> None:
        if self._loop is None:
            raise RuntimeError("AudioPlayback stream loop is not initialized.")
        device, _fell_back = self._device_resolver(
            self._active_spec,
            "output",
            event_bus=self._event_bus,
            loop=self._loop,
        )
        try:
            self._open_resolved_device(device)
        except Exception as exc:
            if not allow_default_fallback:
                raise
            try:
                default_dev, _ = self._device_resolver(
                    None,
                    "output",
                    event_bus=self._event_bus,
                    loop=self._loop,
                )
            except Exception:
                raise exc from None
            if default_dev.index == device.index:
                raise
            logger.warning(
                "audio_playback_open_fallback",
                failed_device=device.name,
                failed_index=device.index,
                fallback_device=default_dev.name,
                fallback_index=default_dev.index,
                error=str(exc),
            )
            self._open_resolved_device(default_dev)
            self._active_spec = None
            if self._event_bus is not None:
                self._event_bus.publish_threadsafe(
                    SystemAlertEvent(
                        level="warning",
                        message=(
                            f"Speaker '{device.name}' (#{device.index}) failed to open ({exc}); "
                            f"falling back to '{default_dev.name}' (#{default_dev.index})."
                        ),
                        source="audio.playback",
                    ),
                    self._loop,
                )

    def enqueue(self, pcm_24khz: bytes) -> int:
        """Resample 24 kHz mono PCM if needed and queue for playback."""
        if not pcm_24khz:
            return 0
        hw_pcm = self._resampler.process_bytes(pcm_24khz)
        if not hw_pcm:
            return 0
        written = self._ring.write(hw_pcm)
        if written > 0 and self._drained_event is not None:
            self._drained_event.clear()
        return written

    def mark_end_of_stream(self) -> None:
        """Signal end of current utterance so short tails below prebuffer_ms drain."""
        self._ring.mark_end_of_stream()

    def interrupt(self, reason: str = "barge_in") -> int:
        """Immediately flush queued audio with a 5 ms fade-out tail."""
        self._resampler.reset()
        discarded = self._ring.flush(soft=True)
        logger.debug("audio_playback_interrupted", reason=reason, discarded_bytes=discarded)
        return discarded

    def _handle_interrupt_event(self, event: InterruptPlaybackEvent) -> None:
        self.interrupt(reason=event.reason)

    async def drain(self) -> None:
        """Wait until all buffered audio finishes playing (wrap in asyncio.timeout if bounded)."""
        self.mark_end_of_stream()
        if self._ring.available_bytes > 0 and self._drained_event is not None:
            await self._drained_event.wait()
        # Allow one final hardware block to finish clocking out.
        await asyncio.sleep(max(0.02, self._config.chunk_ms / 1000.0))

    def _audio_callback(
        self,
        outdata: np.ndarray,
        frames: int,
        _time_info: Any,
        status: Any,
    ) -> None:
        underflowed = bool(status and getattr(status, "output_underflow", False))
        prev_underflows = self._underflow_count
        if underflowed:
            self._underflow_count = prev_underflows + 1

        needed_bytes = frames * 2
        chunk, underrun = self._ring.read(needed_bytes)
        prev_underruns = self._underrun_count
        if underrun:
            self._underrun_count = prev_underruns + 1

        should_log = (
            (underrun and (prev_underruns == 0 or self._underrun_count % 50 == 0))
            or (underflowed and (prev_underflows == 0 or self._underflow_count % 50 == 0))
        )
        if should_log and self._loop is not None and not self._loop.is_closed():
            with contextlib.suppress(RuntimeError):
                self._loop.call_soon_threadsafe(
                    self._log_underrun, self._underrun_count, self._underflow_count
                )
        if (
            self._ring.available_bytes == 0
            and self._drained_event is not None
            and self._loop is not None
            and not self._loop.is_closed()
            and not self._drained_event.is_set()
        ):
            self._loop.call_soon_threadsafe(self._drained_event.set)
        mono = bytes_to_int16(chunk)

        if outdata.ndim == 1:
            outdata[:] = mono
        elif outdata.shape[1] == 1:
            outdata[:, 0] = mono
        else:
            outdata[:] = mono[:, np.newaxis]

        if self._event_bus is not None and self._loop is not None and not self._loop.is_closed():
            rms = compute_rms(mono)
            now = time.monotonic()
            if rms > 0.0:
                self._was_playing = True
                if (now - self._last_rms_emit) >= self._rms_interval:
                    self._last_rms_emit = now
                    self._event_bus.publish_threadsafe(
                        AudioLevelEvent(rms=rms, direction="output", source="audio.playback"),
                        self._loop,
                    )
            elif self._was_playing:
                self._was_playing = False
                self._last_rms_emit = now
                self._event_bus.publish_threadsafe(
                    AudioLevelEvent(rms=0.0, direction="output", source="audio.playback"),
                    self._loop,
                )

    def _on_stream_finished(self, gen: int | None = None) -> None:
        if gen is not None and gen != self._stream_gen:
            return
        if not self._running or self._recovering or self._loop is None or self._loop.is_closed():
            return
        self._loop.call_soon_threadsafe(self._schedule_recovery, gen)

    def _schedule_recovery(self, gen: int | None = None) -> None:
        if gen is not None and gen != self._stream_gen:
            return
        if not self._running or self._recovering or self._loop is None:
            return
        self._recovering = True
        self._recover_task = self._loop.create_task(self._recover_stream())

    async def _recover_stream(self) -> None:
        try:
            if not self._running:
                return
            logger.warning("audio_playback_recovering", reason="stream_finished_unexpectedly")
            self._close_stream()
            await asyncio.sleep(0.25)
            if not self._running:
                return
            self._open_stream()
            if self._event_bus is not None and self._device is not None and self._running:
                await self._event_bus.publish(
                    SystemAlertEvent(
                        level="info",
                        message=f"Speaker stream recovered on '{self._device.name}'.",
                        source="audio.playback",
                    )
                )
        except Exception as exc:
            if not self._running or "not initialized" in str(exc).lower():
                logger.debug("audio_playback_recovery_skipped_teardown", error=str(exc))
                return
            logger.exception("audio_playback_recovery_failed")
            if self._on_recovery_failed is not None:
                with contextlib.suppress(Exception):
                    maybe_await = self._on_recovery_failed("output", exc)
                    if asyncio.iscoroutine(maybe_await):
                        await maybe_await
            if self._event_bus is not None:
                await self._event_bus.publish(
                    SystemAlertEvent(
                        level="error",
                        message=f"Speaker recovery failed: {exc}",
                        source="audio.playback",
                    )
                )
        finally:
            self._recovering = False

    def _close_stream(self) -> None:
        self._stream_gen += 1
        stream = self._stream
        self._stream = None
        if stream is not None:
            with contextlib.suppress(Exception):
                stream.stop()
            with contextlib.suppress(Exception):
                stream.close()

    async def stop(self) -> None:
        """Stop speaker output, detach EventBus handlers, and clear buffer."""
        self._running = False
        if self._interrupt_sub is not None:
            self._interrupt_sub.unsubscribe()
            self._interrupt_sub = None
        if self._recover_task is not None:
            self._recover_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._recover_task
            self._recover_task = None
        self._close_stream()
        self._resampler.reset()
        self._ring.flush(soft=False)
        if self._drained_event is not None:
            self._drained_event.set()
        logger.info("audio_playback_stopped")

    async def __aenter__(self) -> AudioPlayback:
        await self.start()
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self.stop()

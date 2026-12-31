"""Non-blocking 16 kHz mono PCM microphone capture with resampling and recovery."""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import AsyncIterator, Callable
from typing import Any

import numpy as np
import sounddevice as sd

from jarvis.audio.devices import (
    AudioDeviceInfo,
    negotiate_stream_format,
    resolve_device,
)
from jarvis.audio.dsp import DspConfig, MicPreprocessor, StreamingResampler
from jarvis.audio.pcm import bytes_to_int16, compute_rms, downmix_to_mono_int16
from jarvis.config.logging_setup import get_logger
from jarvis.config.settings import AudioConfig
from jarvis.core.event_bus import EventBus
from jarvis.core.events import AudioLevelEvent, SystemAlertEvent

logger = get_logger("jarvis.audio.capture")


def _is_hfp_device(device: AudioDeviceInfo) -> bool:
    name_low = device.name.lower()
    return "headset" in name_low or "hands-free" in name_low


class AudioCapture:
    """Async microphone stream capturing 16 kHz 16-bit LE mono PCM frames."""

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
        self._stream_factory = stream_factory or sd.InputStream
        self._device_resolver = device_resolver or resolve_device
        self._format_negotiator = format_negotiator or negotiate_stream_format

        self._loop: asyncio.AbstractEventLoop | None = None
        self._queue: asyncio.Queue[bytes] | None = None
        self._raw_queue: asyncio.Queue[tuple[bytes, int, int, int]] | None = None
        self._dsp_task: asyncio.Task[None] | None = None
        self._stream: Any = None
        self._device: AudioDeviceInfo | None = None
        self._hw_rate: int = config.input_sample_rate
        self._hw_channels: int = config.channels
        self._residual = bytearray()
        self._residual_offset = 0
        self._running = False
        self._recovering = False
        self._recover_task: asyncio.Task[None] | None = None
        self._stream_gen: int = 0
        self._last_rms_emit = 0.0
        self._dropped_frames = 0
        self._dropped_raw_chunks = 0
        self._overflow_count = 0
        self._last_logged_overflow = 0
        self._active_spec: str | int | None = config.input_device
        self._on_recovery_failed: Callable[[str, BaseException], Any] | None = None

        self._target_rate = config.input_sample_rate
        samples_per_frame = max(1, (self._target_rate * config.chunk_ms) // 1000)
        self._target_frame_bytes = samples_per_frame * 2
        self._rms_interval = 1.0 / float(config.rms_emit_hz)
        self._resampler = StreamingResampler(self._target_rate, self._target_rate)
        self._preprocessor = MicPreprocessor(
            sample_rate=self._target_rate,
            config=self._build_dsp_config(),
        )

    def _build_dsp_config(self, *, transparent: bool = False) -> DspConfig:
        return DspConfig(
            enabled=self._config.dsp_enabled,
            hpf_hz=self._config.dsp_hpf_hz,
            noise_gate_enabled=self._config.dsp_noise_gate,
            agc_enabled=self._config.dsp_agc_enabled,
            agc_target_rms=self._config.dsp_agc_target_rms,
            agc_max_gain_db=self._config.dsp_agc_max_gain_db,
            transparent=transparent,
        )

    @property
    def is_running(self) -> bool:
        """Return True while microphone capture is active."""
        return self._running

    @property
    def device(self) -> AudioDeviceInfo | None:
        """Currently resolved input device metadata."""
        return self._device

    @property
    def hardware_format(self) -> tuple[int, int]:
        """Negotiated hardware (sample_rate, channels)."""
        return self._hw_rate, self._hw_channels

    @property
    def dropped_frames(self) -> int:
        """Number of oldest captured frames dropped due to full async consumer queue."""
        return self._dropped_frames

    @property
    def dropped_raw_chunks(self) -> int:
        """Number of oldest raw callback chunks dropped due to full DSP queue."""
        return self._dropped_raw_chunks

    @property
    def overflow_count(self) -> int:
        """Number of PortAudio input overflow callbacks observed."""
        return self._overflow_count

    async def start(self) -> None:
        """Resolve the configured microphone, open the stream, and start capturing."""
        if self._running:
            return
        self._loop = asyncio.get_running_loop()
        if self._queue is None:
            self._queue = asyncio.Queue(maxsize=self._config.capture_queue_max_frames)
        if self._raw_queue is None:
            self._raw_queue = asyncio.Queue(maxsize=64)
        self._running = True
        try:
            self._open_stream(allow_default_fallback=True)
        except Exception:
            self._running = False
            raise
        if self._dsp_task is None or self._dsp_task.done():
            self._dsp_task = self._loop.create_task(self._dsp_worker_loop())

    def set_recovery_failed_callback(
        self, callback: Callable[[str, BaseException], Any] | None
    ) -> None:
        """Register callback invoked when stream recovery fails after disconnect."""
        self._on_recovery_failed = callback

    async def switch_device(
        self, spec: str | int | None, *, persist_to_config: bool = True
    ) -> AudioDeviceInfo | None:
        """Switch the active input microphone live (rolling back on open failure)."""
        prev_active = self._active_spec
        prev_cfg = self._config.input_device
        self._active_spec = spec
        if persist_to_config:
            self._config.input_device = spec
        if not self._running:
            return None
        self._close_stream()
        try:
            self._open_stream()
            return self._device
        except Exception:
            self._active_spec = prev_active
            if persist_to_config:
                self._config.input_device = prev_cfg
            with contextlib.suppress(Exception):
                self._open_stream()
            raise

    def _create_stream(self, **kwargs: Any) -> Any:
        if self._config.low_latency_streams:
            try:
                return self._stream_factory(**kwargs, latency="low")
            except TypeError:
                logger.debug("audio_capture_latency_kwarg_unsupported")
        return self._stream_factory(**kwargs)

    def _drain_raw_queue_nowait(self) -> int:
        if self._raw_queue is None:
            return 0
        drained = 0
        while True:
            try:
                self._raw_queue.get_nowait()
                drained += 1
            except asyncio.QueueEmpty:
                break
        return drained

    def _open_resolved_device(self, device: AudioDeviceInfo) -> None:
        hw_rate, hw_channels = self._format_negotiator(
            device,
            self._target_rate,
            "input",
            preferred_channels=self._config.channels,
        )
        blocksize = (
            0
            if self._config.low_latency_streams
            else max(1, (hw_rate * self._config.chunk_ms) // 1000)
        )
        is_hfp = _is_hfp_device(device)
        dsp_profile = (
            "disabled"
            if not self._config.dsp_enabled
            else ("hfp_transparent" if is_hfp else "full")
        )

        self._device = device
        self._hw_rate = hw_rate
        self._hw_channels = hw_channels
        self._residual.clear()
        self._residual_offset = 0
        self._drain_raw_queue_nowait()
        self._resampler = StreamingResampler(hw_rate, self._target_rate)
        self._preprocessor = MicPreprocessor(
            sample_rate=self._target_rate,
            config=self._build_dsp_config(transparent=is_hfp),
        )
        self._last_logged_overflow = self._overflow_count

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
            "audio_capture_started",
            device=device.name,
            device_index=device.index,
            hostapi=device.hostapi,
            hw_rate=hw_rate,
            hw_channels=hw_channels,
            target_rate=self._target_rate,
            blocksize=blocksize,
            actual_latency_ms=actual_latency_ms,
            low_latency=self._config.low_latency_streams,
            dsp_enabled=self._config.dsp_enabled,
            dsp_profile=dsp_profile,
        )

    def _open_stream(self, *, allow_default_fallback: bool = False) -> None:
        if self._loop is None:
            raise RuntimeError("AudioCapture stream loop is not initialized.")
        device, _fell_back = self._device_resolver(
            self._active_spec,
            "input",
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
                    "input",
                    event_bus=self._event_bus,
                    loop=self._loop,
                )
            except Exception:
                raise exc from None
            if default_dev.index == device.index:
                raise
            logger.warning(
                "audio_capture_open_fallback",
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
                            f"Microphone '{device.name}' (#{device.index}) failed to open ({exc}); "
                            f"falling back to '{default_dev.name}' (#{default_dev.index})."
                        ),
                        source="audio.capture",
                    ),
                    self._loop,
                )

    def _enqueue_frame(self, frame: bytes) -> None:
        if self._queue is None or not self._running:
            return
        if self._queue.full():
            with contextlib.suppress(asyncio.QueueEmpty):
                self._queue.get_nowait()
                self._dropped_frames += 1
        with contextlib.suppress(asyncio.QueueFull):
            self._queue.put_nowait(frame)

    def _enqueue_raw_chunk(
        self, raw: bytes, hw_rate: int, hw_channels: int, gen: int
    ) -> None:
        if self._raw_queue is None or not self._running or gen != self._stream_gen:
            return
        if self._raw_queue.full():
            with contextlib.suppress(asyncio.QueueEmpty):
                self._raw_queue.get_nowait()
                self._dropped_raw_chunks += 1
        with contextlib.suppress(asyncio.QueueFull):
            self._raw_queue.put_nowait((raw, hw_rate, hw_channels, gen))

    def _process_raw_chunk(
        self, raw: bytes, _hw_rate: int, hw_channels: int, gen: int
    ) -> None:
        if not self._running or gen != self._stream_gen or not raw or self._loop is None:
            return
        if self._overflow_count != self._last_logged_overflow:
            delta = self._overflow_count - self._last_logged_overflow
            self._last_logged_overflow = self._overflow_count
            logger.debug("audio_input_overflow", count=self._overflow_count, delta=delta)

        mono = downmix_to_mono_int16(bytes_to_int16(raw), hw_channels)
        if mono.size == 0:
            return
        resampled = self._resampler.process_int16(mono)
        if resampled.size == 0:
            return
        processed = self._preprocessor.process(resampled)
        if processed.size == 0:
            return

        self._residual.extend(processed.astype("<i2", copy=False).tobytes())
        frame_bytes = self._target_frame_bytes
        while len(self._residual) - self._residual_offset >= frame_bytes:
            start = self._residual_offset
            end = start + frame_bytes
            chunk = bytes(self._residual[start:end])
            self._residual_offset = end
            self._enqueue_frame(chunk)

        if self._residual_offset >= len(self._residual):
            self._residual.clear()
            self._residual_offset = 0
        elif self._residual_offset > frame_bytes * 4:
            del self._residual[: self._residual_offset]
            self._residual_offset = 0

        now = time.monotonic()
        if (
            self._event_bus is not None
            and not self._loop.is_closed()
            and (now - self._last_rms_emit) >= self._rms_interval
        ):
            self._last_rms_emit = now
            rms = compute_rms(processed)
            self._event_bus.publish_threadsafe(
                AudioLevelEvent(rms=rms, direction="input", source="audio.capture"),
                self._loop,
            )

    async def _dsp_worker_loop(self) -> None:
        if self._raw_queue is None:
            return
        while self._running:
            raw, hw_rate, hw_channels, gen = await self._raw_queue.get()
            self._process_raw_chunk(raw, hw_rate, hw_channels, gen)

    def flush_dsp_sync(self) -> int:
        """Synchronously process all queued raw callback chunks (useful in unit tests)."""
        if self._raw_queue is None:
            return 0
        processed_chunks = 0
        while True:
            try:
                raw, hw_rate, hw_channels, gen = self._raw_queue.get_nowait()
            except asyncio.QueueEmpty:
                break
            self._process_raw_chunk(raw, hw_rate, hw_channels, gen)
            processed_chunks += 1
        return processed_chunks

    def _audio_callback(
        self,
        indata: np.ndarray,
        _frames: int,
        _time_info: Any,
        status: Any,
    ) -> None:
        if not self._running or self._loop is None:
            return
        if status and getattr(status, "input_overflow", False):
            self._overflow_count += 1
        if indata.size == 0:
            return
        raw = indata.tobytes()
        hw_rate = self._hw_rate
        hw_channels = self._hw_channels
        gen = self._stream_gen
        if not self._loop.is_closed():
            with contextlib.suppress(RuntimeError):
                self._loop.call_soon_threadsafe(
                    self._enqueue_raw_chunk, raw, hw_rate, hw_channels, gen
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
            logger.warning("audio_capture_recovering", reason="stream_finished_unexpectedly")
            self._close_stream()
            await asyncio.sleep(0.25)
            if not self._running:
                return
            self._open_stream()
            if self._event_bus is not None and self._device is not None and self._running:
                await self._event_bus.publish(
                    SystemAlertEvent(
                        level="info",
                        message=f"Microphone stream recovered on '{self._device.name}'.",
                        source="audio.capture",
                    )
                )
        except Exception as exc:
            if not self._running or "not initialized" in str(exc).lower():
                logger.debug("audio_capture_recovery_skipped_teardown", error=str(exc))
                return
            logger.exception("audio_capture_recovery_failed")
            if self._on_recovery_failed is not None:
                with contextlib.suppress(Exception):
                    maybe_await = self._on_recovery_failed("input", exc)
                    if asyncio.iscoroutine(maybe_await):
                        await maybe_await
            if self._event_bus is not None:
                await self._event_bus.publish(
                    SystemAlertEvent(
                        level="error",
                        message=f"Microphone recovery failed: {exc}",
                        source="audio.capture",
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

    async def read_frame(self) -> bytes | None:
        """Read one 16 kHz mono 20 ms PCM frame (wrap in asyncio.timeout if bounded)."""
        if self._queue is None:
            return None
        return await self._queue.get()

    async def frames(self) -> AsyncIterator[bytes]:
        """Yield 16 kHz mono PCM frames until stopped."""
        while self._running:
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(0.1):
                    frame = await self.read_frame()
                    if frame is not None:
                        yield frame

    async def stop(self) -> None:
        """Stop microphone capture and clean up stream resources."""
        self._running = False
        if self._dsp_task is not None:
            self._dsp_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._dsp_task
            self._dsp_task = None
        if self._recover_task is not None:
            self._recover_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._recover_task
            self._recover_task = None
        self._close_stream()
        self._drain_raw_queue_nowait()
        self._residual.clear()
        self._residual_offset = 0
        self._resampler.reset()
        self._preprocessor.reset()
        logger.info("audio_capture_stopped")

    async def __aenter__(self) -> AudioCapture:
        await self.start()
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self.stop()

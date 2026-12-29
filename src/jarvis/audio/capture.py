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
from jarvis.audio.pcm import compute_rms, downmix_to_mono_int16, resample_pcm16
from jarvis.config.logging_setup import get_logger
from jarvis.config.settings import AudioConfig
from jarvis.core.event_bus import EventBus
from jarvis.core.events import AudioLevelEvent, SystemAlertEvent

logger = get_logger("jarvis.audio.capture")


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
        self._stream: Any = None
        self._device: AudioDeviceInfo | None = None
        self._hw_rate: int = config.input_sample_rate
        self._hw_channels: int = config.channels
        self._residual = bytearray()
        self._running = False
        self._recovering = False
        self._recover_task: asyncio.Task[None] | None = None
        self._last_rms_emit = 0.0
        self._dropped_frames = 0

        self._target_rate = config.input_sample_rate
        samples_per_frame = max(1, (self._target_rate * config.chunk_ms) // 1000)
        self._target_frame_bytes = samples_per_frame * 2
        self._rms_interval = 1.0 / float(config.rms_emit_hz)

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

    async def start(self) -> None:
        """Resolve the configured microphone, open the stream, and start capturing."""
        if self._running:
            return
        self._loop = asyncio.get_running_loop()
        if self._queue is None:
            self._queue = asyncio.Queue(maxsize=self._config.capture_queue_max_frames)
        self._running = True
        self._open_stream()

    async def switch_device(self, spec: str | int | None) -> AudioDeviceInfo | None:
        """Switch the active input microphone live (rolling back on open failure)."""
        prev_spec = self._config.input_device
        self._config.input_device = spec
        if not self._running:
            return None
        self._close_stream()
        try:
            self._open_stream()
            return self._device
        except Exception:
            self._config.input_device = prev_spec
            with contextlib.suppress(Exception):
                self._open_stream()
            raise

    def _open_stream(self) -> None:
        if self._loop is None:
            raise RuntimeError("AudioCapture stream loop is not initialized.")
        device, _fell_back = self._device_resolver(
            self._config.input_device,
            "input",
            event_bus=self._event_bus,
            loop=self._loop,
        )
        hw_rate, hw_channels = self._format_negotiator(
            device,
            self._target_rate,
            "input",
            preferred_channels=self._config.channels,
        )
        blocksize = max(1, (hw_rate * self._config.chunk_ms) // 1000)

        self._device = device
        self._hw_rate = hw_rate
        self._hw_channels = hw_channels
        self._residual.clear()

        stream = self._stream_factory(
            device=device.index,
            samplerate=hw_rate,
            channels=hw_channels,
            dtype="int16",
            blocksize=blocksize,
            callback=self._audio_callback,
            finished_callback=self._on_stream_finished,
        )
        stream.start()
        self._stream = stream
        logger.info(
            "audio_capture_started",
            device=device.name,
            device_index=device.index,
            hw_rate=hw_rate,
            hw_channels=hw_channels,
            target_rate=self._target_rate,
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
            logger.debug("audio_input_overflow", status=str(status))

        mono = downmix_to_mono_int16(indata, self._hw_channels)
        if mono.size == 0:
            return
        pcm_16k = resample_pcm16(
            mono.astype("<i2", copy=False).tobytes(),
            src_rate=self._hw_rate,
            dst_rate=self._target_rate,
            channels=1,
        )
        self._residual.extend(pcm_16k)

        while len(self._residual) >= self._target_frame_bytes:
            chunk = bytes(self._residual[: self._target_frame_bytes])
            del self._residual[: self._target_frame_bytes]
            if not self._loop.is_closed():
                self._loop.call_soon_threadsafe(self._enqueue_frame, chunk)

        now = time.monotonic()
        if self._event_bus is not None and (now - self._last_rms_emit) >= self._rms_interval:
            self._last_rms_emit = now
            rms = compute_rms(mono)
            self._event_bus.publish_threadsafe(
                AudioLevelEvent(rms=rms, direction="input", source="audio.capture"),
                self._loop,
            )

    def _on_stream_finished(self) -> None:
        if not self._running or self._recovering or self._loop is None or self._loop.is_closed():
            return
        self._loop.call_soon_threadsafe(self._schedule_recovery)

    def _schedule_recovery(self) -> None:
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
        if self._recover_task is not None:
            self._recover_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._recover_task
            self._recover_task = None
        self._close_stream()
        self._residual.clear()
        logger.info("audio_capture_stopped")

    async def __aenter__(self) -> AudioCapture:
        await self.start()
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self.stop()

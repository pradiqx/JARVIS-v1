"""Gemini 4 Live WebSocket client built on google-genai v1beta."""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import Callable
from contextlib import AsyncExitStack
from typing import Any, Literal

from google import genai
from google.genai import types

from jarvis.brain.base import (
    AudioChunkCallback,
    DisconnectCallback,
    GoAwayCallback,
    ResumptionCallback,
    SessionEngine,
    ToolCallCallback,
    ToolCallPayload,
    ToolResultPayload,
    TurnMetrics,
    TurnMetricsCallback,
)
from jarvis.config.logging_setup import get_logger
from jarvis.config.settings import JarvisSettings
from jarvis.core.event_bus import EventBus
from jarvis.core.events import InterruptPlaybackEvent, SystemAlertEvent, TranscriptEvent
from jarvis.core.grounding import (
    TurnToolOutcome,
    grounding_temperature,
    verify_reply_against_tools,
)
from jarvis.core.tanglish import StreamingTanglishBuffer, tamil_to_tanglish

logger = get_logger("jarvis.brain.gemini_live")

ClientFactory = Callable[[str, str], Any]

_CONFIGURABLE_HARM_CATEGORIES = (
    types.HarmCategory.HARM_CATEGORY_HARASSMENT,
    types.HarmCategory.HARM_CATEGORY_HATE_SPEECH,
    types.HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT,
    types.HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT,
    types.HarmCategory.HARM_CATEGORY_CIVIC_INTEGRITY,
)


def build_gemini_safety_settings(mode: str) -> list[types.SafetySetting] | None:
    """Build Gemini SafetySetting list for generate_content endpoints (not Live WS setup)."""
    cleaned = str(mode or "default").strip().lower()
    if cleaned == "default":
        return None
    if cleaned == "relaxed":
        threshold = types.HarmBlockThreshold.BLOCK_ONLY_HIGH
    else:
        threshold = types.HarmBlockThreshold.OFF
    return [
        types.SafetySetting(category=category, threshold=threshold)
        for category in _CONFIGURABLE_HARM_CATEGORIES
    ]


_build_gemini_safety_settings = build_gemini_safety_settings


def _default_client_factory(api_key: str, api_version: str) -> genai.Client:
    return genai.Client(api_key=api_key, http_options={"api_version": api_version})


def _normalize_interaction_status(raw_status: Any) -> str | None:
    if raw_status is None:
        return None
    val = getattr(raw_status, "value", raw_status)
    text = str(val).split(".")[-1].strip().upper()
    return text or None


class GeminiLiveEngine(SessionEngine):
    """Bidirectional audio/text client for gemini-4-live over WebSockets (v1beta)."""

    def __init__(
        self,
        settings: JarvisSettings,
        event_bus: EventBus | None = None,
        client_factory: ClientFactory | None = None,
    ) -> None:
        self._settings = settings
        self._brain_cfg = settings.brain
        self._event_bus = event_bus
        self._client_factory = client_factory or _default_client_factory

        self._client: Any = None
        self._exit_stack: AsyncExitStack | None = None
        self._session: Any = None
        self._receive_task: asyncio.Task[None] | None = None
        self._tool_tasks: set[asyncio.Task[None]] = set()
        self._connected = False
        self._audio_callback: AudioChunkCallback | None = None
        self._metrics_callback: TurnMetricsCallback | None = None
        self._tool_call_callback: ToolCallCallback | None = None
        self._resumption_callback: ResumptionCallback | None = None
        self._go_away_callback: GoAwayCallback | None = None
        self._disconnect_callback: DisconnectCallback | None = None
        self._send_lock = asyncio.Lock()

        # Per-turn transcript, barge-in epoch & TTFA tracking
        self._turn_index = 0
        self._audio_epoch = 0
        self._suppressed_epoch = -1
        self._turn_start_ts: float | None = None
        self._first_audio_ts: float | None = None
        self._user_chunks: list[str] = []
        self._user_tl_buf = StreamingTanglishBuffer()
        self._user_lang: str | None = None
        self._jarvis_chunks: list[str] = []
        self._jarvis_tl_buf = StreamingTanglishBuffer()
        self._jarvis_lang: str | None = None
        self._last_interaction_status: str | None = None
        self._prompt_tokens: int | None = None
        self._response_tokens: int | None = None
        self._total_tokens: int | None = None
        self._turn_tool_outcomes = TurnToolOutcome()

    @property
    def is_connected(self) -> bool:
        """Return True while the Live API WebSocket session is active."""
        return self._connected and self._session is not None

    def set_audio_callback(self, callback: AudioChunkCallback | None) -> None:
        """Register callback receiving 24 kHz 16-bit LE mono PCM output bytes."""
        self._audio_callback = callback

    def set_turn_metrics_callback(self, callback: TurnMetricsCallback | None) -> None:
        """Register callback invoked when a conversational turn finishes."""
        self._metrics_callback = callback

    def set_tool_call_callback(self, callback: ToolCallCallback | None) -> None:
        """Register callback invoked when Gemini Live requests function calls."""
        self._tool_call_callback = callback

    def set_session_resumption_callback(self, callback: ResumptionCallback | None) -> None:
        """Register callback invoked when a resumption handle arrives."""
        self._resumption_callback = callback

    def set_go_away_callback(self, callback: GoAwayCallback | None) -> None:
        """Register callback invoked when server sends GoAway."""
        self._go_away_callback = callback

    def set_disconnect_callback(self, callback: DisconnectCallback | None) -> None:
        """Register callback invoked when remote session closes unexpectedly."""
        self._disconnect_callback = callback

    def _build_live_config(
        self,
        system_instruction: str,
        tools: list[Any] | None = None,
        resume_handle: str | None = None,
    ) -> types.LiveConnectConfig:
        config_kwargs: dict[str, Any] = {
            "response_modalities": [types.Modality.AUDIO],
            "temperature": grounding_temperature(self._brain_cfg.grounding_mode),
            "system_instruction": types.Content(
                parts=[types.Part(text=system_instruction)],
            ),
            "input_audio_transcription": types.AudioTranscriptionConfig(),
            "output_audio_transcription": types.AudioTranscriptionConfig(),
        }
        if self._brain_cfg.voice_name:
            speech_kwargs: dict[str, Any] = {
                "voice_config": types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(
                        voice_name=self._brain_cfg.voice_name
                    )
                )
            }
            if self._brain_cfg.voice_language_code:
                speech_kwargs["language_code"] = self._brain_cfg.voice_language_code
            config_kwargs["speech_config"] = types.SpeechConfig(**speech_kwargs)
        if self._brain_cfg.thinking_level != "minimal":
            config_kwargs["thinking_config"] = types.ThinkingConfig(
                thinking_level=self._brain_cfg.thinking_level.upper()
            )
        if tools:
            config_kwargs["tools"] = tools
        config_kwargs["context_window_compression"] = types.ContextWindowCompressionConfig(
            trigger_tokens=80000,
            sliding_window=types.SlidingWindow(target_tokens=40000),
        )
        config_kwargs["session_resumption"] = types.SessionResumptionConfig(
            handle=resume_handle,
        )
        res_map = {
            "low": types.MediaResolution.MEDIA_RESOLUTION_LOW,
            "medium": types.MediaResolution.MEDIA_RESOLUTION_MEDIUM,
            "high": types.MediaResolution.MEDIA_RESOLUTION_HIGH,
        }
        if self._brain_cfg.enable_affective_dialog:
            config_kwargs["enable_affective_dialog"] = True
        if self._brain_cfg.enable_proactive_audio and hasattr(types, "ProactivityConfig"):
            config_kwargs["proactivity"] = types.ProactivityConfig(proactive_audio=True)
        res_value = res_map.get(self._settings.vision.media_resolution)
        if res_value is not None:
            config_kwargs["media_resolution"] = res_value
        # BidiGenerateContentSetup on Gemini Live WebSockets (v1beta) rejects `safetySettings`
        # with close code 1007; `gemini_safety_mode` applies to generate_content calls instead.
        return types.LiveConnectConfig(**config_kwargs)

    async def connect(
        self,
        system_instruction: str,
        tools: list[Any] | None = None,
        resume_handle: str | None = None,
    ) -> None:
        """Open a v1beta WebSocket session to gemini-4-live."""
        if self.is_connected:
            return
        if not self._settings.has_gemini_api_key or self._settings.gemini_api_key is None:
            raise RuntimeError("GEMINI_API_KEY is missing. Set it in your environment or .env.")

        api_key = self._settings.gemini_api_key.get_secret_value().strip()
        self._client = self._client_factory(api_key, self._brain_cfg.api_version)
        live_config = self._build_live_config(
            system_instruction=system_instruction,
            tools=tools,
            resume_handle=resume_handle,
        )

        self._reset_turn_state()
        stack = AsyncExitStack()
        try:
            session = await stack.enter_async_context(
                self._client.aio.live.connect(model=self._brain_cfg.model, config=live_config)
            )
        except Exception:
            await stack.aclose()
            raise

        self._exit_stack = stack
        self._session = session
        self._connected = True
        self._receive_task = asyncio.create_task(self._receive_loop())
        logger.info(
            "gemini_live_connected",
            model=self._brain_cfg.model,
            api_version=self._brain_cfg.api_version,
            thinking_level=self._brain_cfg.thinking_level,
        )

    async def send_audio(self, pcm_16khz: bytes) -> None:
        """Stream a 16 kHz mono 16-bit LE PCM audio chunk to Gemini Live."""
        if not self.is_connected or not pcm_16khz:
            return
        async with self._send_lock:
            if not self.is_connected:
                return
            await self._session.send_realtime_input(
                audio=types.Blob(data=pcm_16khz, mime_type="audio/pcm;rate=16000")
            )

    async def send_video_frame(self, jpeg_bytes: bytes) -> None:
        """Stream a JPEG frame over send_realtime_input(video=...)."""
        if not self.is_connected or not jpeg_bytes:
            return
        async with self._send_lock:
            if not self.is_connected:
                return
            await self._session.send_realtime_input(
                video=types.Blob(data=jpeg_bytes, mime_type="image/jpeg")
            )

    async def send_text(self, text: str) -> None:
        """Send a text turn to Gemini Live and mark TTFA start timestamp."""
        clean = text.strip()
        if not clean:
            return
        await self.send_system_cue(clean)
        await self._emit_transcript(speaker="user", text=clean, is_final=True)

    async def send_system_cue(self, text: str) -> None:
        """Inject a system notification cue without attributing it as user speech."""
        clean = text.strip()
        if not clean:
            return
        if not self.is_connected:
            raise RuntimeError("Cannot send cue while GeminiLiveEngine is disconnected.")
        async with self._send_lock:
            self._audio_epoch += 1
            self._turn_start_ts = time.monotonic()
            self._first_audio_ts = None
            await self._session.send_realtime_input(text=clean)

    async def send_audio_end(self) -> None:
        """Flush buffered audio stream to force end-of-speech turn evaluation."""
        if not self.is_connected:
            return
        async with self._send_lock:
            if not self.is_connected:
                return
            self._audio_epoch += 1
            self._turn_start_ts = time.monotonic()
            self._first_audio_ts = None
            await self._session.send_realtime_input(audio_stream_end=True)

    async def send_tool_responses(self, responses: list[ToolResultPayload]) -> None:
        """Send tool execution results back to Gemini Live."""
        if not self.is_connected or not responses:
            return
        for r in responses:
            self._turn_tool_outcomes.record(r.name, r.response)
        fn_responses = [
            types.FunctionResponse(id=r.call_id, name=r.name, response=r.response)
            for r in responses
        ]
        async with self._send_lock:
            if not self.is_connected:
                return
            await self._session.send_tool_response(function_responses=fn_responses)

    async def update_context(
        self,
        system_instruction: str | None = None,
        tools: list[Any] | None = None,
    ) -> None:
        """Update system instruction and/or tools dynamically without reconnecting."""
        if not self.is_connected:
            raise RuntimeError("Cannot update context while GeminiLiveEngine is disconnected.")
        kwargs: dict[str, Any] = {}
        if system_instruction is not None:
            kwargs["system_instruction"] = types.Content(
                parts=[types.Part(text=system_instruction)]
            )
        if tools is not None:
            kwargs["tools"] = tools
        if not kwargs:
            return
        async with self._send_lock:
            await self._session.send_context_update(**kwargs)
        logger.info(
            "gemini_live_context_updated",
            has_instruction=system_instruction is not None,
            has_tools=tools is not None,
        )

    async def cancel_active_turn(self) -> None:
        """Suppress remaining audio from the active turn and flush playback."""
        self._suppressed_epoch = self._audio_epoch
        await self._emit_event(
            InterruptPlaybackEvent(reason="manual_stop", source="brain.gemini_live")
        )
        await self._commit_turn(interrupted=True)

    async def disconnect(self) -> None:
        """Close the WebSocket session and stop the receive loop cleanly."""
        self._connected = False
        for tool_task in list(self._tool_tasks):
            tool_task.cancel()
        if self._tool_tasks:
            await asyncio.gather(*list(self._tool_tasks), return_exceptions=True)
            self._tool_tasks.clear()

        task = self._receive_task
        self._receive_task = None
        if task is not None and task is not asyncio.current_task():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

        stack = self._exit_stack
        self._exit_stack = None
        self._session = None
        if stack is not None:
            with contextlib.suppress(Exception):
                await stack.aclose()
        logger.info("gemini_live_disconnected")

    def _reset_turn_state(self) -> None:
        self._audio_epoch = 0
        self._suppressed_epoch = -1
        self._turn_start_ts = None
        self._first_audio_ts = None
        self._user_chunks.clear()
        self._user_tl_buf.reset()
        self._user_lang = None
        self._jarvis_chunks.clear()
        self._jarvis_tl_buf.reset()
        self._jarvis_lang = None
        self._last_interaction_status = None
        self._prompt_tokens = None
        self._response_tokens = None
        self._total_tokens = None
        self._turn_tool_outcomes.reset()

    async def _emit_event(self, event: Any) -> None:
        if self._event_bus is not None:
            await self._event_bus.publish(event)

    async def _emit_transcript(
        self,
        speaker: str,
        text: str,
        is_final: bool,
        language: str | None = None,
        verification: Literal["", "verified", "unverified", "action_failed"] = "",
    ) -> None:
        safe_text = tamil_to_tanglish(text)
        if not safe_text:
            return
        await self._emit_event(
            TranscriptEvent(
                speaker=speaker,  # type: ignore[arg-type]
                text=safe_text,
                language=language,
                is_final=is_final,
                verification=verification,
                source="brain.gemini_live",
            )
        )

    async def _finalize_user_buffer(self) -> str:
        if not self._user_chunks:
            self._user_tl_buf.reset()
            return ""
        full_user = tamil_to_tanglish("".join(self._user_chunks).strip())
        lang = self._user_lang
        self._user_chunks.clear()
        self._user_tl_buf.reset()
        self._user_lang = None
        if full_user:
            await self._emit_transcript(
                speaker="user",
                text=full_user,
                is_final=True,
                language=lang,
            )
        return full_user

    async def _commit_turn(self, interrupted: bool = False) -> None:
        user_text = await self._finalize_user_buffer()
        jarvis_text = tamil_to_tanglish("".join(self._jarvis_chunks).strip())
        lang = self._jarvis_lang
        self._jarvis_chunks.clear()
        self._jarvis_tl_buf.reset()
        self._jarvis_lang = None

        if jarvis_text:
            verdict = verify_reply_against_tools(jarvis_text, self._turn_tool_outcomes)
            await self._emit_transcript(
                speaker="jarvis",
                text=jarvis_text,
                is_final=True,
                language=lang,
                verification=verdict.status,
            )
            if verdict.contradiction and verdict.correction_note:
                logger.warning(
                    "grounding_contradiction_detected",
                    status=verdict.status,
                    note=verdict.correction_note,
                )
                await self._emit_event(
                    SystemAlertEvent(
                        level="warning",
                        message=verdict.correction_note,
                        source="brain.grounding",
                    )
                )

        ttfa_ms: float | None = None
        if self._turn_start_ts is not None and self._first_audio_ts is not None:
            ttfa_ms = round((self._first_audio_ts - self._turn_start_ts) * 1000.0, 1)

        if user_text or jarvis_text or ttfa_ms is not None or interrupted:
            self._turn_index += 1
            metrics = TurnMetrics(
                turn_index=self._turn_index,
                ttfa_ms=ttfa_ms,
                user_transcript=user_text,
                jarvis_transcript=jarvis_text,
                interrupted=interrupted,
                language=lang,
                interaction_status=self._last_interaction_status,
                prompt_tokens=self._prompt_tokens,
                response_tokens=self._response_tokens,
                total_tokens=self._total_tokens,
            )
            logger.info(
                "gemini_live_turn_completed",
                turn_index=metrics.turn_index,
                ttfa_ms=metrics.ttfa_ms,
                interrupted=metrics.interrupted,
                interaction_status=metrics.interaction_status,
                total_tokens=metrics.total_tokens,
            )
            if self._metrics_callback is not None:
                self._metrics_callback(metrics)

        self._turn_start_ts = None
        self._first_audio_ts = None
        self._last_interaction_status = None
        self._prompt_tokens = None
        self._response_tokens = None
        self._total_tokens = None
        self._turn_tool_outcomes.reset()

    def _is_turn_suppressed(self) -> bool:
        return self._audio_epoch <= self._suppressed_epoch

    async def _run_tool_callback(self, awaitable: Any) -> None:
        try:
            await awaitable
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("gemini_live_tool_callback_failed")

    async def _process_server_message(self, message: Any) -> None:
        resumption_update = getattr(message, "session_resumption_update", None)
        if resumption_update is not None:
            new_handle = getattr(resumption_update, "new_handle", None)
            resumable = bool(getattr(resumption_update, "resumable", False))
            if new_handle and self._resumption_callback is not None:
                self._resumption_callback(str(new_handle), resumable)

        go_away = getattr(message, "go_away", None)
        if go_away is not None:
            time_left = getattr(go_away, "time_left", None)
            if self._go_away_callback is not None:
                self._go_away_callback(str(time_left) if time_left is not None else None)
            await self._emit_event(
                SystemAlertEvent(
                    level="warning",
                    message=f"Gemini Live GoAway received (time_left={time_left}).",
                    source="brain.gemini_live",
                )
            )

        tool_call = getattr(message, "tool_call", None)
        if tool_call is not None and getattr(tool_call, "function_calls", None):
            calls = [
                ToolCallPayload(
                    call_id=str(getattr(fc, "id", "") or ""),
                    name=str(getattr(fc, "name", "") or ""),
                    args=dict(getattr(fc, "args", None) or {}),
                )
                for fc in tool_call.function_calls
            ]
            if calls and self._tool_call_callback is not None:
                outcome = self._tool_call_callback(calls)
                if asyncio.iscoroutine(outcome) or hasattr(outcome, "__await__"):
                    tool_task = asyncio.create_task(self._run_tool_callback(outcome))
                    self._tool_tasks.add(tool_task)
                    tool_task.add_done_callback(self._tool_tasks.discard)

        usage_meta = getattr(message, "usage_metadata", None)
        if usage_meta is not None:
            p_cnt = getattr(usage_meta, "prompt_token_count", None)
            r_cnt = getattr(usage_meta, "response_token_count", None)
            if r_cnt is None:
                r_cnt = getattr(usage_meta, "candidates_token_count", None)
            t_cnt = getattr(usage_meta, "total_token_count", None)
            if p_cnt is not None:
                self._prompt_tokens = int(p_cnt)
            if r_cnt is not None:
                self._response_tokens = int(r_cnt)
            if t_cnt is not None:
                self._total_tokens = int(t_cnt)
            elif p_cnt is not None or r_cnt is not None:
                self._total_tokens = int(p_cnt or 0) + int(r_cnt or 0)

        content = getattr(message, "server_content", None)
        if content is None:
            return

        status = _normalize_interaction_status(getattr(content, "interaction_status", None))
        if status is not None:
            self._last_interaction_status = status

        input_tr = getattr(content, "input_transcription", None)
        if input_tr is not None:
            in_text = getattr(input_tr, "text", None)
            in_lang = getattr(input_tr, "language_code", None)
            if in_lang:
                self._user_lang = in_lang
            if in_text:
                if self._is_turn_suppressed() or not self._user_chunks:
                    self._audio_epoch += 1
                self._turn_start_ts = time.monotonic()
                self._first_audio_ts = None
                self._user_chunks.append(in_text)
                emitted_in = self._user_tl_buf.feed(in_text)
                if emitted_in:
                    await self._emit_transcript(
                        speaker="user",
                        text=emitted_in,
                        is_final=False,
                        language=self._user_lang,
                    )
            if getattr(input_tr, "finished", False):
                await self._finalize_user_buffer()

        if getattr(content, "interrupted", False) is True:
            self._suppressed_epoch = self._audio_epoch
            await self._emit_event(
                InterruptPlaybackEvent(reason="barge_in", source="brain.gemini_live")
            )
            await self._commit_turn(interrupted=True)
            return

        if not self._is_turn_suppressed():
            model_turn = getattr(content, "model_turn", None)
            if model_turn is not None and getattr(model_turn, "parts", None):
                await self._finalize_user_buffer()
                for part in model_turn.parts:
                    inline = getattr(part, "inline_data", None)
                    if inline is not None and getattr(inline, "data", None):
                        if self._first_audio_ts is None and self._turn_start_ts is not None:
                            self._first_audio_ts = time.monotonic()
                        if self._audio_callback is not None:
                            self._audio_callback(inline.data)

            output_tr = getattr(content, "output_transcription", None)
            if output_tr is not None:
                await self._finalize_user_buffer()
                out_text = getattr(output_tr, "text", None)
                out_lang = getattr(output_tr, "language_code", None)
                if out_lang:
                    self._jarvis_lang = out_lang
                if out_text:
                    self._jarvis_chunks.append(out_text)
                    emitted_out = self._jarvis_tl_buf.feed(out_text)
                    if emitted_out:
                        await self._emit_transcript(
                            speaker="jarvis",
                            text=emitted_out,
                            is_final=False,
                            language=self._jarvis_lang,
                        )

        turn_complete = getattr(content, "turn_complete", False) is True
        if self._is_turn_suppressed():
            if turn_complete or status == "IDLE":
                self._audio_epoch += 1
                self._user_chunks.clear()
                self._user_tl_buf.reset()
                self._jarvis_chunks.clear()
                self._jarvis_tl_buf.reset()
                self._turn_start_ts = None
                self._first_audio_ts = None
                self._last_interaction_status = None
            return

        is_reasoning_mode = self._brain_cfg.thinking_level != "minimal"
        if is_reasoning_mode:
            should_commit = status == "IDLE" or (turn_complete and status is None)
        else:
            should_commit = turn_complete

        if should_commit:
            await self._commit_turn(interrupted=False)

    async def _receive_loop(self) -> None:
        try:
            while self._connected and self._session is not None:
                received_any = False
                async for message in self._session.receive():
                    received_any = True
                    if not self._connected:
                        break
                    await self._process_server_message(message)
                if not received_any:
                    # Guard against spinning if an empty iterator exits immediately.
                    await asyncio.sleep(0.01)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if self._connected:
                logger.warning("gemini_live_stream_closed", error=str(exc))
                self._connected = False
                await self._emit_event(
                    SystemAlertEvent(
                        level="warning",
                        message=f"Gemini Live session closed: {exc}",
                        source="brain.gemini_live",
                    )
                )
                if self._disconnect_callback is not None:
                    outcome = self._disconnect_callback(str(exc))
                    if asyncio.iscoroutine(outcome) or hasattr(outcome, "__await__"):
                        await outcome

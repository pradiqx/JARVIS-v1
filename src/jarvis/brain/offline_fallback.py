"""Local offline fallback brain: Ollama streaming/VLM + Kokoro/WinRT/SAPI5/Whisper."""

from __future__ import annotations

import asyncio
import base64
import inspect
import io
import json
import time
from collections.abc import Callable
from typing import Any, Protocol

import httpx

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
from jarvis.brain.offline_tts import (
    KOKORO_MODEL_FILENAME,
    KOKORO_VOICES_FILENAME,
    AutoLocalTTSBackend,
    KokoroOnnxTTSBackend,
    LocalTTSBackend,
    PersistentWinRtTTSWorker,
    WindowsSapiTTSBackend,
    _clean_tts_text,
    _decode_sapi_tts_output,
    _NullTTSBackend,
    pcm16_to_wav_bytes,
    pop_complete_sentences,
    select_sapi_voice,
)
from jarvis.config.logging_setup import get_logger
from jarvis.config.settings import JarvisSettings
from jarvis.core.event_bus import EventBus
from jarvis.core.events import InterruptPlaybackEvent, SystemAlertEvent, TranscriptEvent
from jarvis.core.grounding import (
    TurnToolOutcome,
    build_retry_correction_prompt,
    grounding_temperature,
    verify_reply_against_tools,
)
from jarvis.core.tanglish import tamil_to_tanglish

logger = get_logger("jarvis.brain.offline_fallback")

_PCM_24K_CHUNK_BYTES = 960  # 20 ms at 24 kHz mono 16-bit LE
_MAX_AUDIO_UTT_BYTES = 16000 * 2 * 30  # 30 seconds max 16 kHz mono 16-bit LE

HttpClientFactory = Callable[[float], httpx.AsyncClient]


def _default_http_factory(timeout: float) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=min(5.0, timeout)))


class LocalSTTBackend(Protocol):
    """Protocol for offline 16 kHz mono 16-bit LE PCM speech-to-text."""

    async def transcribe(self, pcm_16khz: bytes) -> str:
        """Transcribe an utterance of 16 kHz mono 16-bit LE PCM into text."""


class WindowsSapiSTTBackend:
    """Zero-dependency offline STT using Windows System.Speech.Recognition."""

    def __init__(self, *, timeout_seconds: float = 12.0) -> None:
        self._timeout_seconds = timeout_seconds

    def _transcribe_sync(self, pcm_16khz: bytes) -> str:
        import os
        import subprocess
        import sys

        from jarvis.config.settings import resolve_powershell_executable

        if sys.platform != "win32" or len(pcm_16khz) < 3200:
            return ""
        wav_bytes = pcm16_to_wav_bytes(pcm_16khz, sample_rate=16000, channels=1)
        wav_b64 = base64.b64encode(wav_bytes).decode("ascii")
        ps_script = (
            "Add-Type -AssemblyName System.Speech; "
            "$bytes = [System.Convert]::FromBase64String($env:JARVIS_STT_WAV_B64); "
            "$ms = New-Object System.IO.MemoryStream(, $bytes); "
            "$rec = New-Object System.Speech.Recognition.SpeechRecognitionEngine; "
            "$rec.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar)); "
            "$rec.SetInputToWaveStream($ms); "
            "$res = $rec.Recognize(); "
            "$rec.Dispose(); "
            "$ms.Dispose(); "
            "if ($res -ne $null) { $res.Text }"
        )
        env = dict(os.environ)
        env["JARVIS_STT_WAV_B64"] = wav_b64
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run(  # noqa: S603 - resolved PowerShell executable with shell=False
            [
                resolve_powershell_executable(),
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                ps_script,
            ],
            capture_output=True,
            text=True,
            timeout=self._timeout_seconds,
            env=env,
            creationflags=creationflags,
            check=False,
            shell=False,
        )
        if proc.returncode != 0:
            return ""
        return proc.stdout.strip()

    async def transcribe(self, pcm_16khz: bytes) -> str:
        return await asyncio.to_thread(self._transcribe_sync, pcm_16khz)


class AutoLocalSTTBackend:
    """Selects optional faster-whisper if installed/allowed, else Windows SAPI5 SR."""

    def __init__(self, settings: JarvisSettings) -> None:
        self._settings = settings
        self._whisper_model: Any = None
        self._whisper_unavailable = False
        self._sapi_stt = WindowsSapiSTTBackend()

    def _try_load_whisper(self) -> Any | None:
        if self._whisper_unavailable:
            return None
        if self._whisper_model is not None:
            return self._whisper_model
        try:
            from faster_whisper import WhisperModel  # type: ignore[import-not-found]

            cache_dir = self._settings.cache_path / "whisper"
            cache_dir.mkdir(parents=True, exist_ok=True)
            self._whisper_model = WhisperModel(
                self._settings.offline.whisper_model_size,
                device="cpu",
                compute_type="int8",
                download_root=str(cache_dir),
            )
            return self._whisper_model
        except Exception as exc:
            self._whisper_unavailable = True
            logger.info("faster_whisper_unavailable_using_sapi5", reason=str(exc))
            return None

    def _transcribe_whisper_sync(self, pcm_16khz: bytes) -> str:
        model = self._try_load_whisper()
        if model is None:
            return ""
        wav_bytes = pcm16_to_wav_bytes(pcm_16khz, sample_rate=16000, channels=1)
        segments, _info = model.transcribe(io.BytesIO(wav_bytes), beam_size=1)
        return " ".join(getattr(seg, "text", "").strip() for seg in segments).strip()

    async def transcribe(self, pcm_16khz: bytes) -> str:
        mode = self._settings.offline.stt_backend
        if mode == "none" or len(pcm_16khz) < 3200:
            return ""
        if mode in {"auto", "faster_whisper"}:
            text = await asyncio.to_thread(self._transcribe_whisper_sync, pcm_16khz)
            if text:
                return text
            if mode == "faster_whisper" and self._whisper_unavailable:
                return await self._sapi_stt.transcribe(pcm_16khz)
            if not self._whisper_unavailable:
                return ""
        return await self._sapi_stt.transcribe(pcm_16khz)


async def list_local_ollama_models(
    base_url: str,
    *,
    http_client_factory: HttpClientFactory | None = None,
) -> list[str]:
    """Query local Ollama `/api/tags` endpoint for installed model names cleanly."""
    factory = http_client_factory or _default_http_factory
    url = f"{base_url.rstrip('/')}/api/tags"
    try:
        async with factory(2.0) as client:
            resp = await client.get(url)
            if resp.status_code >= 400:
                return []
            payload = resp.json()
        models = payload.get("models") if isinstance(payload, dict) else []
        if not isinstance(models, list):
            return []
        return [
            str(m.get("name") or "").strip()
            for m in models
            if isinstance(m, dict) and str(m.get("name") or "").strip()
        ]
    except Exception:
        return []


def _normalize_ollama_tools(tools: list[Any] | None) -> list[dict[str, Any]]:
    if not tools:
        return []
    normalized: list[dict[str, Any]] = []
    for item in tools:
        if isinstance(item, dict) and item.get("type") == "function":
            normalized.append(item)
            continue
        decls = getattr(item, "function_declarations", None)
        if decls:
            for decl in decls:
                name = getattr(decl, "name", None)
                if not name:
                    continue
                schema = getattr(decl, "parameters_json_schema", None) or {
                    "type": "object",
                    "properties": {},
                }
                normalized.append(
                    {
                        "type": "function",
                        "function": {
                            "name": str(name),
                            "description": str(getattr(decl, "description", "") or ""),
                            "parameters": dict(schema),
                        },
                    }
                )
    return normalized


def _parse_ollama_tool_calls(raw_calls: Any, turn_index: int) -> list[ToolCallPayload]:
    if not isinstance(raw_calls, list):
        return []
    parsed: list[ToolCallPayload] = []
    for idx, call in enumerate(raw_calls):
        if not isinstance(call, dict):
            continue
        fn = call.get("function")
        if not isinstance(fn, dict):
            continue
        name = str(fn.get("name") or "").strip()
        if not name:
            continue
        raw_args = fn.get("arguments", {})
        if isinstance(raw_args, str):
            try:
                raw_args = json.loads(raw_args) if raw_args.strip() else {}
            except Exception:
                raw_args = {}
        args_dict = dict(raw_args) if isinstance(raw_args, dict) else {}
        call_id = str(call.get("id") or f"offline_{turn_index}_{idx}")
        parsed.append(ToolCallPayload(call_id=call_id, name=name, args=args_dict))
    return parsed


class OfflineFallbackEngine(SessionEngine):
    """SessionEngine powered by local Ollama (streaming + VLM) + Kokoro/WinRT/Whisper."""

    def __init__(
        self,
        settings: JarvisSettings,
        event_bus: EventBus | None = None,
        *,
        stt_backend: LocalSTTBackend | None = None,
        tts_backend: LocalTTSBackend | None = None,
        http_client_factory: HttpClientFactory | None = None,
    ) -> None:
        self._settings = settings
        self._offline_cfg = settings.offline
        self._event_bus = event_bus
        self._stt: LocalSTTBackend = stt_backend or AutoLocalSTTBackend(settings)
        if tts_backend is not None:
            self._tts: LocalTTSBackend = tts_backend
        elif self._offline_cfg.tts_backend == "none":
            self._tts = _NullTTSBackend()
        else:
            self._tts = AutoLocalTTSBackend(settings)
        self._http_factory = http_client_factory or _default_http_factory

        self._connected = False
        self._system_instruction = ""
        self._ollama_tools: list[dict[str, Any]] = []
        self._history: list[dict[str, Any]] = []
        self._audio_buffer = bytearray()
        self._latest_video_frame: bytes | None = None

        self._audio_callback: AudioChunkCallback | None = None
        self._metrics_callback: TurnMetricsCallback | None = None
        self._tool_call_callback: ToolCallCallback | None = None
        self._resumption_callback: ResumptionCallback | None = None
        self._go_away_callback: GoAwayCallback | None = None
        self._disconnect_callback: DisconnectCallback | None = None

        self._turn_lock = asyncio.Lock()
        self._turn_index = 0
        self._audio_epoch = 0
        self._suppressed_epoch = -1
        self._pending_tool_future: asyncio.Future[list[ToolResultPayload]] | None = None
        self._active_tasks: set[asyncio.Task[Any]] = set()

    @property
    def is_connected(self) -> bool:
        """Return True while the local offline engine session is active."""
        return self._connected

    def set_audio_callback(self, callback: AudioChunkCallback | None) -> None:
        self._audio_callback = callback

    def set_turn_metrics_callback(self, callback: TurnMetricsCallback | None) -> None:
        self._metrics_callback = callback

    def set_tool_call_callback(self, callback: ToolCallCallback | None) -> None:
        self._tool_call_callback = callback

    def set_session_resumption_callback(self, callback: ResumptionCallback | None) -> None:
        self._resumption_callback = callback

    def set_go_away_callback(self, callback: GoAwayCallback | None) -> None:
        self._go_away_callback = callback

    def set_disconnect_callback(self, callback: DisconnectCallback | None) -> None:
        self._disconnect_callback = callback

    async def connect(
        self,
        system_instruction: str,
        tools: list[Any] | None = None,
        resume_handle: str | None = None,
    ) -> None:
        self._system_instruction = system_instruction
        self._ollama_tools = _normalize_ollama_tools(tools)
        self._history.clear()
        self._audio_buffer.clear()
        self._latest_video_frame = None
        self._audio_epoch = 0
        self._suppressed_epoch = -1
        self._connected = True
        logger.info(
            "offline_engine_connected",
            model=self._offline_cfg.ollama_model,
            vision_model=self._offline_cfg.ollama_vision_model,
            tts_backend=self._offline_cfg.tts_backend,
            tools=len(self._ollama_tools),
        )

    async def send_audio(self, pcm_16khz: bytes) -> None:
        if not self._connected or not pcm_16khz:
            return
        if len(self._audio_buffer) < _MAX_AUDIO_UTT_BYTES:
            remaining = _MAX_AUDIO_UTT_BYTES - len(self._audio_buffer)
            self._audio_buffer.extend(pcm_16khz[:remaining])

    async def send_video_frame(self, jpeg_bytes: bytes) -> None:
        """Retain latest JPEG frame for local VLM turns when ollama_vision_model is set."""
        if self._connected and jpeg_bytes:
            self._latest_video_frame = bytes(jpeg_bytes)

    async def send_text(self, text: str) -> None:
        clean = text.strip()
        if not clean or not self._connected:
            return
        await self._emit_event(
            TranscriptEvent(
                speaker="user",
                text=tamil_to_tanglish(clean),
                is_final=True,
                source="brain.offline",
            )
        )
        self._schedule_turn(clean)

    async def send_system_cue(self, text: str) -> None:
        clean = text.strip()
        if not clean or not self._connected:
            return
        self._schedule_turn(clean)

    async def send_audio_end(self) -> None:
        if not self._connected or not self._audio_buffer:
            return
        pcm_bytes = bytes(self._audio_buffer)
        self._audio_buffer.clear()
        if len(pcm_bytes) < 3200:
            return
        try:
            transcript = (await self._stt.transcribe(pcm_bytes)).strip()
        except Exception as exc:
            logger.warning("offline_stt_failed", error=str(exc))
            return
        if not transcript:
            return
        tl_transcript = tamil_to_tanglish(transcript)
        await self._emit_event(
            TranscriptEvent(
                speaker="user",
                text=tl_transcript,
                is_final=True,
                source="brain.offline_stt",
            )
        )
        self._schedule_turn(tl_transcript)

    async def send_tool_responses(self, responses: list[ToolResultPayload]) -> None:
        fut = self._pending_tool_future
        if fut is not None and not fut.done():
            fut.set_result(list(responses))

    async def update_context(
        self,
        system_instruction: str | None = None,
        tools: list[Any] | None = None,
    ) -> None:
        if system_instruction is not None:
            self._system_instruction = system_instruction
        if tools is not None:
            self._ollama_tools = _normalize_ollama_tools(tools)

    async def cancel_active_turn(self) -> None:
        self._suppressed_epoch = self._audio_epoch
        await self._emit_event(InterruptPlaybackEvent(reason="manual_stop", source="brain.offline"))
        fut = self._pending_tool_future
        if fut is not None and not fut.done():
            fut.cancel()

    async def disconnect(self) -> None:
        self._connected = False
        self._suppressed_epoch = self._audio_epoch
        self._audio_buffer.clear()
        self._latest_video_frame = None
        fut = self._pending_tool_future
        self._pending_tool_future = None
        if fut is not None and not fut.done():
            fut.cancel()
        tasks = list(self._active_tasks)
        self._active_tasks.clear()
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        close_fn = getattr(self._tts, "close", None)
        if callable(close_fn):
            close_fn()
        logger.info("offline_engine_disconnected")

    def _schedule_turn(self, prompt_text: str) -> None:
        task = asyncio.create_task(self._run_turn(prompt_text))
        self._active_tasks.add(task)
        task.add_done_callback(self._active_tasks.discard)

    async def _speak_sentence(self, text: str, epoch: int, turn_start: float) -> float | None:
        if not text.strip() or not self._connected or self._suppressed_epoch == epoch:
            return None
        try:
            pcm_24k = await self._tts.synthesize(text)
        except Exception as exc:
            logger.warning("offline_tts_failed", error=str(exc))
            return None
        if pcm_24k and self._connected and self._suppressed_epoch != epoch:
            ttfa_ms = (time.monotonic() - turn_start) * 1000.0
            self._stream_pcm_chunks(pcm_24k, epoch)
            return ttfa_ms
        return None

    async def _run_turn(self, prompt_text: str) -> None:
        import time

        async with self._turn_lock:
            if not self._connected:
                return
            self._audio_epoch += 1
            epoch = self._audio_epoch
            self._turn_index += 1
            turn_idx = self._turn_index
            turn_start = time.monotonic()

            user_msg: dict[str, Any] = {"role": "user", "content": prompt_text}
            vlm_model = self._offline_cfg.ollama_vision_model.strip()
            if self._latest_video_frame and vlm_model:
                user_msg["images"] = [base64.b64encode(self._latest_video_frame).decode("ascii")]
                self._latest_video_frame = None
            self._history.append(user_msg)

            reply_text = ""
            spoke_during_stream = False
            stream_ttfa_ms: float | None = None
            token_counts: dict[str, int | None] = {}
            outcomes = TurnToolOutcome()
            try:
                reply_text, spoke_during_stream, stream_ttfa_ms, token_counts = (
                    await self._chat_with_tools_loop(turn_idx, epoch, turn_start, outcomes)
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                detail = str(exc).strip() or type(exc).__name__
                err_msg = f"Offline Ollama unavailable ({self._offline_cfg.ollama_model}): {detail}"
                logger.warning("offline_ollama_error", error=detail)
                await self._emit_event(
                    SystemAlertEvent(level="error", message=err_msg, source="brain.offline")
                )
                reply_text = (
                    "Sorry Sir, I am in offline mode and cannot reach the local Ollama service "
                    f"({self._offline_cfg.ollama_model})."
                )

            self._trim_history()
            if not self._connected or self._suppressed_epoch == epoch:
                return

            verdict = verify_reply_against_tools(reply_text, outcomes)
            if (
                verdict.contradiction
                and self._settings.brain.grounding_mode == "strict"
                and self._connected
                and self._suppressed_epoch != epoch
            ):
                # One grounded retry on contradiction before surfacing warning/correction.
                retry_note = build_retry_correction_prompt(verdict)
                self._history.append({"role": "system", "content": retry_note})
                try:
                    retry_msg = await self._post_ollama_chat(include_tools=False)
                    retry_text = str((retry_msg or {}).get("content") or "").strip()
                    if retry_text:
                        reply_text = retry_text
                        spoke_during_stream = False
                        if self._history and self._history[-2].get("role") == "assistant":
                            self._history[-2]["content"] = tamil_to_tanglish(reply_text)
                        else:
                            self._history.append(
                                {"role": "assistant", "content": tamil_to_tanglish(reply_text)}
                            )
                        verdict = verify_reply_against_tools(reply_text, outcomes)
                except Exception as exc:
                    logger.debug("offline_grounding_retry_failed", error=str(exc))
                finally:
                    # Drop transient correction system prompt from persisted conversation history.
                    self._history = [
                        m for m in self._history if m.get("content") != retry_note
                    ]

            display_reply = tamil_to_tanglish(reply_text)
            if verdict.contradiction and verdict.correction_note:
                display_reply = (
                    f"{display_reply}\n\n[{verdict.correction_note}]"
                    if display_reply
                    else verdict.correction_note
                )
                await self._emit_event(
                    SystemAlertEvent(
                        level="warning",
                        message=verdict.correction_note,
                        source="brain.grounding",
                    )
                )

            if display_reply:
                await self._emit_event(
                    TranscriptEvent(
                        speaker="jarvis",
                        text=display_reply,
                        is_final=True,
                        verification=verdict.status,
                        source="brain.offline",
                    )
                )

            ttfa_ms = stream_ttfa_ms
            if reply_text and not spoke_during_stream:
                # Preserve raw Tamil Unicode for offline TTS voice routing (Microsoft Valluvar).
                ttfa_ms = await self._speak_sentence(reply_text, epoch, turn_start)

            if self._metrics_callback is not None and self._connected:
                self._metrics_callback(
                    TurnMetrics(
                        turn_index=turn_idx,
                        ttfa_ms=ttfa_ms,
                        user_transcript=tamil_to_tanglish(prompt_text),
                        jarvis_transcript=display_reply,
                        interrupted=(self._suppressed_epoch == epoch),
                        prompt_tokens=token_counts.get("prompt"),
                        response_tokens=token_counts.get("response"),
                        total_tokens=token_counts.get("total"),
                    )
                )

    async def _chat_with_tools_loop(
        self,
        turn_idx: int,
        epoch: int,
        turn_start: float,
        outcomes: TurnToolOutcome | None = None,
    ) -> tuple[str, bool, float | None, dict[str, int | None]]:
        max_rounds = max(1, int(self._offline_cfg.max_tool_rounds))
        allow_tools = bool(self._ollama_tools)
        usage: dict[str, int | None] = {}

        for _ in range(max_rounds):
            if not self._connected or self._suppressed_epoch == epoch:
                return "", False, None, usage
            if allow_tools:
                msg = await self._post_ollama_chat(include_tools=True)
                if msg is None:
                    allow_tools = False
                    text, spoken, ttfa, usage = await self._stream_ollama_reply(epoch, turn_start)
                    if text:
                        self._history.append(
                            {"role": "assistant", "content": tamil_to_tanglish(text)}
                        )
                    return text, spoken, ttfa, usage

                tool_calls = _parse_ollama_tool_calls(msg.get("tool_calls"), turn_idx)
                content = str(msg.get("content") or "").strip()
                if not tool_calls or self._tool_call_callback is None:
                    if content:
                        self._history.append(
                            {"role": "assistant", "content": tamil_to_tanglish(content)}
                        )
                    return content, False, None, usage

                self._history.append(
                    {
                        "role": "assistant",
                        "content": tamil_to_tanglish(content),
                        "tool_calls": msg.get("tool_calls"),
                    }
                )
                responses = await self._dispatch_tool_calls(tool_calls)
                for res in responses:
                    if outcomes is not None:
                        outcomes.record(res.name, res.response)
                    self._history.append(
                        {
                            "role": "tool",
                            "tool_name": res.name,
                            "content": json.dumps(res.response, ensure_ascii=False),
                        }
                    )
            else:
                text, spoken, ttfa, usage = await self._stream_ollama_reply(epoch, turn_start)
                if text:
                    self._history.append({"role": "assistant", "content": tamil_to_tanglish(text)})
                return text, spoken, ttfa, usage

        final_text, spoken, ttfa, usage = await self._stream_ollama_reply(epoch, turn_start)
        if final_text:
            self._history.append({"role": "assistant", "content": tamil_to_tanglish(final_text)})
        return final_text, spoken, ttfa, usage

    def _build_ollama_messages_and_model(self) -> tuple[list[dict[str, Any]], str]:
        messages: list[dict[str, Any]] = []
        if self._system_instruction.strip():
            messages.append({"role": "system", "content": self._system_instruction})
        has_images = False
        for m in self._history:
            msg_copy = dict(m)
            if "images" in msg_copy:
                has_images = True
            messages.append(msg_copy)
        vlm = self._offline_cfg.ollama_vision_model.strip()
        model = vlm if (has_images and vlm) else self._offline_cfg.ollama_model
        return messages, model

    async def _post_ollama_chat(self, *, include_tools: bool) -> dict[str, Any] | None:
        base_url = self._offline_cfg.ollama_base_url.rstrip("/")
        timeout = float(self._offline_cfg.request_timeout_seconds)
        messages, model = self._build_ollama_messages_and_model()

        body: dict[str, Any] = {
            "model": model,
            "stream": False,
            "keep_alive": "10m",
            "options": {"temperature": grounding_temperature(self._settings.brain.grounding_mode)},
            "messages": messages,
        }
        if include_tools and self._ollama_tools:
            body["tools"] = self._ollama_tools

        async with self._http_factory(timeout) as client:
            resp = await client.post(f"{base_url}/api/chat", json=body)
            if resp.status_code == 400 and include_tools:
                logger.info("ollama_model_rejected_tools_retrying_plain")
                return None
            resp.raise_for_status()
            payload = resp.json()
        msg = payload.get("message")
        return msg if isinstance(msg, dict) else {}

    async def _stream_ollama_reply(
        self, epoch: int, turn_start: float
    ) -> tuple[str, bool, float | None, dict[str, int | None]]:
        if not self._offline_cfg.stream_sentences:
            msg = await self._post_ollama_chat(include_tools=False)
            return str((msg or {}).get("content") or "").strip(), False, None, {}

        base_url = self._offline_cfg.ollama_base_url.rstrip("/")
        timeout = float(self._offline_cfg.request_timeout_seconds)
        messages, model = self._build_ollama_messages_and_model()
        body: dict[str, Any] = {
            "model": model,
            "stream": True,
            "keep_alive": "10m",
            "options": {"temperature": grounding_temperature(self._settings.brain.grounding_mode)},
            "messages": messages,
        }

        full_parts: list[str] = []
        pending_buf = ""
        first_ttfa: float | None = None
        spoke_any = False
        usage: dict[str, int | None] = {}

        async with (
            self._http_factory(timeout) as client,
            client.stream("POST", f"{base_url}/api/chat", json=body) as resp,
        ):
            resp.raise_for_status()
            async for raw_line in resp.aiter_lines():
                if not self._connected or self._suppressed_epoch == epoch:
                    break
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    chunk_obj = json.loads(line)
                except json.JSONDecodeError as exc:
                    logger.debug("offline_stream_bad_json", error=str(exc))
                    continue
                if not isinstance(chunk_obj, dict):
                    continue
                msg_obj = chunk_obj.get("message")
                delta = str(msg_obj.get("content") or "") if isinstance(msg_obj, dict) else ""
                if delta:
                    full_parts.append(delta)
                    pending_buf += delta
                    sentences, pending_buf = pop_complete_sentences(pending_buf, flush=False)
                    for sentence in sentences:
                        ttfa = await self._speak_sentence(sentence, epoch, turn_start)
                        if ttfa is not None:
                            spoke_any = True
                            if first_ttfa is None:
                                first_ttfa = ttfa
                if chunk_obj.get("done"):
                    p_cnt = chunk_obj.get("prompt_eval_count")
                    r_cnt = chunk_obj.get("eval_count")
                    if p_cnt is not None or r_cnt is not None:
                        usage = {
                            "prompt": int(p_cnt or 0),
                            "response": int(r_cnt or 0),
                            "total": int(p_cnt or 0) + int(r_cnt or 0),
                        }

        tail_sentences, _ = pop_complete_sentences(pending_buf, flush=True)
        for sentence in tail_sentences:
            ttfa = await self._speak_sentence(sentence, epoch, turn_start)
            if ttfa is not None:
                spoke_any = True
                if first_ttfa is None:
                    first_ttfa = ttfa

        return "".join(full_parts).strip(), spoke_any, first_ttfa, usage

    async def _dispatch_tool_calls(self, calls: list[ToolCallPayload]) -> list[ToolResultPayload]:
        if self._tool_call_callback is None:
            raise RuntimeError("Tool call callback is not configured.")
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[list[ToolResultPayload]] = loop.create_future()
        self._pending_tool_future = fut
        try:
            cb_res = self._tool_call_callback(calls)
            if inspect.isawaitable(cb_res):
                await cb_res
            if fut.done():
                return fut.result()
            async with asyncio.timeout(
                float(self._settings.security.confirmation_timeout_seconds) + 35.0
            ):
                return await fut
        except (TimeoutError, asyncio.CancelledError):
            return [
                ToolResultPayload(
                    call_id=c.call_id,
                    name=c.name,
                    response={"error": "Offline tool execution timed out or cancelled."},
                )
                for c in calls
            ]
        finally:
            if self._pending_tool_future is fut:
                self._pending_tool_future = None

    def _stream_pcm_chunks(self, pcm_24k: bytes, epoch: int) -> None:
        if self._audio_callback is None:
            return
        for offset in range(0, len(pcm_24k), _PCM_24K_CHUNK_BYTES):
            if not self._connected or self._suppressed_epoch == epoch:
                break
            chunk = pcm_24k[offset : offset + _PCM_24K_CHUNK_BYTES]
            if chunk:
                self._audio_callback(chunk)

    def _trim_history(self) -> None:
        max_msgs = max(4, int(self._offline_cfg.max_history_turns) * 2)
        if len(self._history) > max_msgs:
            tail = self._history[-max_msgs:]
            for m in self._history[:-max_msgs]:
                m.pop("images", None)
            self._history = tail

    async def _emit_event(self, event: Any) -> None:
        if self._event_bus is not None:
            await self._event_bus.publish(event)


__all__ = [
    "KOKORO_MODEL_FILENAME",
    "KOKORO_VOICES_FILENAME",
    "AutoLocalSTTBackend",
    "AutoLocalTTSBackend",
    "KokoroOnnxTTSBackend",
    "LocalSTTBackend",
    "LocalTTSBackend",
    "OfflineFallbackEngine",
    "PersistentWinRtTTSWorker",
    "WindowsSapiSTTBackend",
    "WindowsSapiTTSBackend",
    "_clean_tts_text",
    "_decode_sapi_tts_output",
    "list_local_ollama_models",
    "pcm16_to_wav_bytes",
    "pop_complete_sentences",
    "select_sapi_voice",
]

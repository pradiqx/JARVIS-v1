"""Local offline fallback brain: Ollama qwen2.5:3b + Windows SAPI5 / optional Whisper STT/TTS."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import inspect
import io
import json
import os
import re
import subprocess
import sys
import time
import wave
from collections.abc import Callable
from typing import Any, Protocol

import httpx

from jarvis.audio.pcm import resample_pcm16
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
from jarvis.config.settings import JarvisSettings, resolve_powershell_executable
from jarvis.core.event_bus import EventBus
from jarvis.core.events import InterruptPlaybackEvent, SystemAlertEvent, TranscriptEvent

logger = get_logger("jarvis.brain.offline_fallback")

_TAMIL_CHAR_RE = re.compile(r"[\u0B80-\u0BFF]")
_MARKDOWN_CLEAN_RE = re.compile(r"[`*_#>]+")
_PCM_24K_CHUNK_BYTES = 960  # 20 ms at 24 kHz mono 16-bit LE
_MAX_AUDIO_UTT_BYTES = 16000 * 2 * 30  # 30 seconds max 16 kHz mono 16-bit LE

HttpClientFactory = Callable[[float], httpx.AsyncClient]


def _default_http_factory(timeout: float) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=min(5.0, timeout)))


class LocalSTTBackend(Protocol):
    """Protocol for offline 16 kHz mono 16-bit LE PCM speech-to-text."""

    async def transcribe(self, pcm_16khz: bytes) -> str:
        """Transcribe an utterance of 16 kHz mono 16-bit LE PCM into text."""


class LocalTTSBackend(Protocol):
    """Protocol for offline 24 kHz mono 16-bit LE PCM text-to-speech."""

    async def synthesize(self, text: str) -> bytes:
        """Synthesize spoken text into raw 24 kHz mono 16-bit LE PCM bytes."""


def pcm16_to_wav_bytes(pcm_bytes: bytes, sample_rate: int = 16000, channels: int = 1) -> bytes:
    """Wrap raw 16-bit LE PCM samples inside a standard RIFF WAVE container."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


def _clean_tts_text(text: str) -> str:
    cleaned = _MARKDOWN_CLEAN_RE.sub(" ", text)
    return re.sub(r"\s+", " ", cleaned).strip()


def select_sapi_voice(text: str, *, english_voice: str, tamil_voice: str) -> str:
    """Select native Windows SAPI5 voice based on presence of Tamil Unicode script."""
    if _TAMIL_CHAR_RE.search(text):
        return tamil_voice
    return english_voice


class WindowsSapiTTSBackend:
    """Zero-dependency offline TTS via Windows System.Speech -> 24 kHz mono PCM."""

    def __init__(
        self,
        *,
        english_voice: str = "Microsoft David Desktop",
        tamil_voice: str = "Microsoft Valluvar",
        timeout_seconds: float = 15.0,
    ) -> None:
        self._english_voice = english_voice
        self._tamil_voice = tamil_voice
        self._timeout_seconds = timeout_seconds

    def _synthesize_sync(self, text: str, voice_name: str) -> bytes:
        if sys.platform != "win32":
            return b""
        text_b64 = base64.b64encode(text.encode("utf-8")).decode("ascii")
        voice_b64 = base64.b64encode(voice_name.encode("utf-8")).decode("ascii")
        ps_script = (
            "Add-Type -AssemblyName System.Speech; "
            "$txt = [System.Text.Encoding]::UTF8.GetString("
            "[System.Convert]::FromBase64String($env:JARVIS_TTS_B64)); "
            "$vname = [System.Text.Encoding]::UTF8.GetString("
            "[System.Convert]::FromBase64String($env:JARVIS_VOICE_B64)); "
            "$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            "$hasDesktop = @($synth.GetInstalledVoices() | Where-Object { "
            "$_.Enabled -and ($_.VoiceInfo.Name -eq $vname "
            "-or $_.VoiceInfo.Name -like ($vname + '*')) "
            "}).Count -gt 0; "
            "if ($hasDesktop -or [string]::IsNullOrWhiteSpace($vname)) { "
            "  try { if ($vname) { $synth.SelectVoice($vname) } } catch {}; "
            "  $fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo("
            "24000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, "
            "[System.Speech.AudioFormat.AudioChannel]::Mono); "
            "  $ms = New-Object System.IO.MemoryStream; "
            "  $synth.SetOutputToAudioStream($ms, $fmt); "
            "  $synth.Speak($txt); "
            "  $synth.Dispose(); "
            "  $arr = $ms.ToArray(); "
            "  if ($arr.Length -gt 0) { "
            "    Write-Output ('PCM:' + [System.Convert]::ToBase64String($arr)); exit 0 "
            "  } "
            "} else { $synth.Dispose() }; "
            "Add-Type -AssemblyName System.Runtime.WindowsRuntime; "
            "[Windows.Media.SpeechSynthesis.SpeechSynthesizer, "
            "Windows.Media.SpeechSynthesis, ContentType=WindowsRuntime] | Out-Null; "
            "$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { "
            "$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and "
            "$_.GetParameters()[0].ParameterType.Name -like 'IAsyncOperation*' })[0]; "
            "$ws = New-Object Windows.Media.SpeechSynthesis.SpeechSynthesizer; "
            "$allV = [Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices; "
            "$picked = $allV | Where-Object { "
            "$_.DisplayName -eq $vname -or $_.DisplayName -like ($vname + '*') "
            "} | Select-Object -First 1; "
            "if ($picked -ne $null) { $ws.Voice = $picked }; "
            "$op = $ws.SynthesizeTextToStreamAsync($txt); "
            "$sType = [Windows.Media.SpeechSynthesis.SpeechSynthesisStream]; "
            "$task = $asTask.MakeGenericMethod($sType).Invoke($null, @($op)); "
            "$stream = $task.GetAwaiter().GetResult(); "
            "$net = [System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($stream); "
            "$ms2 = New-Object System.IO.MemoryStream; "
            "$net.CopyTo($ms2); "
            "$ws.Dispose(); "
            "$wav = $ms2.ToArray(); "
            "if ($wav.Length -gt 0) { "
            "  Write-Output ('WAV:' + [System.Convert]::ToBase64String($wav)) "
            "}"
        )
        env = dict(os.environ)
        env["JARVIS_TTS_B64"] = text_b64
        env["JARVIS_VOICE_B64"] = voice_b64
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run(  # noqa: S603 - resolved PowerShell binary with shell=False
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
        if proc.returncode != 0 or not proc.stdout.strip():
            return b""
        return _decode_sapi_tts_output(proc.stdout.strip())

    async def synthesize(self, text: str) -> bytes:
        clean = _clean_tts_text(text)
        if not clean:
            return b""
        voice = select_sapi_voice(
            clean,
            english_voice=self._english_voice,
            tamil_voice=self._tamil_voice,
        )
        return await asyncio.to_thread(self._synthesize_sync, clean, voice)


def _decode_sapi_tts_output(payload: str) -> bytes:
    """Decode raw PCM or RIFF WAV payload emitted by Windows SAPI5 / WinRT helper."""
    if payload.startswith("PCM:"):
        with contextlib.suppress(Exception):
            return base64.b64decode(payload[4:].strip())
        return b""
    if payload.startswith("WAV:"):
        with contextlib.suppress(Exception):
            wav_bytes = base64.b64decode(payload[4:].strip())
            with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
                channels = wf.getnchannels()
                sampwidth = wf.getsampwidth()
                rate = wf.getframerate()
                frames = wf.readframes(wf.getnframes())
            if sampwidth != 2 or not frames:
                return b""
            return resample_pcm16(frames, src_rate=rate, dst_rate=24000, channels=channels)
        return b""
    with contextlib.suppress(Exception):
        return base64.b64decode(payload)
    return b""


class WindowsSapiSTTBackend:
    """Zero-dependency offline STT using Windows System.Speech.Recognition."""

    def __init__(self, *, timeout_seconds: float = 12.0) -> None:
        self._timeout_seconds = timeout_seconds

    def _transcribe_sync(self, pcm_16khz: bytes) -> str:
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
        proc = subprocess.run(  # noqa: S603 - resolved PowerShell binary with shell=False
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


class _NullTTSBackend:
    async def synthesize(self, text: str) -> bytes:
        return b""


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
    """SessionEngine powered by local Ollama (qwen2.5:3b) + local STT/TTS."""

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
            self._tts = WindowsSapiTTSBackend(
                english_voice=self._offline_cfg.tts_english_voice,
                tamil_voice=self._offline_cfg.tts_tamil_voice,
            )
        self._http_factory = http_client_factory or _default_http_factory

        self._connected = False
        self._system_instruction = ""
        self._ollama_tools: list[dict[str, Any]] = []
        self._history: list[dict[str, Any]] = []
        self._audio_buffer = bytearray()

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
        self._audio_epoch = 0
        self._suppressed_epoch = -1
        self._connected = True
        logger.info(
            "offline_engine_connected",
            model=self._offline_cfg.ollama_model,
            tools=len(self._ollama_tools),
        )

    async def send_audio(self, pcm_16khz: bytes) -> None:
        if not self._connected or not pcm_16khz:
            return
        if len(self._audio_buffer) < _MAX_AUDIO_UTT_BYTES:
            remaining = _MAX_AUDIO_UTT_BYTES - len(self._audio_buffer)
            self._audio_buffer.extend(pcm_16khz[:remaining])

    async def send_video_frame(self, jpeg_bytes: bytes) -> None:
        # Offline qwen2.5:3b is text/tool-only; silently ignore video frames.
        return None

    async def send_text(self, text: str) -> None:
        clean = text.strip()
        if not clean or not self._connected:
            return
        await self._emit_event(
            TranscriptEvent(speaker="user", text=clean, is_final=True, source="brain.offline")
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
        await self._emit_event(
            TranscriptEvent(
                speaker="user",
                text=transcript,
                is_final=True,
                source="brain.offline_stt",
            )
        )
        self._schedule_turn(transcript)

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
        logger.info("offline_engine_disconnected")

    def _schedule_turn(self, prompt_text: str) -> None:
        task = asyncio.create_task(self._run_turn(prompt_text))
        self._active_tasks.add(task)
        task.add_done_callback(self._active_tasks.discard)

    async def _run_turn(self, prompt_text: str) -> None:
        async with self._turn_lock:
            if not self._connected:
                return
            self._audio_epoch += 1
            epoch = self._audio_epoch
            self._turn_index += 1
            turn_idx = self._turn_index
            turn_start = time.monotonic()

            self._history.append({"role": "user", "content": prompt_text})
            reply_text = ""
            try:
                reply_text = await self._chat_with_tools_loop(turn_idx, epoch)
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

            if reply_text:
                await self._emit_event(
                    TranscriptEvent(
                        speaker="jarvis",
                        text=reply_text,
                        is_final=True,
                        source="brain.offline",
                    )
                )

            ttfa_ms: float | None = None
            if reply_text:
                try:
                    pcm_24k = await self._tts.synthesize(reply_text)
                except Exception as exc:
                    logger.warning("offline_tts_failed", error=str(exc))
                    pcm_24k = b""
                if pcm_24k and self._connected and self._suppressed_epoch != epoch:
                    ttfa_ms = (time.monotonic() - turn_start) * 1000.0
                    self._stream_pcm_chunks(pcm_24k, epoch)

            if self._metrics_callback is not None and self._connected:
                self._metrics_callback(
                    TurnMetrics(
                        turn_index=turn_idx,
                        ttfa_ms=ttfa_ms,
                        user_transcript=prompt_text,
                        jarvis_transcript=reply_text,
                        interrupted=(self._suppressed_epoch == epoch),
                    )
                )

    async def _chat_with_tools_loop(self, turn_idx: int, epoch: int) -> str:
        max_rounds = max(1, int(self._offline_cfg.max_tool_rounds))
        allow_tools = bool(self._ollama_tools)

        for _ in range(max_rounds):
            if not self._connected or self._suppressed_epoch == epoch:
                return ""
            msg = await self._post_ollama_chat(include_tools=allow_tools)
            if msg is None and allow_tools:
                allow_tools = False
                msg = await self._post_ollama_chat(include_tools=False)
            if msg is None:
                return ""

            tool_calls = _parse_ollama_tool_calls(msg.get("tool_calls"), turn_idx)
            content = str(msg.get("content") or "").strip()

            if not tool_calls or self._tool_call_callback is None:
                if content:
                    self._history.append({"role": "assistant", "content": content})
                return content

            self._history.append(
                {
                    "role": "assistant",
                    "content": content,
                    "tool_calls": msg.get("tool_calls"),
                }
            )
            responses = await self._dispatch_tool_calls(tool_calls)
            for res in responses:
                self._history.append(
                    {
                        "role": "tool",
                        "tool_name": res.name,
                        "content": json.dumps(res.response, ensure_ascii=False),
                    }
                )

        # Final synthesis pass without further tool calls
        final_msg = await self._post_ollama_chat(include_tools=False)
        final_text = str((final_msg or {}).get("content") or "").strip()
        if final_text:
            self._history.append({"role": "assistant", "content": final_text})
        return final_text

    async def _post_ollama_chat(self, *, include_tools: bool) -> dict[str, Any] | None:
        base_url = self._offline_cfg.ollama_base_url.rstrip("/")
        timeout = float(self._offline_cfg.request_timeout_seconds)
        messages: list[dict[str, Any]] = []
        if self._system_instruction.strip():
            messages.append({"role": "system", "content": self._system_instruction})
        messages.extend(self._history)

        body: dict[str, Any] = {
            "model": self._offline_cfg.ollama_model,
            "stream": False,
            "keep_alive": "10m",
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
            self._history = self._history[-max_msgs:]

    async def _emit_event(self, event: Any) -> None:
        if self._event_bus is not None:
            await self._event_bus.publish(event)

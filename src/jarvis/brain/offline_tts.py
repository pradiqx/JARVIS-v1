"""Local offline neural TTS (Kokoro ONNX), warm WinRT/SAPI5 worker & sentence splitters."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import threading
import wave
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

import numpy as np

from jarvis.audio.pcm import resample_pcm16
from jarvis.config.logging_setup import get_logger
from jarvis.config.settings import JarvisSettings, resolve_powershell_executable

logger = get_logger("jarvis.brain.offline_tts")

_TAMIL_CHAR_RE = re.compile(r"[\u0B80-\u0BFF]")
_MARKDOWN_CLEAN_RE = re.compile(r"[`*_#>]+")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")

KOKORO_MODEL_FILENAME = "kokoro-v1.0.onnx"
KOKORO_VOICES_FILENAME = "voices-v1.0.bin"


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


def pop_complete_sentences(buffer: str, *, flush: bool = False) -> tuple[list[str], str]:
    """Split accumulated streaming text into ready spoken sentences and remainder."""
    if not buffer:
        return [], ""
    if flush:
        final = buffer.strip()
        return ([final] if final else []), ""

    ready: list[str] = []
    pos = 0
    for match in _SENTENCE_SPLIT_RE.finditer(buffer):
        chunk = buffer[pos : match.start()].strip()
        if chunk:
            ready.append(chunk)
        pos = match.end()
    return ready, buffer[pos:]


def select_sapi_voice(text: str, *, english_voice: str, tamil_voice: str) -> str:
    """Select native Windows SAPI5 voice based on presence of Tamil Unicode script."""
    if _TAMIL_CHAR_RE.search(text):
        return tamil_voice
    return english_voice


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


_SINGLE_UTTERANCE_PS = (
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
        env = dict(os.environ)
        env["JARVIS_TTS_B64"] = base64.b64encode(text.encode("utf-8")).decode("ascii")
        env["JARVIS_VOICE_B64"] = base64.b64encode(voice_name.encode("utf-8")).decode("ascii")
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run(  # noqa: S603 - resolved PowerShell binary with shell=False
            [
                resolve_powershell_executable(),
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                _SINGLE_UTTERANCE_PS,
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

    def close(self) -> None:
        return None


_WARM_WORKER_PS = (
    "Add-Type -AssemblyName System.Speech; "
    "Add-Type -AssemblyName System.Runtime.WindowsRuntime; "
    "[Windows.Media.SpeechSynthesis.SpeechSynthesizer, "
    "Windows.Media.SpeechSynthesis, ContentType=WindowsRuntime] | Out-Null; "
    "$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { "
    "$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and "
    "$_.GetParameters()[0].ParameterType.Name -like 'IAsyncOperation*' })[0]; "
    "$sType = [Windows.Media.SpeechSynthesis.SpeechSynthesisStream]; "
    "$pcmFmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo("
    "24000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, "
    "[System.Speech.AudioFormat.AudioChannel]::Mono); "
    "while (($line = [Console]::In.ReadLine()) -ne $null) { "
    "  if ([string]::IsNullOrWhiteSpace($line)) { continue }; "
    "  try { "
    "    $req = ConvertFrom-Json $line; "
    "    $enc = [System.Text.Encoding]::UTF8; "
    "    $txt = $enc.GetString([System.Convert]::FromBase64String($req.t)); "
    "    $vname = $enc.GetString([System.Convert]::FromBase64String($req.v)); "
    "    $ws = New-Object Windows.Media.SpeechSynthesis.SpeechSynthesizer; "
    "    $allV = [Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices; "
    "    $picked = $allV | Where-Object { "
    "$_.DisplayName -eq $vname -or $_.DisplayName -like ($vname + '*') "
    "} | Select-Object -First 1; "
    "    if ($picked -ne $null) { $ws.Voice = $picked }; "
    "    $op = $ws.SynthesizeTextToStreamAsync($txt); "
    "    $task = $asTask.MakeGenericMethod($sType).Invoke($null, @($op)); "
    "    $stream = $task.GetAwaiter().GetResult(); "
    "    $net = [System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($stream); "
    "    $ms = New-Object System.IO.MemoryStream; "
    "    $net.CopyTo($ms); "
    "    $ws.Dispose(); "
    "    $wav = $ms.ToArray(); "
    "    if ($wav.Length -gt 0) { "
    "      [Console]::Out.WriteLine('WAV:' + [System.Convert]::ToBase64String($wav)); "
    "      [Console]::Out.Flush(); continue "
    "    } "
    "  } catch {}; "
    "  try { "
    "    $synth = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
    "    if ($vname) { try { $synth.SelectVoice($vname) } catch {} }; "
    "    $ms2 = New-Object System.IO.MemoryStream; "
    "    $synth.SetOutputToAudioStream($ms2, $pcmFmt); "
    "    $synth.Speak($txt); "
    "    $synth.Dispose(); "
    "    $arr = $ms2.ToArray(); "
    "    [Console]::Out.WriteLine('PCM:' + [System.Convert]::ToBase64String($arr)); "
    "    [Console]::Out.Flush() "
    "  } catch { [Console]::Out.WriteLine('ERR:'); [Console]::Out.Flush() } "
    "}"
)


def _default_warm_popen() -> subprocess.Popen[str]:
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.Popen(  # noqa: S603 - resolved PowerShell worker with shell=False
        [
            resolve_powershell_executable(),
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            _WARM_WORKER_PS,
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        creationflags=creationflags,
        shell=False,
    )


class PersistentWinRtTTSWorker:
    """Warm keep-alive WinRT/SAPI5 worker eliminating per-utterance PowerShell cold starts."""

    def __init__(
        self,
        *,
        english_voice: str = "Microsoft David Desktop",
        tamil_voice: str = "Microsoft Valluvar",
        popen_factory: Callable[[], Any] | None = None,
        fallback_sapi: WindowsSapiTTSBackend | None = None,
    ) -> None:
        self._english_voice = english_voice
        self._tamil_voice = tamil_voice
        self._popen_factory = popen_factory or _default_warm_popen
        self._fallback_sapi = fallback_sapi or WindowsSapiTTSBackend(
            english_voice=english_voice,
            tamil_voice=tamil_voice,
        )
        self._lock = threading.Lock()
        self._proc: Any = None

    def _ensure_proc(self) -> Any:
        if self._proc is not None and getattr(self._proc, "poll", lambda: None)() is None:
            return self._proc
        self._proc = self._popen_factory()
        return self._proc

    def _synthesize_sync(self, text: str, voice_name: str) -> bytes:
        if sys.platform != "win32" and self._popen_factory is _default_warm_popen:
            return b""
        req = json.dumps(
            {
                "t": base64.b64encode(text.encode("utf-8")).decode("ascii"),
                "v": base64.b64encode(voice_name.encode("utf-8")).decode("ascii"),
            }
        )
        with self._lock:
            for _attempt in range(2):
                try:
                    proc = self._ensure_proc()
                    stdin = getattr(proc, "stdin", None)
                    stdout = getattr(proc, "stdout", None)
                    if stdin is None or stdout is None:
                        raise BrokenPipeError("Warm TTS pipes missing.")
                    stdin.write(req + "\n")
                    stdin.flush()
                    resp = stdout.readline().strip()
                    if resp.startswith(("PCM:", "WAV:")):
                        decoded = _decode_sapi_tts_output(resp)
                        if decoded:
                            return decoded
                    if resp.startswith("ERR:"):
                        break
                    raise BrokenPipeError("Warm TTS worker returned empty response.")
                except Exception as exc:
                    logger.debug("warm_tts_worker_retry", error=repr(exc))
                    self._reset_proc()
        return self._fallback_sapi._synthesize_sync(text, voice_name)

    def _reset_proc(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        with contextlib.suppress(Exception):
            if getattr(proc, "stdin", None) is not None:
                proc.stdin.close()
        with contextlib.suppress(Exception):
            proc.terminate()
            proc.wait(timeout=1.5)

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

    def close(self) -> None:
        with self._lock:
            self._reset_proc()


class KokoroOnnxTTSBackend:
    """Air-gapped Kokoro ONNX neural TTS (falls back cleanly when unavailable/Tamil)."""

    def __init__(
        self,
        settings: JarvisSettings,
        *,
        tamil_fallback: LocalTTSBackend | None = None,
        kokoro_factory: Callable[[Path, Path], Any] | None = None,
    ) -> None:
        self._settings = settings
        self._voice = (settings.offline.kokoro_voice or "af_heart").strip()
        self._tamil_fallback = tamil_fallback
        self._kokoro_factory = kokoro_factory
        self._kokoro: Any = None
        self._unavailable = False
        self._load_lock = threading.Lock()

    @property
    def is_available(self) -> bool:
        return self._try_load() is not None

    def model_paths(self) -> tuple[Path, Path]:
        kokoro_dir = self._settings.cache_path / "kokoro"
        return kokoro_dir / KOKORO_MODEL_FILENAME, kokoro_dir / KOKORO_VOICES_FILENAME

    def _try_load(self) -> Any | None:
        if self._kokoro is not None:
            return self._kokoro
        if self._unavailable:
            return None
        model_path, voices_path = self.model_paths()
        if not model_path.exists() or not voices_path.exists():
            return None
        with self._load_lock:
            if self._kokoro is not None:
                return self._kokoro
            try:
                if self._kokoro_factory is not None:
                    self._kokoro = self._kokoro_factory(model_path, voices_path)
                else:
                    from kokoro_onnx import Kokoro  # type: ignore[import-not-found]

                    self._kokoro = Kokoro(str(model_path), str(voices_path))
                return self._kokoro
            except Exception as exc:
                self._unavailable = True
                logger.info("kokoro_onnx_unavailable_fallback", reason=str(exc))
                return None

    def _synth_kokoro_sync(self, text: str) -> bytes:
        engine = self._try_load()
        if engine is None:
            return b""
        samples, rate = engine.create(text, voice=self._voice, speed=1.0, lang="en-us")
        arr = np.asarray(samples, dtype=np.float32)
        if arr.size == 0:
            return b""
        pcm_int16 = np.clip(arr, -1.0, 1.0)
        raw = (pcm_int16 * 32767.0).astype("<i2").tobytes()
        if int(rate) != 24000:
            return resample_pcm16(raw, src_rate=int(rate), dst_rate=24000, channels=1)
        return raw

    async def synthesize(self, text: str) -> bytes:
        clean = _clean_tts_text(text)
        if not clean:
            return b""
        if _TAMIL_CHAR_RE.search(clean) and self._tamil_fallback is not None:
            return await self._tamil_fallback.synthesize(clean)
        pcm = await asyncio.to_thread(self._synth_kokoro_sync, clean)
        if pcm:
            return pcm
        if self._tamil_fallback is not None:
            return await self._tamil_fallback.synthesize(clean)
        return b""

    def close(self) -> None:
        close_fn = getattr(self._tamil_fallback, "close", None)
        if callable(close_fn):
            close_fn()


class AutoLocalTTSBackend:
    """Selects Kokoro ONNX, warm WinRT worker, or SAPI5 cleanly with safe soft fallback."""

    def __init__(
        self,
        settings: JarvisSettings,
        *,
        kokoro: KokoroOnnxTTSBackend | None = None,
        warm_winrt: PersistentWinRtTTSWorker | None = None,
        sapi: WindowsSapiTTSBackend | None = None,
    ) -> None:
        self._settings = settings
        self._sapi = sapi or WindowsSapiTTSBackend(
            english_voice=settings.offline.tts_english_voice,
            tamil_voice=settings.offline.tts_tamil_voice,
        )
        self._warm = warm_winrt or PersistentWinRtTTSWorker(
            english_voice=settings.offline.tts_english_voice,
            tamil_voice=settings.offline.tts_tamil_voice,
            fallback_sapi=self._sapi,
        )
        self._kokoro = kokoro or KokoroOnnxTTSBackend(settings, tamil_fallback=self._warm)

    async def synthesize(self, text: str) -> bytes:
        mode = self._settings.offline.tts_backend
        if mode == "none":
            return b""
        if mode == "sapi5":
            return await self._sapi.synthesize(text)
        if mode == "winrt_warm":
            return await self._warm.synthesize(text)
        if mode == "kokoro_onnx":
            return await self._kokoro.synthesize(text)
        # Auto: try cached Kokoro ONNX first, falling back smoothly to warm WinRT -> SAPI5
        return await self._kokoro.synthesize(text)

    def close(self) -> None:
        self._warm.close()


class _NullTTSBackend:
    async def synthesize(self, text: str) -> bytes:
        return b""

    def close(self) -> None:
        return None


__all__ = [
    "KOKORO_MODEL_FILENAME",
    "KOKORO_VOICES_FILENAME",
    "AutoLocalTTSBackend",
    "KokoroOnnxTTSBackend",
    "LocalTTSBackend",
    "PersistentWinRtTTSWorker",
    "WindowsSapiTTSBackend",
    "_NullTTSBackend",
    "_clean_tts_text",
    "_decode_sapi_tts_output",
    "pcm16_to_wav_bytes",
    "pop_complete_sentences",
    "select_sapi_voice",
]

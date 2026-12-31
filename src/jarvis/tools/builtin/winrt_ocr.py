"""Local Windows WinRT OCR backend & Tier-1 privacy-guarded `read_screen_text` tool."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PIL import Image
from pydantic import BaseModel, Field

from jarvis.config.logging_setup import get_logger
from jarvis.config.settings import VisionConfig, resolve_powershell_executable
from jarvis.security.tiers import RiskTier
from jarvis.tools.base import BaseTool, ToolResult, frame_untrusted_external_text
from jarvis.tools.builtin.screen_vision import (
    ScreenCaptureBackend,
    WindowsScreenCaptureBackend,
    is_sensitive_window,
)

logger = get_logger("jarvis.tools.winrt_ocr")

_WINRT_OCR_PS = (
    "Add-Type -AssemblyName System.Runtime.WindowsRuntime; "
    "$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]; "
    "$null = [Windows.Graphics.Imaging.BitmapDecoder, "
    "Windows.Graphics.Imaging, ContentType=WindowsRuntime]; "
    "$null = [Windows.Media.Ocr.OcrEngine, Windows.Media.Ocr, ContentType=WindowsRuntime]; "
    "$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { "
    "$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and "
    "$_.GetParameters()[0].ParameterType.Name -like 'IAsyncOperation*' })[0]; "
    "function AwaitWinRt($op, $t) { "
    "$m = $asTask.MakeGenericMethod($t); "
    "return $m.Invoke($null, @($op)).GetAwaiter().GetResult() "
    "}; "
    "$path = $env:JARVIS_OCR_IMAGE_PATH; "
    "$sf = AwaitWinRt ([Windows.Storage.StorageFile]::GetFileFromPathAsync($path)) "
    "([Windows.Storage.StorageFile]); "
    "$st = AwaitWinRt ($sf.OpenAsync([Windows.Storage.FileAccessMode]::Read)) "
    "([Windows.Storage.Streams.IRandomAccessStream]); "
    "$dec = AwaitWinRt ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($st)) "
    "([Windows.Graphics.Imaging.BitmapDecoder]); "
    "$bmp = AwaitWinRt ($dec.GetSoftwareBitmapAsync()) "
    "([Windows.Graphics.Imaging.SoftwareBitmap]); "
    "$ocr = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages(); "
    "if ($ocr -eq $null) { Write-Output '{\"ok\":false,\"text\":\"\"}'; exit 0 }; "
    "$res = AwaitWinRt ($ocr.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult]); "
    "$lines = @($res.Lines | ForEach-Object { $_.Text }); "
    "$out = @{ ok = $true; text = ($lines -join \"`n\") }; "
    "Write-Output (ConvertTo-Json $out -Compress)"
)


def _run_winrt_ocr_sync(image_path: Path, timeout_seconds: float = 15.0) -> str:
    if sys.platform != "win32" or not image_path.is_file():
        return ""
    env = dict(os.environ)
    env["JARVIS_OCR_IMAGE_PATH"] = str(image_path.resolve())
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.run(  # noqa: S603 - resolved PowerShell binary with shell=False
        [
            resolve_powershell_executable(),
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            _WINRT_OCR_PS,
        ],
        capture_output=True,
        text=True,
        timeout=timeout_seconds,
        env=env,
        creationflags=creationflags,
        check=False,
        shell=False,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return ""
    try:
        payload = json.loads(proc.stdout.strip().splitlines()[-1])
    except Exception:
        return ""
    if isinstance(payload, dict) and payload.get("ok"):
        return str(payload.get("text") or "").strip()
    return ""


class WinRtOcrBackend:
    """Zero-dependency native Windows.Media.Ocr text extractor for images and screenshots."""

    def __init__(self, *, ocr_runner: Callable[[Path], str] | None = None) -> None:
        self._ocr_runner = ocr_runner or _run_winrt_ocr_sync

    def recognize_image_file(self, image_path: Path) -> str:
        """Extract visible text from an image file synchronously."""
        try:
            return (self._ocr_runner(image_path) or "").strip()
        except Exception as exc:
            logger.debug("winrt_ocr_file_failed", path=str(image_path), error=str(exc))
            return ""

    def recognize_rgb(self, rgb_bytes: bytes, width: int, height: int) -> str:
        """Encode RGB buffer as temporary PNG cleanly and extract screen text via WinRT OCR."""
        img = Image.frombytes("RGB", (width, height), rgb_bytes)
        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
                tmp_path = Path(tf.name)
            img.save(tmp_path, format="PNG")
            return self.recognize_image_file(tmp_path)
        finally:
            if tmp_path is not None:
                tmp_path.unlink(missing_ok=True)


class ReadScreenTextArgs(BaseModel):
    """Arguments accepted by `read_screen_text`."""

    target: str = Field(
        default="active_window",
        description=(
            "Screen capture target: 'active_window', 'primary', 'monitor:1', or 'window:<name>'."
        ),
    )
    max_chars: int = Field(default=6000, ge=200, le=20000)


class ReadScreenTextTool(BaseTool):
    """Privacy-guarded Tier-1 OCR tool returning visible on-screen text without video streaming."""

    name = "read_screen_text"
    description = (
        "Read visible text from the active window, primary monitor, or named window locally "
        "using Windows OCR (skips password managers and sensitive windows)."
    )
    risk_tier = RiskTier.SAFE
    args_schema = ReadScreenTextArgs
    untrusted_external_output = True

    def __init__(
        self,
        *,
        capture_backend: ScreenCaptureBackend | None = None,
        ocr_backend: WinRtOcrBackend | None = None,
        vision_config: VisionConfig | None = None,
    ) -> None:
        self._capture = capture_backend or WindowsScreenCaptureBackend()
        self._ocr = ocr_backend or WinRtOcrBackend()
        self._vision_cfg = vision_config or VisionConfig()

    async def execute(self, args: ReadScreenTextArgs) -> ToolResult:
        if self._capture.is_workstation_locked():
            return ToolResult(
                success=False,
                error="Workstation is locked; cannot read screen text.",
            )
        try:
            raw = await asyncio.to_thread(self._capture.capture_target, args.target)
        except Exception as exc:
            return ToolResult(success=False, error=f"Screen capture failed: {exc}")

        matched = is_sensitive_window(
            raw.window_title,
            raw.process_name,
            self._vision_cfg.blocked_window_patterns,
        )
        if matched is not None:
            return ToolResult(
                success=False,
                error=f"Blocked by privacy guard: sensitive window matched '{matched}'.",
                data={
                    "target": raw.target_label,
                    "blocked_pattern": matched,
                },
            )

        extracted = await asyncio.to_thread(
            self._ocr.recognize_rgb, raw.rgb_bytes, raw.width, raw.height
        )
        bounded = extracted[: args.max_chars]
        return ToolResult(
            success=True,
            data={
                "target": raw.target_label,
                "window_title": raw.window_title,
                "process_name": raw.process_name,
                "char_count": len(bounded),
                "text": (
                    frame_untrusted_external_text(
                        bounded, source=f"screen_ocr:{raw.target_label}"
                    )
                    if bounded
                    else ""
                ),
            },
        )


def __getattr__(name: str) -> Any:  # pragma: no cover
    raise AttributeError(name)


__all__ = [
    "ReadScreenTextArgs",
    "ReadScreenTextTool",
    "WinRtOcrBackend",
]

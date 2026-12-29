"""Denylist-hardened, Tier-2 confirmed PowerShell runner with sanitized env & output."""

from __future__ import annotations

import asyncio
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel, Field

from jarvis.config.logging_setup import redact_text
from jarvis.config.settings import ToolsConfig, resolve_powershell_executable
from jarvis.security.tiers import RiskTier
from jarvis.tools.base import BaseTool, ToolResult

_SENSITIVE_ENV_MARKERS = ("API_KEY", "SECRET", "TOKEN", "PASSWORD")

_DANGEROUS_SHELL_REGEXES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "encoded PowerShell command flags (-e/-enc/-EncodedCommand)",
        re.compile(r"(?:^|[\s;|&])-(?:e|en|enc|enco|encod|encodedcommand)\b", re.IGNORECASE),
    ),
    (
        "dynamic expression / scriptblock / Base64 execution",
        re.compile(
            r"\b(?:invoke-expression|iex)\b|\[scriptblock\]::create|frombase64string",
            re.IGNORECASE,
        ),
    ),
    (
        "environment variable secret enumeration",
        re.compile(
            r"(?:\b(?:get-childitem|gci|dir|ls)\s+env:|\$env:(?:gemini_api_key|[^\s]*(?:api_key|secret|token|password)))",
            re.IGNORECASE,
        ),
    ),
    (
        "remote download piped into execution",
        re.compile(
            r"\b(?:irm|iwr|invoke-restmethod|invoke-webrequest|curl|wget)\b"
            r".*\|\s*(?:iex|invoke-expression|powershell|pwsh|cmd)\b",
            re.IGNORECASE | re.DOTALL,
        ),
    ),
    (
        "privilege elevation (-Verb RunAs)",
        re.compile(r"-verb\s+[\"']?runas[\"']?", re.IGNORECASE),
    ),
    (
        "destructive system/policy cmdlets",
        re.compile(
            r"\b(?:set-executionpolicy|stop-computer|restart-computer|"
            r"clear-recyclebin|format-volume|initialize-disk)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "access to protected secrets or JARVIS security config/database",
        re.compile(
            r"(?:^|[\s\"'/\\])(?:\.env(?:\.[a-z0-9_-]+)?|secrets\.dpapi|\.ssh|\.gnupg|"
            r"security_policy\.yaml|mcp_servers\.json|jarvis_memory\.db(?:-(?:wal|shm))?)"
            r"(?=$|[\s\"'/\\])",
            re.IGNORECASE,
        ),
    ),
)


def normalize_powershell_for_scan(command: str) -> str:
    """Strip backtick escapes and simple quote-concatenation used to obfuscate cmdlets."""
    no_ticks = command.replace("`", "")
    collapsed_concat = re.sub(r"""(['"])\s*\+\s*\1""", "", no_ticks)
    return re.sub(r"\s+", " ", collapsed_concat).strip()


@dataclass(frozen=True)
class ShellExecutionOutput:
    """Normalized subprocess output returned by a ShellBackend."""

    returncode: int
    stdout: str
    stderr: str
    timed_out: bool = False


class ShellBackend(Protocol):
    """Injectable PowerShell execution backend for deterministic unit tests."""

    async def run_powershell(
        self,
        command: str,
        *,
        cwd: Path,
        timeout_seconds: float,
    ) -> ShellExecutionOutput:
        """Execute a PowerShell command in `cwd` with timeout."""


def build_sanitized_env(base_env: dict[str, str] | None = None) -> dict[str, str]:
    """Return a child environment stripped of API keys, tokens, secrets, and passwords."""
    source = base_env if base_env is not None else os.environ
    cleaned: dict[str, str] = {}
    for key, value in source.items():
        upper = key.upper()
        if any(marker in upper for marker in _SENSITIVE_ENV_MARKERS):
            continue
        cleaned[key] = value
    return cleaned


class WindowsPowerShellBackend:
    """Runs Windows PowerShell with -NoProfile -NonInteractive and sanitized environment."""

    async def run_powershell(
        self,
        command: str,
        *,
        cwd: Path,
        timeout_seconds: float,
    ) -> ShellExecutionOutput:
        """Execute `command` inside `cwd` using powershell.exe."""
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = await asyncio.create_subprocess_exec(
            resolve_powershell_executable(),
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            command,
            cwd=str(cwd),
            env=build_sanitized_env(),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            creationflags=creationflags,
        )
        try:
            async with asyncio.timeout(timeout_seconds):
                out_bytes, err_bytes = await proc.communicate()
            return ShellExecutionOutput(
                returncode=int(proc.returncode or 0),
                stdout=out_bytes.decode("utf-8", errors="replace"),
                stderr=err_bytes.decode("utf-8", errors="replace"),
                timed_out=False,
            )
        except TimeoutError:
            proc.kill()
            await proc.wait()
            return ShellExecutionOutput(
                returncode=-1,
                stdout="",
                stderr=f"Command timed out after {timeout_seconds:.1f}s.",
                timed_out=True,
            )


class RunPowerShellArgs(BaseModel):
    """Arguments accepted by run_powershell."""

    command: str = Field(min_length=1, description="PowerShell command to execute.")
    cwd: str | None = Field(
        default=None,
        description="Optional working directory inside allowed_roots (defaults to JARVIS_HOME).",
    )
    timeout_seconds: float | None = Field(
        default=None,
        ge=1.0,
        le=60.0,
        description="Execution timeout in seconds (1-60).",
    )


def _truncate_output(text: str, max_chars: int) -> tuple[str, bool]:
    redacted = redact_text(text).strip()
    if len(redacted) <= max_chars:
        return redacted, False
    return f"{redacted[:max_chars].rstrip()}\n...[truncated]", True


class RunPowerShellTool(BaseTool):
    """Executes Tier-2 confirmed PowerShell commands with denylist & env isolation."""

    name = "run_powershell"
    description = (
        "Run a Windows PowerShell command inside an allowed directory. Always requires "
        "explicit user confirmation and enforces strict security denylists."
    )
    risk_tier = RiskTier.CONFIRM
    args_schema = RunPowerShellArgs
    path_arg_names = ("cwd",)
    shell_arg_names = ("command",)
    timeout_seconds = 65.0

    def __init__(
        self,
        jarvis_home: Path,
        tools_config: ToolsConfig | None = None,
        backend: ShellBackend | None = None,
    ) -> None:
        cfg = tools_config or ToolsConfig()
        self._jarvis_home = jarvis_home.resolve(strict=False)
        self._default_timeout = cfg.shell_default_timeout_seconds
        self._max_output_chars = cfg.shell_max_output_chars
        self._backend = backend or WindowsPowerShellBackend()

    def validate_safety(self, args: RunPowerShellArgs) -> str | None:
        cmd = args.command.strip()
        if not cmd:
            return "PowerShell command cannot be empty."
        if "\x00" in cmd:
            return "PowerShell command contains invalid NUL bytes."
        normalized = normalize_powershell_for_scan(cmd)
        for candidate in (cmd, normalized):
            for label, pattern in _DANGEROUS_SHELL_REGEXES:
                if pattern.search(candidate):
                    return f"PowerShell command blocked by security rule ({label})."
        return None

    def summarize_call(self, args: RunPowerShellArgs) -> str:
        preview = args.command.strip().replace("\n", " ")
        if len(preview) > 100:
            preview = f"{preview[:97]}..."
        loc = args.cwd or str(self._jarvis_home)
        return f"Run PowerShell `{preview}` in `{loc}`"

    def _resolve_cwd(self, raw_cwd: str | None) -> Path:
        return (
            Path(raw_cwd.strip()).expanduser().resolve(strict=False)
            if raw_cwd
            else self._jarvis_home
        )

    async def execute(self, args: RunPowerShellArgs) -> ToolResult:
        cwd = await asyncio.to_thread(self._resolve_cwd, args.cwd)
        if not await asyncio.to_thread(cwd.is_dir):
            return ToolResult(success=False, error=f"Working directory not found: {cwd}")

        timeout = float(args.timeout_seconds or self._default_timeout)
        output = await self._backend.run_powershell(
            args.command.strip(),
            cwd=cwd,
            timeout_seconds=timeout,
        )
        stdout_clean, out_trunc = _truncate_output(output.stdout, self._max_output_chars)
        stderr_clean, err_trunc = _truncate_output(output.stderr, self._max_output_chars)

        success = (not output.timed_out) and (output.returncode == 0)
        return ToolResult(
            success=success,
            data={
                "cwd": str(cwd),
                "returncode": output.returncode,
                "stdout": stdout_clean,
                "stderr": stderr_clean,
                "timed_out": output.timed_out,
                "truncated": out_trunc or err_trunc,
            },
            error=(
                stderr_clean or f"PowerShell exited with code {output.returncode}."
                if not success
                else None
            ),
        )

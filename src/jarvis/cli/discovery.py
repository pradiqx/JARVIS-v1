"""Ephemeral localhost session discovery for `--cli --attach` and `--attach` subcommands."""

from __future__ import annotations

import contextlib
import json
import os
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import httpx
import psutil

RUNTIME_SESSION_FILENAME = "runtime_session.json"


@dataclass(frozen=True)
class RuntimeSessionInfo:
    """Serialized connection metadata for a live JARVIS WebControlServer instance."""

    pid: int
    base_url: str
    launch_token: str
    started_at_utc: str

    @property
    def ws_url(self) -> str:
        ws_base = self.base_url.replace("https://", "wss://", 1).replace("http://", "ws://", 1)
        return f"{ws_base.rstrip('/')}/ws?token={self.launch_token}"


def runtime_session_path(data_dir: Path) -> Path:
    """Return canonical path to `<data_dir>/runtime_session.json`."""
    return Path(data_dir) / RUNTIME_SESSION_FILENAME


def write_runtime_session(
    data_dir: Path,
    *,
    base_url: str,
    launch_token: str,
    pid: int | None = None,
) -> Path:
    """Atomically persist runtime loopback URL and bearer token for `--attach`."""
    data_path = Path(data_dir)
    data_path.mkdir(parents=True, exist_ok=True)
    target = runtime_session_path(data_path)
    payload = {
        "pid": int(os.getpid() if pid is None else pid),
        "base_url": base_url.strip().rstrip("/"),
        "launch_token": launch_token.strip(),
        "started_at_utc": datetime.now(UTC).isoformat(),
    }
    tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    with contextlib.suppress(OSError):
        os.chmod(tmp, 0o600)
    tmp.replace(target)
    with contextlib.suppress(OSError):
        os.chmod(target, 0o600)
    return target


def read_runtime_session(data_dir: Path) -> RuntimeSessionInfo | None:
    """Load runtime session file if present and structurally valid."""
    target = runtime_session_path(data_dir)
    if not target.exists():
        return None
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return None
        pid = int(raw.get("pid") or 0)
        base_url = str(raw.get("base_url") or "").strip().rstrip("/")
        token = str(raw.get("launch_token") or "").strip()
        started = str(raw.get("started_at_utc") or "")
        if pid <= 0 or not base_url or not token:
            return None
        return RuntimeSessionInfo(
            pid=pid,
            base_url=base_url,
            launch_token=token,
            started_at_utc=started,
        )
    except Exception:
        return None


def clear_runtime_session(
    data_dir: Path,
    *,
    expected_token: str | None = None,
    pid: int | None = None,
) -> bool:
    """Remove `runtime_session.json` only when ownership matches expected pid/token."""
    target = runtime_session_path(data_dir)
    if not target.exists():
        return False
    existing = read_runtime_session(data_dir)
    if existing is not None:
        if pid is not None and existing.pid != pid:
            return False
        if expected_token is not None and existing.launch_token != expected_token.strip():
            return False
    with contextlib.suppress(OSError):
        target.unlink()
        return True
    return False


async def discover_runtime_session(
    data_dir: Path,
    *,
    attach_url: str | None = None,
    token: str | None = None,
    probe_timeout: float = 1.5,
) -> RuntimeSessionInfo:
    """Locate and verify an active `--gui` / `--serve-web` instance or raise RuntimeError."""
    if attach_url and attach_url.strip():
        clean_url = attach_url.strip().rstrip("/")
        clean_tok = (token or "").strip()
        if not clean_tok:
            existing = read_runtime_session(data_dir)
            if existing and existing.base_url == clean_url:
                clean_tok = existing.launch_token
        if not clean_tok:
            raise RuntimeError(
                "Missing launch token for --attach-url. "
                "Pass --token or start --gui in the same workspace."
            )
        info = RuntimeSessionInfo(
            pid=0,
            base_url=clean_url,
            launch_token=clean_tok,
            started_at_utc="",
        )
    else:
        found = read_runtime_session(data_dir)
        if found is None:
            raise RuntimeError(
                "No active JARVIS --gui session found. Run `uv run python -m jarvis.main --cli` "
                "for standalone mode, or start `--gui` first."
            )
        if not psutil.pid_exists(found.pid):
            clear_runtime_session(data_dir, expected_token=found.launch_token, pid=found.pid)
            raise RuntimeError(
                "Found stale JARVIS runtime session whose process exited. Removed stale lock; "
                "launch `--cli` standalone or restart `--gui`."
            )
        info = found

    try:
        async with httpx.AsyncClient(
            base_url=info.base_url,
            headers={"Authorization": f"Bearer {info.launch_token}"},
            timeout=probe_timeout,
        ) as client:
            resp = await client.get("/api/state")
            if resp.status_code != 200:
                raise RuntimeError(f"Control server returned HTTP {resp.status_code}")
    except Exception as exc:
        raise RuntimeError(f"Unable to reach JARVIS session at {info.base_url}: {exc}") from exc

    return info


__all__ = [
    "RUNTIME_SESSION_FILENAME",
    "RuntimeSessionInfo",
    "clear_runtime_session",
    "discover_runtime_session",
    "read_runtime_session",
    "runtime_session_path",
    "write_runtime_session",
]

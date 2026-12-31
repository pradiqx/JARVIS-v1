"""Native Chrome DevTools Protocol (CDP) browser automation engine and built-in tools."""

from __future__ import annotations

import asyncio
import contextlib
import importlib.util
import json
import os
import shutil
import socket
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol
from urllib.parse import quote, urlparse

import httpx
import structlog
import websockets
from pydantic import BaseModel, Field

from jarvis.config.settings import BrowserConfig, JarvisSettings
from jarvis.security.tiers import RiskTier
from jarvis.tools.base import BaseTool, ToolResult
from jarvis.tools.builtin.web_tools import (
    sanitize_bounded_text as sanitize_untrusted_text,
)
from jarvis.tools.builtin.web_tools import (
    verify_http_url_safety,
)

logger = structlog.get_logger(__name__)

_KEY_DEFINITIONS: dict[str, tuple[str, str, int]] = {
    "enter": ("Enter", "Enter", 13),
    "return": ("Enter", "Enter", 13),
    "tab": ("Tab", "Tab", 9),
    "escape": ("Escape", "Escape", 27),
    "esc": ("Escape", "Escape", 27),
    "backspace": ("Backspace", "Backspace", 8),
    "delete": ("Delete", "Delete", 46),
    "space": (" ", "Space", 32),
    "arrowup": ("ArrowUp", "ArrowUp", 38),
    "arrowdown": ("ArrowDown", "ArrowDown", 40),
    "arrowleft": ("ArrowLeft", "ArrowLeft", 37),
    "arrowright": ("ArrowRight", "ArrowRight", 39),
    "home": ("Home", "Home", 36),
    "end": ("End", "End", 35),
    "pageup": ("PageUp", "PageUp", 33),
    "pagedown": ("PageDown", "PageDown", 34),
}

_BLOCKED_SCHEMES = {"file", "javascript", "data", "vbscript", "chrome", "edge", "about"}


def _is_tcp_port_open(host: str, port: int, timeout: float = 0.25) -> bool:
    """Return True if a TCP listener is already accepting connections on host:port."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _pick_free_local_port(host: str = "127.0.0.1") -> int:
    """Allocate an available loopback TCP port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return int(sock.getsockname()[1])


def is_playwright_available() -> bool:
    """Return True if optional playwright package is installed in the environment."""
    return importlib.util.find_spec("playwright") is not None


def _is_basic_http_url(raw_url: str) -> str | None:
    """Return an error string if URL fails basic HTTP/HTTPS checks, else None."""
    cleaned = raw_url.strip()
    if not cleaned:
        return "Provide a non-empty URL."
    parsed = urlparse(cleaned)
    scheme = parsed.scheme.lower()
    if scheme in _BLOCKED_SCHEMES or scheme not in {"http", "https"}:
        return f"Blocked browser URL scheme '{scheme or 'empty'}'; only http/https allowed."
    if not parsed.hostname:
        return "URL must include a hostname."
    return None


@dataclass(frozen=True)
class BrowserTab:
    """Normalized representation of a browser page target."""

    target_id: str
    title: str
    url: str
    tab_type: str = "page"
    websocket_url: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "target_id": self.target_id,
            "title": sanitize_untrusted_text(self.title, max_len=300),
            "url": sanitize_untrusted_text(self.url, max_len=1000),
            "type": self.tab_type,
        }


class BrowserBackend(Protocol):
    """Injectable browser automation backend interface for CDP / Playwright / mocks."""

    async def peek_tabs(self) -> list[dict[str, Any]]:
        """Return open tabs if CDP is already reachable, without launching a browser."""
        async with self._lock:
            version = await self._cdp.get_version()
            if version is None:
                return []
            try:
                tabs = await self._cdp.list_targets()
            except Exception:
                return []
            if tabs and self._active_target_id is None:
                self._active_target_id = tabs[0].target_id
            return [
                {**tab.to_dict(), "active": tab.target_id == self._active_target_id} for tab in tabs
            ]

    async def list_tabs(self) -> list[dict[str, Any]]: ...

    async def new_tab(self, url: str = "about:blank") -> dict[str, Any]: ...

    async def switch_tab(self, target_id: str) -> dict[str, Any]: ...

    async def close_tab(self, target_id: str) -> dict[str, Any]: ...

    async def navigate(
        self,
        url: str,
        *,
        target_id: str | None = None,
        wait_until: str = "load",
    ) -> dict[str, Any]: ...

    async def inspect_dom(
        self,
        *,
        target_id: str | None = None,
        max_nodes: int = 50,
        selector: str | None = None,
        include_text: bool = True,
    ) -> dict[str, Any]: ...

    async def act(
        self,
        *,
        action: str,
        selector: str | None = None,
        text: str | None = None,
        value: str | None = None,
        key: str | None = None,
        scroll_y: int = 400,
        expression: str | None = None,
        allow_password_input: bool = False,
        target_id: str | None = None,
    ) -> dict[str, Any]: ...

    async def close(self) -> None: ...

    def status(self) -> dict[str, Any]: ...


class CDPSessionClient:
    """Async Chrome DevTools Protocol client over HTTP + WebSockets."""

    def __init__(
        self,
        *,
        host: str = "127.0.0.1",
        port: int = 9222,
        timeout_seconds: float = 20.0,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
        ws_connector: Callable[..., Any] | None = None,
    ) -> None:
        self._host = host
        self._port = port
        self._timeout = timeout_seconds
        self._http_client_factory = http_client_factory or (
            lambda: httpx.AsyncClient(timeout=min(timeout_seconds, 10.0))
        )
        self._ws_connector = ws_connector or (
            lambda url: websockets.connect(url, max_size=8 * 1024 * 1024, open_timeout=8.0)
        )
        self._msg_seq = 0

    @property
    def host(self) -> str:
        return self._host

    @property
    def port(self) -> int:
        return self._port

    def set_port(self, port: int) -> None:
        self._port = int(port)

    @property
    def base_url(self) -> str:
        return f"http://{self._host}:{self._port}"

    async def get_version(self) -> dict[str, Any] | None:
        """Probe CDP /json/version endpoint; returns metadata dict or None if closed."""
        try:
            async with self._http_client_factory() as client:
                resp = await client.get(
                    f"{self.base_url}/json/version",
                    timeout=min(self._timeout, 2.0),
                )
                if resp.status_code != 200:
                    return None
                data = resp.json()
                return data if isinstance(data, dict) else None
        except Exception:
            return None

    async def list_targets(self) -> list[BrowserTab]:
        """List open page tabs from CDP /json/list."""
        async with self._http_client_factory() as client:
            resp = await client.get(f"{self.base_url}/json/list")
            resp.raise_for_status()
            payload = resp.json()
        if not isinstance(payload, list):
            return []
        tabs: list[BrowserTab] = []
        for item in payload:
            if not isinstance(item, dict):
                continue
            tab_type = str(item.get("type", "page"))
            if tab_type != "page":
                continue
            tabs.append(
                BrowserTab(
                    target_id=str(item.get("id", "")),
                    title=str(item.get("title", "")),
                    url=str(item.get("url", "")),
                    tab_type=tab_type,
                    websocket_url=str(item.get("webSocketDebuggerUrl", "")),
                )
            )
        return tabs

    async def create_target(self, url: str = "about:blank") -> BrowserTab:
        """Open a new CDP page tab (uses PUT with GET fallback for Chrome/Edge versions)."""
        encoded = quote(url, safe=":/?&=#%+~,-_")
        endpoint = f"{self.base_url}/json/new?{encoded}"
        async with self._http_client_factory() as client:
            resp = await client.put(endpoint)
            if resp.status_code == 405:
                resp = await client.get(endpoint)
            resp.raise_for_status()
            item = resp.json()
        if not isinstance(item, dict):
            raise RuntimeError("Unexpected CDP /json/new response format.")
        return BrowserTab(
            target_id=str(item.get("id", "")),
            title=str(item.get("title", "")),
            url=str(item.get("url", url)),
            tab_type=str(item.get("type", "page")),
            websocket_url=str(item.get("webSocketDebuggerUrl", "")),
        )

    async def activate_target(self, target_id: str) -> None:
        """Bring a target tab to focus."""
        async with self._http_client_factory() as client:
            resp = await client.get(f"{self.base_url}/json/activate/{quote(target_id, safe='')}")
            if resp.status_code == 405:
                resp = await client.put(
                    f"{self.base_url}/json/activate/{quote(target_id, safe='')}"
                )
            resp.raise_for_status()

    async def close_target(self, target_id: str) -> None:
        """Close a target tab by ID."""
        async with self._http_client_factory() as client:
            resp = await client.get(f"{self.base_url}/json/close/{quote(target_id, safe='')}")
            if resp.status_code == 405:
                resp = await client.put(f"{self.base_url}/json/close/{quote(target_id, safe='')}")
            resp.raise_for_status()

    async def call_cdp(
        self,
        ws_url: str,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        rpc_timeout_s: float | None = None,
    ) -> dict[str, Any]:
        """Execute one CDP JSON-RPC method over a target WebSocket connection."""
        async with self._ws_connector(ws_url) as ws:
            return await self._send_rpc(ws, method, params or {}, rpc_timeout_s=rpc_timeout_s)

    async def run_session(
        self,
        ws_url: str,
        callback: Callable[[Any], Any],
    ) -> Any:
        """Open a CDP WebSocket connection and pass it to an async callback."""
        async with self._ws_connector(ws_url) as ws:
            return await callback(ws)

    async def send_on_ws(
        self,
        ws: Any,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        rpc_timeout_s: float | None = None,
    ) -> dict[str, Any]:
        return await self._send_rpc(ws, method, params or {}, rpc_timeout_s=rpc_timeout_s)

    async def _send_rpc(
        self,
        ws: Any,
        method: str,
        params: dict[str, Any],
        *,
        rpc_timeout_s: float | None = None,
    ) -> dict[str, Any]:
        self._msg_seq += 1
        msg_id = self._msg_seq
        payload = json.dumps({"id": msg_id, "method": method, "params": params})
        await ws.send(payload)
        deadline = rpc_timeout_s if rpc_timeout_s is not None else self._timeout

        async with asyncio.timeout(deadline):
            while True:
                raw = await ws.recv()
                if isinstance(raw, bytes):
                    raw = raw.decode("utf-8", errors="replace")
                msg = json.loads(raw)
                if not isinstance(msg, dict):
                    continue
                if msg.get("id") != msg_id:
                    # Skip asynchronous CDP events until our command ID replies.
                    continue
                if msg.get("error"):
                    err = msg["error"]
                    detail = err.get("message", str(err)) if isinstance(err, dict) else str(err)
                    raise RuntimeError(f"CDP {method} failed: {detail}")
                result = msg.get("result")
                return result if isinstance(result, dict) else {}


def find_chromium_executable(preferred: Literal["auto", "chrome", "edge"] = "auto") -> Path | None:
    """Locate local Chrome or Microsoft Edge executable on Windows without third-party binaries."""
    candidates: list[Path] = []
    chrome_candidates = [
        Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
        / "Google"
        / "Chrome"
        / "Application"
        / "chrome.exe",
        Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"))
        / "Google"
        / "Chrome"
        / "Application"
        / "chrome.exe",
        Path(os.environ.get("LOCALAPPDATA", ""))
        / "Google"
        / "Chrome"
        / "Application"
        / "chrome.exe",
    ]
    edge_candidates = [
        Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"))
        / "Microsoft"
        / "Edge"
        / "Application"
        / "msedge.exe",
        Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
        / "Microsoft"
        / "Edge"
        / "Application"
        / "msedge.exe",
    ]

    if preferred == "chrome":
        candidates.extend(chrome_candidates)
        candidates.extend(edge_candidates)
    elif preferred == "edge":
        candidates.extend(edge_candidates)
        candidates.extend(chrome_candidates)
    else:
        candidates.extend(chrome_candidates)
        candidates.extend(edge_candidates)

    for exe in ("chrome", "chrome.exe", "msedge", "msedge.exe"):
        found = shutil.which(exe)
        if found:
            candidates.append(Path(found))

    if os.name == "nt":
        with contextlib.suppress(Exception):
            import winreg

            order = (
                ("msedge.exe", "chrome.exe")
                if preferred == "edge"
                else ("chrome.exe", "msedge.exe")
            )
            for app_name in order:
                for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                    sub = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{app_name}"
                    try:
                        with winreg.OpenKey(root, sub) as key:
                            val, _ = winreg.QueryValueEx(key, "")
                            if val:
                                candidates.insert(0, Path(str(val)))
                    except OSError:
                        continue

    seen: set[str] = set()
    for candidate in candidates:
        key = str(candidate).lower()
        if key in seen:
            continue
        seen.add(key)
        if candidate.is_file():
            return candidate
    return None


def _sanitize_dom_payload(raw: dict[str, Any]) -> dict[str, Any]:
    """Sanitize untrusted DOM text and enforce password masking defense-in-depth."""
    controls_out: list[dict[str, Any]] = []
    for item in raw.get("controls") or []:
        if not isinstance(item, dict):
            continue
        input_type = str(item.get("type", "")).lower()
        raw_value = str(item.get("value", ""))
        safe_value = (
            "***" if input_type == "password" else sanitize_untrusted_text(raw_value, max_len=200)
        )
        controls_out.append(
            {
                "index": int(item.get("index", len(controls_out))),
                "tag": str(item.get("tag", "")).lower(),
                "role": sanitize_untrusted_text(str(item.get("role", "")), max_len=60),
                "name": sanitize_untrusted_text(str(item.get("name", "")), max_len=160),
                "id": sanitize_untrusted_text(str(item.get("id", "")), max_len=120),
                "type": input_type,
                "selector": str(item.get("selector", ""))[:260],
                "placeholder": sanitize_untrusted_text(
                    str(item.get("placeholder", "")), max_len=120
                ),
                "value": safe_value,
                "disabled": bool(item.get("disabled", False)),
            }
        )
    return {
        "url": sanitize_untrusted_text(str(raw.get("url", "")), max_len=1000),
        "title": sanitize_untrusted_text(str(raw.get("title", "")), max_len=300),
        "visible_text": sanitize_untrusted_text(str(raw.get("visible_text", "")), max_len=6000),
        "controls_count": len(controls_out),
        "controls": controls_out,
    }


def _build_inspect_js(*, selector: str | None, max_nodes: int, include_text: bool) -> str:
    root_expr = f"document.querySelector({json.dumps(selector)})" if selector else "document.body"
    return f"""(() => {{
        const root = ({root_expr}) || document.body || document.documentElement;
        const interactiveSel =
            'a[href], button, input, select, textarea, '
            + '[role="button"], [role="link"], [role="textbox"], [contenteditable="true"]';
        const rawNodes = root ? root.querySelectorAll(interactiveSel) : [];
        const nodes = Array.from(rawNodes).slice(0, {int(max_nodes)});
        function buildSelector(el) {{
            if (el.id) return '#' + CSS.escape(el.id);
            const name = el.getAttribute('name');
            if (name) return el.tagName.toLowerCase() + '[name=' + JSON.stringify(name) + ']';
            const aria = el.getAttribute('aria-label');
            if (aria) return el.tagName.toLowerCase() + '[aria-label=' + JSON.stringify(aria) + ']';
            const parts = [];
            let cur = el;
            while (cur && cur.nodeType === 1 && cur !== document.body && parts.length < 4) {{
                let tag = cur.tagName.toLowerCase();
                let idx = 1;
                let sib = cur.previousElementSibling;
                while (sib) {{
                    if (sib.tagName === cur.tagName) idx++;
                    sib = sib.previousElementSibling;
                }}
                parts.unshift(tag + ':nth-of-type(' + idx + ')');
                cur = cur.parentElement;
            }}
            return parts.join(' > ') || el.tagName.toLowerCase();
        }}
        const controls = nodes.map((el, i) => {{
            const t = (el.getAttribute('type') || el.type || '').toLowerCase();
            let val = '';
            if (t === 'password') {{
                val = '***';
            }} else if ('value' in el && el.value !== undefined && el.value !== null) {{
                val = String(el.value);
            }}
            const label = (
                el.getAttribute('aria-label')
                || el.innerText
                || el.textContent
                || el.getAttribute('placeholder')
                || el.getAttribute('title')
                || el.getAttribute('name')
                || ''
            ).trim().replace(/\\s+/g, ' ').slice(0, 160);
            return {{
                index: i,
                tag: el.tagName.toLowerCase(),
                role: el.getAttribute('role') || '',
                name: label,
                id: el.id || '',
                type: t,
                selector: buildSelector(el),
                placeholder: el.getAttribute('placeholder') || '',
                value: val,
                disabled: Boolean(el.disabled),
            }};
        }});
        const rawText = root ? String(root.innerText || root.textContent || '') : '';
        const text = {str(include_text).lower()}
            ? rawText.replace(/\\s+/g, ' ').trim().slice(0, 6000)
            : '';
        return {{
            url: location.href,
            title: document.title || '',
            visible_text: text,
            controls: controls,
        }};
    }})()"""


class BrowserSessionManager:
    """Manages an isolated Chrome/Edge CDP browser lifecycle and executes browser tools."""

    def __init__(
        self,
        settings: JarvisSettings,
        *,
        cdp_client: CDPSessionClient | None = None,
        process_launcher: Callable[[list[str]], subprocess.Popen[Any]] | None = None,
        executable_finder: Callable[[Literal["auto", "chrome", "edge"]], Path | None] | None = None,
    ) -> None:
        self._settings = settings
        self._config: BrowserConfig = settings.browser
        self._cdp = cdp_client or CDPSessionClient(
            port=self._config.cdp_port,
            timeout_seconds=self._config.navigation_timeout_seconds,
        )
        self._process_launcher = process_launcher or (
            lambda cmd: subprocess.Popen(  # noqa: S603 - discovered Chromium binary + fixed flags
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        )
        self._executable_finder = executable_finder or find_chromium_executable
        self._process: subprocess.Popen[Any] | None = None
        self._active_target_id: str | None = None
        self._lock = asyncio.Lock()
        self._last_executable: Path | None = None

    @property
    def profile_dir(self) -> Path:
        return self._settings.browser_profile_path

    def status(self) -> dict[str, Any]:
        running = self._process is not None and self._process.poll() is None
        return {
            "enabled": self._config.enabled,
            "cdp_port": self._config.cdp_port,
            "active_cdp_port": self._cdp.port,
            "headless": self._config.headless,
            "allow_local_urls": self._config.allow_local_urls,
            "profile_dir": str(self.profile_dir),
            "managed_process_running": running,
            "playwright_available": is_playwright_available(),
            "active_target_id": self._active_target_id,
            "executable": str(self._last_executable) if self._last_executable else None,
        }

    async def _ensure_browser_ready(self) -> None:
        if not self._config.enabled:
            raise RuntimeError("Browser automation is disabled in configuration.")
        version = await self._cdp.get_version()
        if version is not None:
            return

        if self._process is not None and self._process.poll() is None:
            # Already starting; wait briefly for debug endpoint.
            for _ in range(40):
                if await self._cdp.get_version() is not None:
                    return
                await asyncio.sleep(0.15)

        host = self._cdp.host
        if self._cdp.port != self._config.cdp_port:
            self._cdp.set_port(self._config.cdp_port)
            if await self._cdp.get_version() is not None:
                return

        exe = self._executable_finder(self._config.preferred_browser)
        if exe is None:
            raise RuntimeError(
                "Could not locate Google Chrome or Microsoft Edge for CDP automation."
            )
        launch_port = self._cdp.port
        if await asyncio.to_thread(_is_tcp_port_open, host, launch_port):
            fallback_port = await asyncio.to_thread(_pick_free_local_port, host)
            logger.info(
                "cdp_port_in_use_selecting_fallback",
                configured_port=self._config.cdp_port,
                occupied_port=launch_port,
                fallback_port=fallback_port,
            )
            launch_port = fallback_port
            self._cdp.set_port(launch_port)

        self._last_executable = exe
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        cmd = [
            str(exe),
            f"--remote-debugging-port={launch_port}",
            f"--user-data-dir={self.profile_dir}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-background-networking",
            "--remote-allow-origins=*",
        ]
        if self._config.headless:
            cmd.extend(["--headless=new", "--disable-gpu"])
        cmd.append("about:blank")

        logger.info("launching_cdp_browser", executable=str(exe), port=launch_port)
        self._process = self._process_launcher(cmd)

        for _ in range(65):
            if await self._cdp.get_version() is not None:
                return
            if self._process.poll() is not None:
                break
            await asyncio.sleep(0.15)
        exit_code = self._process.poll()
        if launch_port != self._config.cdp_port:
            self._cdp.set_port(self._config.cdp_port)
        suffix = f" (process exited with code {exit_code})" if exit_code is not None else ""
        raise RuntimeError(
            f"Browser started from '{exe}' did not expose CDP on {host}:{launch_port}{suffix}."
        )

    async def _resolve_target(self, target_id: str | None = None) -> BrowserTab:
        await self._ensure_browser_ready()
        tabs = await self._cdp.list_targets()
        if not tabs:
            created = await self._cdp.create_target("about:blank")
            self._active_target_id = created.target_id
            tabs = await self._cdp.list_targets() or [created]

        chosen_id = target_id or self._active_target_id
        if chosen_id:
            for tab in tabs:
                if tab.target_id == chosen_id:
                    self._active_target_id = tab.target_id
                    return tab
            if target_id is not None:
                raise LookupError(f"Browser tab '{target_id}' not found.")

        self._active_target_id = tabs[0].target_id
        return tabs[0]

    async def peek_tabs(self) -> list[dict[str, Any]]:
        """Return open tabs if CDP is already reachable, without launching a browser."""
        async with self._lock:
            version = await self._cdp.get_version()
            if version is None:
                return []
            try:
                tabs = await self._cdp.list_targets()
            except Exception:
                return []
            if tabs and self._active_target_id is None:
                self._active_target_id = tabs[0].target_id
            return [
                {**tab.to_dict(), "active": tab.target_id == self._active_target_id} for tab in tabs
            ]

    async def list_tabs(self) -> list[dict[str, Any]]:
        async with self._lock:
            await self._ensure_browser_ready()
            tabs = await self._cdp.list_targets()
            if tabs and self._active_target_id is None:
                self._active_target_id = tabs[0].target_id
            return [
                {**tab.to_dict(), "active": tab.target_id == self._active_target_id} for tab in tabs
            ]

    async def new_tab(self, url: str = "about:blank") -> dict[str, Any]:
        clean_url = url.strip() or "about:blank"
        if clean_url != "about:blank":
            err = await verify_http_url_safety(clean_url, allow_local=self._config.allow_local_urls)
            if err is not None:
                raise ValueError(err)
        async with self._lock:
            await self._ensure_browser_ready()
            created = await self._cdp.create_target(clean_url)
            self._active_target_id = created.target_id
            return {**created.to_dict(), "active": True}

    async def switch_tab(self, target_id: str) -> dict[str, Any]:
        async with self._lock:
            tab = await self._resolve_target(target_id)
            await self._cdp.activate_target(tab.target_id)
            self._active_target_id = tab.target_id
            return {**tab.to_dict(), "active": True}

    async def close_tab(self, target_id: str) -> dict[str, Any]:
        async with self._lock:
            tab = await self._resolve_target(target_id)
            await self._cdp.close_target(tab.target_id)
            if self._active_target_id == tab.target_id:
                remaining = [
                    t for t in await self._cdp.list_targets() if t.target_id != tab.target_id
                ]
                self._active_target_id = remaining[0].target_id if remaining else None
            return {"closed_target_id": tab.target_id}

    async def navigate(
        self,
        url: str,
        *,
        target_id: str | None = None,
        wait_until: str = "load",
    ) -> dict[str, Any]:
        clean_url = url.strip()
        err = await verify_http_url_safety(clean_url, allow_local=self._config.allow_local_urls)
        if err is not None:
            raise ValueError(err)
        async with self._lock:
            tab = await self._resolve_target(target_id)
            if not tab.websocket_url:
                raise RuntimeError(
                    f"Target '{tab.target_id}' does not expose webSocketDebuggerUrl."
                )

            async def _nav(ws: Any) -> dict[str, Any]:
                await self._cdp.send_on_ws(ws, "Page.enable")
                nav_res = await self._cdp.send_on_ws(ws, "Page.navigate", {"url": clean_url})
                if nav_res.get("errorText"):
                    raise RuntimeError(f"Navigation error: {nav_res['errorText']}")
                ready_target = (
                    ("interactive", "complete")
                    if wait_until == "domcontentloaded"
                    else ("complete",)
                )
                state_expr = (
                    "({readyState: document.readyState, "
                    "url: location.href, title: document.title || ''})"
                )
                for _ in range(80):
                    eval_res = await self._cdp.send_on_ws(
                        ws,
                        "Runtime.evaluate",
                        {"expression": state_expr, "returnByValue": True},
                    )
                    val = (eval_res.get("result") or {}).get("value") or {}
                    if val.get("readyState") in ready_target:
                        return val
                    await asyncio.sleep(0.15)
                eval_res = await self._cdp.send_on_ws(
                    ws,
                    "Runtime.evaluate",
                    {"expression": state_expr, "returnByValue": True},
                )
                return (eval_res.get("result") or {}).get("value") or {
                    "url": clean_url,
                    "title": "",
                }

            state = await self._cdp.run_session(tab.websocket_url, _nav)
            return {
                "target_id": tab.target_id,
                "url": sanitize_untrusted_text(str(state.get("url", clean_url)), max_len=1000),
                "title": sanitize_untrusted_text(str(state.get("title", "")), max_len=300),
                "ready_state": str(state.get("readyState", "")),
            }

    async def inspect_dom(
        self,
        *,
        target_id: str | None = None,
        max_nodes: int = 50,
        selector: str | None = None,
        include_text: bool = True,
    ) -> dict[str, Any]:
        capped_nodes = max(1, min(max_nodes, self._config.max_dom_nodes))
        async with self._lock:
            tab = await self._resolve_target(target_id)
            if not tab.websocket_url:
                raise RuntimeError(
                    f"Target '{tab.target_id}' does not expose webSocketDebuggerUrl."
                )
            js = _build_inspect_js(
                selector=selector, max_nodes=capped_nodes, include_text=include_text
            )
            res = await self._cdp.call_cdp(
                tab.websocket_url,
                "Runtime.evaluate",
                {"expression": js, "returnByValue": True},
            )
            if res.get("exceptionDetails"):
                detail = (res["exceptionDetails"] or {}).get("text") or "JS exception"
                raise RuntimeError(f"DOM inspection failed: {detail}")
            val = (res.get("result") or {}).get("value")
            if not isinstance(val, dict):
                raise RuntimeError("DOM inspection returned empty result.")
            return {"target_id": tab.target_id, **_sanitize_dom_payload(val)}

    async def act(
        self,
        *,
        action: str,
        selector: str | None = None,
        text: str | None = None,
        value: str | None = None,
        key: str | None = None,
        scroll_y: int = 400,
        expression: str | None = None,
        allow_password_input: bool = False,
        target_id: str | None = None,
    ) -> dict[str, Any]:
        async with self._lock:
            tab = await self._resolve_target(target_id)
            if not tab.websocket_url:
                raise RuntimeError(
                    f"Target '{tab.target_id}' does not expose webSocketDebuggerUrl."
                )

            async def _exec(ws: Any) -> dict[str, Any]:
                if action == "scroll":
                    scroll_expr = (
                        f"(() => {{ window.scrollBy(0, {int(scroll_y)}); "
                        "return {scrollX: window.scrollX, scrollY: window.scrollY}; })()"
                    )
                    res = await self._cdp.send_on_ws(
                        ws,
                        "Runtime.evaluate",
                        {"expression": scroll_expr, "returnByValue": True},
                    )
                    pos = (res.get("result") or {}).get("value") or {}
                    return {"action": "scroll", **pos}

                if action == "press_key":
                    if key is None:
                        raise ValueError("Missing key for press_key.")
                    k_lower = key.strip().lower()
                    k_name, code, vk = _KEY_DEFINITIONS.get(
                        k_lower,
                        (key, key if len(key) > 1 else f"Key{key.upper()}", 0),
                    )
                    await self._cdp.send_on_ws(
                        ws,
                        "Input.dispatchKeyEvent",
                        {
                            "type": "keyDown",
                            "key": k_name,
                            "code": code,
                            "windowsVirtualKeyCode": vk,
                        },
                    )
                    await self._cdp.send_on_ws(
                        ws,
                        "Input.dispatchKeyEvent",
                        {
                            "type": "keyUp",
                            "key": k_name,
                            "code": code,
                            "windowsVirtualKeyCode": vk,
                        },
                    )
                    return {"action": "press_key", "key": k_name}

                if action == "evaluate_read":
                    if expression is None:
                        raise ValueError("Missing expression for evaluate_read.")
                    res = await self._cdp.send_on_ws(
                        ws,
                        "Runtime.evaluate",
                        {"expression": expression, "returnByValue": True},
                    )
                    if res.get("exceptionDetails"):
                        raise RuntimeError("evaluate_read threw a JavaScript exception.")
                    raw_val = (res.get("result") or {}).get("value")
                    return {
                        "action": "evaluate_read",
                        "value": sanitize_untrusted_text(
                            json.dumps(raw_val, ensure_ascii=False)
                            if isinstance(raw_val, (dict, list))
                            else str(raw_val),
                            max_len=4000,
                        ),
                    }

                if selector is None:
                    raise ValueError(f"Missing selector for '{action}'.")
                sel_json = json.dumps(selector)

                if action == "click":
                    locate_js = f"""(() => {{
                        const el = document.querySelector({sel_json});
                        if (!el) return {{found: false}};
                        el.scrollIntoView({{block: 'center', inline: 'center'}});
                        const r = el.getBoundingClientRect();
                        return {{
                            found: true,
                            x: r.left + r.width / 2,
                            y: r.top + r.height / 2,
                            w: r.width,
                            h: r.height
                        }};
                    }})()"""
                    res = await self._cdp.send_on_ws(
                        ws,
                        "Runtime.evaluate",
                        {"expression": locate_js, "returnByValue": True},
                    )
                    info = (res.get("result") or {}).get("value") or {}
                    if not info.get("found"):
                        raise LookupError(f"Selector not found: {selector}")
                    if float(info.get("w", 0)) > 0 and float(info.get("h", 0)) > 0:
                        cx = float(info["x"])
                        cy = float(info["y"])
                        for event_type in ("mouseMoved", "mousePressed", "mouseReleased"):
                            await self._cdp.send_on_ws(
                                ws,
                                "Input.dispatchMouseEvent",
                                {
                                    "type": event_type,
                                    "x": cx,
                                    "y": cy,
                                    "button": "left" if event_type != "mouseMoved" else "none",
                                    "clickCount": 1 if event_type != "mouseMoved" else 0,
                                },
                            )
                    else:
                        await self._cdp.send_on_ws(
                            ws,
                            "Runtime.evaluate",
                            {
                                "expression": f"document.querySelector({sel_json}).click()",
                                "returnByValue": True,
                            },
                        )
                    return {"action": "click", "selector": selector}

                if action == "type":
                    if text is None:
                        raise ValueError("Missing text for type action.")
                    prep_js = f"""(() => {{
                        const el = document.querySelector({sel_json});
                        if (!el) return {{found: false}};
                        const t = (el.getAttribute('type') || el.type || '').toLowerCase();
                        return {{
                            found: true,
                            isPassword: t === 'password',
                            tag: el.tagName.toLowerCase()
                        }};
                    }})()"""
                    prep_res = await self._cdp.send_on_ws(
                        ws,
                        "Runtime.evaluate",
                        {"expression": prep_js, "returnByValue": True},
                    )
                    prep = (prep_res.get("result") or {}).get("value") or {}
                    if not prep.get("found"):
                        raise LookupError(f"Selector not found: {selector}")
                    if prep.get("isPassword") and not allow_password_input:
                        raise PermissionError(
                            "Blocked typing into password input without allow_password_input=True."
                        )
                    focus_js = f"""(() => {{
                        const el = document.querySelector({sel_json});
                        el.scrollIntoView({{block: 'center', inline: 'center'}});
                        el.focus();
                        if ('value' in el) el.value = '';
                        return true;
                    }})()"""
                    await self._cdp.send_on_ws(
                        ws,
                        "Runtime.evaluate",
                        {"expression": focus_js, "returnByValue": True},
                    )
                    await self._cdp.send_on_ws(ws, "Input.insertText", {"text": text})
                    sync_js = f"""(() => {{
                        const el = document.querySelector({sel_json});
                        if (el) {{
                            el.dispatchEvent(new Event('input', {{bubbles: true}}));
                            el.dispatchEvent(new Event('change', {{bubbles: true}}));
                        }}
                        return true;
                    }})()"""
                    await self._cdp.send_on_ws(
                        ws,
                        "Runtime.evaluate",
                        {"expression": sync_js, "returnByValue": True},
                    )
                    return {
                        "action": "type",
                        "selector": selector,
                        "typed_chars": len(text),
                        "redacted": bool(prep.get("isPassword")),
                    }

                if action == "select_option":
                    opt_val = value if value is not None else (text or "")
                    sel_op_js = f"""(() => {{
                        const el = document.querySelector({sel_json});
                        if (!el) return {{found: false}};
                        const target = {json.dumps(opt_val)};
                        let matched = false;
                        for (const opt of Array.from(el.options || [])) {{
                            if (opt.value === target || opt.text.trim() === target) {{
                                el.value = opt.value;
                                matched = true;
                                break;
                            }}
                        }}
                        if (!matched) return {{found: true, matched: false}};
                        el.dispatchEvent(new Event('input', {{bubbles: true}}));
                        el.dispatchEvent(new Event('change', {{bubbles: true}}));
                        return {{found: true, matched: true, value: String(el.value)}};
                    }})()"""
                    res = await self._cdp.send_on_ws(
                        ws,
                        "Runtime.evaluate",
                        {"expression": sel_op_js, "returnByValue": True},
                    )
                    info = (res.get("result") or {}).get("value") or {}
                    if not info.get("found"):
                        raise LookupError(f"Selector not found: {selector}")
                    if not info.get("matched"):
                        raise ValueError(f"Option '{opt_val}' not found in '{selector}'.")
                    return {
                        "action": "select_option",
                        "selector": selector,
                        "value": sanitize_untrusted_text(str(info.get("value", "")), max_len=200),
                    }

                raise ValueError(f"Unsupported browser action: {action}")

            result = await self._cdp.run_session(tab.websocket_url, _exec)
            return {"target_id": tab.target_id, **result}

    async def close(self) -> None:
        """Close any browser subprocess spawned and owned by this manager."""
        proc = self._process
        self._process = None
        if proc is not None and proc.poll() is None:
            with contextlib.suppress(Exception):
                proc.terminate()
            for _ in range(15):
                if proc.poll() is not None:
                    break
                await asyncio.sleep(0.1)
            if proc.poll() is None:
                with contextlib.suppress(Exception):
                    proc.kill()
        self._cdp.set_port(self._config.cdp_port)


# ---------------------------------------------------------------------------
# Built-In Browser Tools (4 Core Tools)
# ---------------------------------------------------------------------------


class BrowserTabsArgs(BaseModel):
    """Arguments accepted by browser_tabs."""

    action: Literal["list", "new_tab", "switch_tab", "close_tab"] = Field(
        default="list",
        description=(
            "Tab action: 'list' (Tier 1 SAFE) or 'new_tab'/'switch_tab'/'close_tab' (Tier 2)."
        ),
    )
    url: str | None = Field(
        default=None,
        description="Optional HTTP/HTTPS URL for action='new_tab' (defaults to about:blank).",
    )
    target_id: str | None = Field(
        default=None,
        description="Target tab ID for 'switch_tab' or 'close_tab'.",
    )


class BrowserTabsTool(BaseTool):
    """List, open, switch, or close browser tabs in JARVIS's isolated Chrome/Edge profile."""

    name = "browser_tabs"
    description = (
        "List open browser tabs (`Tier 1 SAFE`), or open/switch/close tabs in JARVIS's isolated "
        "Chrome/Edge CDP browser profile (`Tier 2 CONFIRM`)."
    )
    risk_tier = RiskTier.CONFIRM
    args_schema = BrowserTabsArgs
    untrusted_external_output = True

    def __init__(self, backend: BrowserBackend) -> None:
        self._backend = backend

    def effective_risk_tier(self, args: BrowserTabsArgs) -> RiskTier:
        return RiskTier.SAFE if args.action == "list" else RiskTier.CONFIRM

    def validate_safety(self, args: BrowserTabsArgs) -> str | None:
        if args.action == "new_tab" and args.url and args.url.strip() != "about:blank":
            return _is_basic_http_url(args.url)
        if args.action in {"switch_tab", "close_tab"} and not (
            args.target_id and args.target_id.strip()
        ):
            return f"Provide 'target_id' for action='{args.action}'."
        return None

    async def execute(self, args: BrowserTabsArgs) -> ToolResult:
        try:
            if args.action == "list":
                tabs = await self._backend.list_tabs()
                return ToolResult(success=True, data={"count": len(tabs), "tabs": tabs})
            if args.action == "new_tab":
                tab = await self._backend.new_tab(args.url or "about:blank")
                return ToolResult(success=True, data=tab)
            if args.action == "switch_tab":
                if args.target_id is None:
                    raise ValueError("Missing target_id for switch_tab.")
                tab = await self._backend.switch_tab(args.target_id.strip())
                return ToolResult(success=True, data=tab)
            if args.target_id is None:
                raise ValueError("Missing target_id for close_tab.")
            closed = await self._backend.close_tab(args.target_id.strip())
            return ToolResult(success=True, data=closed)
        except Exception as exc:
            return ToolResult(success=False, error=str(exc))


class BrowserNavigateArgs(BaseModel):
    """Arguments accepted by browser_navigate."""

    url: str = Field(..., min_length=1, description="HTTP or HTTPS URL to navigate to.")
    target_id: str | None = Field(
        default=None, description="Optional tab target_id (uses active tab when omitted)."
    )
    wait_until: Literal["load", "domcontentloaded"] = Field(
        default="load",
        description="Wait condition after starting navigation.",
    )


class BrowserNavigateTool(BaseTool):
    """Navigate the active CDP browser tab to an SSRF-verified URL."""

    name = "browser_navigate"
    description = (
        "Navigate the active browser tab to an HTTP/HTTPS URL and wait for load (`Tier 2 CONFIRM`)."
    )
    risk_tier = RiskTier.CONFIRM
    args_schema = BrowserNavigateArgs
    untrusted_external_output = True

    def __init__(self, backend: BrowserBackend) -> None:
        self._backend = backend

    def validate_safety(self, args: BrowserNavigateArgs) -> str | None:
        return _is_basic_http_url(args.url)

    async def execute(self, args: BrowserNavigateArgs) -> ToolResult:
        try:
            res = await self._backend.navigate(
                args.url.strip(),
                target_id=args.target_id,
                wait_until=args.wait_until,
            )
            return ToolResult(success=True, data=res)
        except Exception as exc:
            return ToolResult(success=False, error=str(exc))


class BrowserInspectDomArgs(BaseModel):
    """Arguments accepted by browser_inspect_dom."""

    target_id: str | None = Field(
        default=None, description="Optional tab target_id (uses active tab when omitted)."
    )
    selector: str | None = Field(
        default=None, description="Optional CSS container selector to scope DOM inspection."
    )
    max_nodes: int = Field(
        default=50, ge=1, le=200, description="Maximum interactive controls to return."
    )
    include_text: bool = Field(
        default=True, description="Include sanitized visible page text summary."
    )


class BrowserInspectDomTool(BaseTool):
    """Inspect visible text and interactive DOM selectors in the active browser tab."""

    name = "browser_inspect_dom"
    description = (
        "Read visible text and interactive CSS selectors (buttons, links, inputs) from the active "
        "browser tab with password masking and prompt-injection sanitization (`Tier 1 SAFE`)."
    )
    risk_tier = RiskTier.SAFE
    args_schema = BrowserInspectDomArgs
    untrusted_external_output = True

    def __init__(self, backend: BrowserBackend) -> None:
        self._backend = backend

    async def execute(self, args: BrowserInspectDomArgs) -> ToolResult:
        try:
            res = await self._backend.inspect_dom(
                target_id=args.target_id,
                max_nodes=args.max_nodes,
                selector=args.selector,
                include_text=args.include_text,
            )
            return ToolResult(success=True, data=res)
        except Exception as exc:
            return ToolResult(success=False, error=str(exc))


class BrowserActArgs(BaseModel):
    """Arguments accepted by browser_act."""

    action: Literal[
        "click",
        "type",
        "select_option",
        "press_key",
        "scroll",
        "evaluate_read",
    ] = Field(..., description="Interactive browser action to perform.")
    selector: str | None = Field(
        default=None, description="CSS selector for click, type, or select_option."
    )
    text: str | None = Field(
        default=None, max_length=4000, description="Text to type for action='type'."
    )
    value: str | None = Field(
        default=None, description="Option value or visible text for action='select_option'."
    )
    key: str | None = Field(
        default=None, description="Key name for action='press_key' (e.g. 'Enter', 'Tab', 'Escape')."
    )
    scroll_y: int = Field(
        default=400, ge=-5000, le=5000, description="Vertical pixels for action='scroll'."
    )
    expression: str | None = Field(
        default=None,
        max_length=1000,
        description="Read-only JS expression for action='evaluate_read'.",
    )
    allow_password_input: bool = Field(
        default=False,
        description="Must be explicitly True when typing into <input type='password'>.",
    )
    target_id: str | None = Field(
        default=None, description="Optional tab target_id (uses active tab when omitted)."
    )


class BrowserActTool(BaseTool):
    """Click, type, select options, press keys, or scroll inside the active browser tab."""

    name = "browser_act"
    description = (
        "Interact with elements in the active browser tab by CSS selector (`click`, `type`, "
        "`select_option`, `press_key`, `scroll`, `evaluate_read`) (`Tier 2 CONFIRM`)."
    )
    risk_tier = RiskTier.CONFIRM
    args_schema = BrowserActArgs
    untrusted_external_output = True

    def __init__(self, backend: BrowserBackend) -> None:
        self._backend = backend

    def summarize_call(self, args: BrowserActArgs) -> str:
        if args.action == "type":
            preview = "[REDACTED]" if args.allow_password_input else f"{len(args.text or '')} chars"
            return f"browser_act(type selector={args.selector!r}, text={preview})"
        if args.action == "click":
            return f"browser_act(click selector={args.selector!r})"
        if args.action == "press_key":
            return f"browser_act(press_key key={args.key!r})"
        if args.action == "scroll":
            return f"browser_act(scroll y={args.scroll_y})"
        return f"browser_act({args.action})"

    def validate_safety(self, args: BrowserActArgs) -> str | None:
        if args.action in {"click", "type", "select_option"} and not (
            args.selector and args.selector.strip()
        ):
            return f"Provide CSS 'selector' for action='{args.action}'."
        if args.action == "type" and args.text is None:
            return "Provide 'text' for action='type'."
        if args.action == "select_option" and args.value is None and args.text is None:
            return "Provide 'value' for action='select_option'."
        if args.action == "press_key" and not (args.key and args.key.strip()):
            return "Provide 'key' for action='press_key'."
        if args.action == "evaluate_read" and not (args.expression and args.expression.strip()):
            return "Provide 'expression' for action='evaluate_read'."
        return None

    async def execute(self, args: BrowserActArgs) -> ToolResult:
        try:
            res = await self._backend.act(
                action=args.action,
                selector=args.selector.strip() if args.selector else None,
                text=args.text,
                value=args.value,
                key=args.key.strip() if args.key else None,
                scroll_y=args.scroll_y,
                expression=args.expression,
                allow_password_input=args.allow_password_input,
                target_id=args.target_id,
            )
            return ToolResult(success=True, data=res)
        except Exception as exc:
            return ToolResult(success=False, error=str(exc))


def build_browser_tools(backend: BrowserBackend) -> Sequence[BaseTool]:
    """Instantiate the 4 built-in browser automation tools backed by a shared backend."""
    return [
        BrowserTabsTool(backend),
        BrowserNavigateTool(backend),
        BrowserInspectDomTool(backend),
        BrowserActTool(backend),
    ]


__all__ = [
    "BrowserActArgs",
    "BrowserActTool",
    "BrowserBackend",
    "BrowserInspectDomArgs",
    "BrowserInspectDomTool",
    "BrowserNavigateArgs",
    "BrowserNavigateTool",
    "BrowserSessionManager",
    "BrowserTab",
    "BrowserTabsArgs",
    "BrowserTabsTool",
    "CDPSessionClient",
    "build_browser_tools",
    "find_chromium_executable",
    "is_playwright_available",
]

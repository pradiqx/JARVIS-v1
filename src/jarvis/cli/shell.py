"""Interactive plain-text `--cli` Control Shell and one-shot subcommand runner."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import sys
import threading
from collections import deque
from collections.abc import Callable
from typing import Any

from jarvis.audio import AudioCapture, AudioPlayback, EchoGuardMode
from jarvis.brain import GeminiLiveEngine, SessionManager
from jarvis.cli.client import ControlClient
from jarvis.cli.discovery import discover_runtime_session
from jarvis.cli.dispatcher import CliControlDispatcher
from jarvis.cli.formatters import strip_ansi
from jarvis.cli.prompts import (
    format_confirmation_banner,
    parse_confirmation_answer,
    prompt_confirmation,
)
from jarvis.config.settings import JarvisSettings
from jarvis.core import EventBus


def _build_standalone_session(
    settings: JarvisSettings,
    *,
    voice: bool = False,
    half_duplex: bool = False,
    start_offline: bool = False,
    echo_guard_mode: EchoGuardMode | None = None,
) -> SessionManager:
    if echo_guard_mode is not None:
        settings.audio.echo_guard_mode = echo_guard_mode
    elif half_duplex:
        settings.audio.echo_guard_mode = "half_duplex"
    settings.web.enabled = False
    bus = EventBus()
    engine = GeminiLiveEngine(settings, event_bus=bus)
    capture = AudioCapture(settings.audio, event_bus=bus)
    playback = AudioPlayback(settings.audio, event_bus=bus)
    return SessionManager(
        settings=settings,
        event_bus=bus,
        engine=engine,
        capture=capture,
        playback=playback,
        text_only=not voice,
        start_offline=start_offline,
        enable_web_panel=False,
    )


async def _open_cli_client(
    *,
    settings: JarvisSettings,
    attach: bool,
    attach_url: str | None,
    token: str | None,
    serve_web: bool,
    voice: bool,
    half_duplex: bool,
    start_sleeping: bool | None,
    start_offline: bool,
    enable_vision: bool,
    echo_guard_mode: EchoGuardMode | None,
    session_manager: SessionManager | None,
    is_one_shot: bool,
) -> tuple[ControlClient, SessionManager | None, bool]:
    """Connect in Attach or Standalone mode, returning `(client, owned_mgr, awake_ready)`."""
    if attach or (attach_url and attach_url.strip()):
        remote = await discover_runtime_session(
            settings.data_path,
            attach_url=attach_url,
            token=token,
        )
        client = ControlClient(
            mode="attach",
            remote_info=remote,
            enable_telemetry_loop=False,
        )
        await client.open()
        return client, None, True

    owned_mgr = session_manager is None
    mgr = session_manager or _build_standalone_session(
        settings,
        voice=voice and not is_one_shot,
        half_duplex=half_duplex,
        start_offline=start_offline,
        echo_guard_mode=echo_guard_mode,
    )
    default_sleep = (
        True if (start_sleeping is None and not voice and not start_offline) else start_sleeping
    )
    await mgr.start(start_sleeping=default_sleep)
    if enable_vision and mgr.state.value != "sleeping":
        with contextlib.suppress(Exception):
            await mgr.vision_controller.enable(reason="cli_startup")

    srv_mod = __import__("jarvis.web.server", fromlist=["WebControlServer"])
    srv = srv_mod.WebControlServer(mgr, record_runtime_file=bool(serve_web))
    client = ControlClient(
        mode="standalone",
        web_server=srv,
        serve_web=bool(serve_web),
        enable_telemetry_loop=not is_one_shot,
    )
    await client.open()
    return client, (mgr if owned_mgr else None), False


class CliControlShell:
    """Scrolling plain-ASCII interactive control shell over ControlClient."""

    def __init__(
        self,
        client: ControlClient,
        *,
        json_mode: bool = False,
        printer: Callable[[str], None] = print,
        input_fn: Callable[[str], str] | None = None,
        enable_stdin: bool = True,
    ) -> None:
        self._client = client
        self._printer = printer
        self._enable_stdin = enable_stdin
        self._running = False
        self._stop_event = asyncio.Event()
        self._raw_queue: asyncio.Queue[str] = asyncio.Queue()
        self._cmd_queue: asyncio.Queue[str] = asyncio.Queue()
        self._confirm_queue: deque[dict[str, Any]] = deque()
        self._active_confirm: dict[str, Any] | None = None
        self._line_waiter: asyncio.Future[str] | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._active_stream_speaker: str | None = None

        reader = input_fn or self._blocking_shell_input
        self._dispatcher = CliControlDispatcher(
            client,
            json_mode=json_mode,
            printer=self._emit_clean,
            input_fn=reader,
        )

    def _emit_clean(self, text: str) -> None:
        self._close_stream_line()
        self._printer(strip_ansi(text))

    def _close_stream_line(self) -> None:
        if self._active_stream_speaker is not None:
            self._printer("")
            self._active_stream_speaker = None

    def _blocking_shell_input(self, prompt_text: str) -> str:
        """Read next line synchronously on worker thread via the single stdin router."""
        if prompt_text:
            self._emit_clean(prompt_text.rstrip())
        if self._loop is None:
            raise RuntimeError("CLI shell event loop is not running.")
        fut = asyncio.run_coroutine_threadsafe(self._await_next_line(), self._loop)
        return fut.result()

    async def _await_next_line(self) -> str:
        if self._loop is None:
            raise RuntimeError("CLI shell event loop is not running.")
        waiter: asyncio.Future[str] = self._loop.create_future()
        self._line_waiter = waiter
        try:
            return await waiter
        finally:
            if self._line_waiter is waiter:
                self._line_waiter = None

    def feed_line(self, line: str) -> None:
        """Inject a command or approval line deterministically (tests & programmatic drivers)."""
        if self._loop is not None and not self._loop.is_closed():
            self._loop.call_soon_threadsafe(self._raw_queue.put_nowait, line)
        else:
            self._raw_queue.put_nowait(line)

    def _start_stdin_thread(self, loop: asyncio.AbstractEventLoop) -> None:
        if hasattr(sys.stdin, "reconfigure"):
            with contextlib.suppress(Exception):
                sys.stdin.reconfigure(encoding="utf-8", errors="replace")

        def _reader() -> None:
            while self._running:
                try:
                    line = sys.stdin.readline()
                except Exception:
                    break
                if not line:
                    self.feed_line("quit")
                    break
                self.feed_line(line)

        threading.Thread(target=_reader, name="jarvis-cli-stdin", daemon=True).start()

    async def _resolve_active_confirmation(self, raw_line: str) -> None:
        req = self._active_confirm
        if req is None:
            return
        rid = str(req.get("request_id") or "")
        verdict = parse_confirmation_answer(raw_line, req)
        self._active_confirm = None
        await self._client.resolve_confirmation(rid, verdict)
        self._pump_next_confirmation()

    async def _stdin_router(self) -> None:
        while self._running:
            line = await self._raw_queue.get()
            if not self._running:
                break
            if self._line_waiter is not None and not self._line_waiter.done():
                self._line_waiter.set_result(line)
                continue
            if self._active_confirm is not None:
                await self._resolve_active_confirmation(line)
                continue
            self._cmd_queue.put_nowait(line)

    async def _event_pump(self) -> None:
        async for pkt in self._client.events():
            ptype = pkt.type
            payload = pkt.payload
            if ptype == "transcript":
                spk = "You" if payload.get("speaker") == "user" else "JARVIS"
                txt = strip_ansi(str(payload.get("text") or ""))
                is_final = bool(payload.get("is_final", True))
                if not is_final:
                    if self._active_stream_speaker != spk:
                        self._close_stream_line()
                        self._active_stream_speaker = spk
                        sys.stdout.write(f"[{spk}] ")
                    sys.stdout.write(txt)
                    sys.stdout.flush()
                else:
                    if self._active_stream_speaker == spk:
                        sys.stdout.write("\n")
                        sys.stdout.flush()
                        self._active_stream_speaker = None
                    else:
                        self._emit_clean(f"[{spk}] {txt}")
            elif ptype == "state":
                st = payload.get("state")
                if st:
                    self._emit_clean(f"[STATE] {st}")
            elif ptype in {"alert", "reminder"}:
                msg = str(payload.get("message") or payload.get("title") or "")
                lvl = str(payload.get("level") or "info").upper()
                if msg:
                    self._emit_clean(f"[{lvl}] {msg}")
            elif ptype == "tool_req":
                self._emit_clean(
                    f"[TOOL] {payload.get('tool_name')} ({payload.get('risk_tier')})..."
                )
            elif ptype == "tool_res":
                ok = "OK" if payload.get("success") else "FAILED"
                self._emit_clean(
                    f"[TOOL] {payload.get('tool_name')} -> {ok}: {payload.get('summary')}"
                )
            elif ptype == "workflow_triggered":
                self._emit_clean(
                    f"[WORKFLOW] {payload.get('workflow_name')} -> "
                    f"{payload.get('status')}: {payload.get('summary')}"
                )
            elif ptype == "confirm_req":
                self._enqueue_confirmation(payload)
            elif ptype == "confirm_resp":
                rid = str(payload.get("request_id") or "")
                if self._active_confirm and self._active_confirm.get("request_id") == rid:
                    self._active_confirm = None
                    self._pump_next_confirmation()
                verdict = "APPROVED" if payload.get("approved") else "DENIED"
                self._emit_clean(f"[APPROVAL] {rid} -> {verdict}")

    def _enqueue_confirmation(self, req: dict[str, Any]) -> None:
        rid = str(req.get("request_id") or "")
        if not rid:
            return
        if self._active_confirm and self._active_confirm.get("request_id") == rid:
            return
        if any(q.get("request_id") == rid for q in self._confirm_queue):
            return
        self._confirm_queue.append(req)
        self._pump_next_confirmation()

    def _pump_next_confirmation(self) -> None:
        if self._active_confirm is not None or not self._confirm_queue:
            return
        req = self._confirm_queue.popleft()
        self._active_confirm = req
        for line in format_confirmation_banner(req):
            self._emit_clean(line)
        tier = str(req.get("risk_tier") or "confirm").lower()
        step = int(req.get("step") or 1)
        total = int(req.get("total_steps") or 1)
        if (tier == "restricted" or total > 1) and step >= 2:
            self._emit_clean(f"Type CONFIRM to approve Step {step}/{total} (default Deny) [N]:")
        else:
            self._emit_clean("Approve? [y/N]:")

    async def handle_line(self, raw_line: str) -> None:
        """Process one typed shell line cleanly."""
        line = raw_line.strip()
        if self._active_confirm is not None:
            await self._resolve_active_confirmation(line)
            return

        if not line:
            return
        low = line.lower().lstrip("/")
        if low in {"quit", "exit"}:
            self._running = False
            self._stop_event.set()
            return

        tokens = line.lstrip("/").split()
        cmd = tokens[0].lower() if tokens else ""
        if cmd in {"help", "?"} or self._is_control_command(cmd):
            await self._dispatcher.dispatch_line(line)
            return

        await self._client.send_text(line)

    @staticmethod
    def _is_control_command(cmd: str) -> bool:
        from jarvis.cli.dispatcher import _TOP_LEVEL_ALIASES
        from jarvis.cli.parser import CONTROL_GROUPS

        return cmd in CONTROL_GROUPS or cmd in _TOP_LEVEL_ALIASES or cmd == "chat"

    async def run(self) -> int:
        """Start event pump, print plain-ASCII ready banner, and run interactive loop."""
        self._loop = asyncio.get_running_loop()
        self._running = True
        self._stop_event.clear()

        with contextlib.suppress(Exception):
            snap = await self._client.get_state()
            for req in snap.get("pending_confirmations") or []:
                self._enqueue_confirmation(req)
            self._emit_clean(
                "JARVIS Plain-Text CLI Control Panel ready "
                f"(mode={self._client.mode}, state={snap.get('state')}, "
                f"offline={snap.get('is_offline')}, tools={snap.get('tools_count')}). "
                "Type `help` for commands or `quit` to exit."
            )

        if self._enable_stdin:
            self._start_stdin_thread(self._loop)

        router_task = asyncio.create_task(self._stdin_router())
        pump_task = asyncio.create_task(self._event_pump())

        async def _cmd_loop() -> None:
            while self._running:
                line = await self._cmd_queue.get()
                if not self._running:
                    break
                await self.handle_line(line)

        cmd_task = asyncio.create_task(_cmd_loop())
        try:
            await self._stop_event.wait()
            return 0
        finally:
            self._running = False
            for t in (cmd_task, router_task, pump_task):
                t.cancel()
            for t in (cmd_task, router_task, pump_task):
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await t
            self._close_stream_line()


async def run_cli_shell(
    *,
    settings: JarvisSettings,
    attach: bool = False,
    attach_url: str | None = None,
    token: str | None = None,
    serve_web: bool = False,
    voice: bool = False,
    json_mode: bool = False,
    half_duplex: bool = False,
    start_sleeping: bool | None = None,
    start_offline: bool = False,
    enable_vision: bool = False,
    echo_guard_mode: EchoGuardMode | None = None,
    session_manager: SessionManager | None = None,
    printer: Callable[[str], None] = print,
    enable_stdin: bool = True,
    shell_driver: Callable[[CliControlShell], Any] | None = None,
) -> int:
    """Launch the interactive plain-text `--cli` or `--cli --attach` control shell."""
    if hasattr(sys.stdout, "reconfigure"):
        with contextlib.suppress(Exception):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    client, owned_mgr, _ = await _open_cli_client(
        settings=settings,
        attach=attach,
        attach_url=attach_url,
        token=token,
        serve_web=serve_web,
        voice=voice,
        half_duplex=half_duplex,
        start_sleeping=start_sleeping,
        start_offline=start_offline,
        enable_vision=enable_vision,
        echo_guard_mode=echo_guard_mode,
        session_manager=session_manager,
        is_one_shot=False,
    )
    shell = CliControlShell(
        client,
        json_mode=json_mode,
        printer=printer,
        enable_stdin=enable_stdin and shell_driver is None,
    )
    try:
        if shell_driver is not None:
            res = shell_driver(shell)
            if asyncio.iscoroutine(res):
                return int(await res)
            return int(res)
        return await shell.run()
    finally:
        await client.close()
        if owned_mgr is not None:
            await owned_mgr.stop()


async def run_cli_command(
    *,
    settings: JarvisSettings,
    args: argparse.Namespace,
    session_manager: SessionManager | None = None,
    printer: Callable[[str], None] = print,
    input_fn: Callable[[str], str] | None = None,
) -> int:
    """Execute one structured CLI control command and exit cleanly."""
    if hasattr(sys.stdout, "reconfigure"):
        with contextlib.suppress(Exception):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    attach = bool(getattr(args, "attach", False))
    attach_url = getattr(args, "attach_url", None)
    token = getattr(args, "token", None)
    serve_web = bool(getattr(args, "serve_web", False))
    offline = bool(getattr(args, "offline", False))
    json_mode = bool(getattr(args, "json", False))
    start_sleeping = True if getattr(args, "start_sleeping", False) else None
    cmd_group = str(getattr(args, "command", "") or "").lower()
    cli_action = str(getattr(args, "cli_action", "") or "").lower()
    if cmd_group == "session" and cli_action in {"send", "chat"} and start_sleeping is None:
        start_sleeping = False

    client, owned_mgr, _ = await _open_cli_client(
        settings=settings,
        attach=attach,
        attach_url=attach_url,
        token=token,
        serve_web=serve_web,
        voice=False,
        half_duplex=bool(getattr(args, "half_duplex", False)),
        start_sleeping=start_sleeping,
        start_offline=offline,
        enable_vision=bool(getattr(args, "vision", False)),
        echo_guard_mode=getattr(args, "echo_guard", None),
        session_manager=session_manager,
        is_one_shot=True,
    )

    seen_confirm_ids: set[str] = set()

    async def _one_shot_confirm_pump() -> None:
        async for pkt in client.events():
            if pkt.type != "confirm_req":
                continue
            rid = str(pkt.payload.get("request_id") or "")
            if not rid or rid in seen_confirm_ids:
                continue
            seen_confirm_ids.add(rid)
            verdict = await asyncio.to_thread(
                prompt_confirmation,
                pkt.payload,
                input_fn=input_fn,
                printer=printer,
            )
            with contextlib.suppress(Exception):
                await client.resolve_confirmation(rid, verdict)

    confirm_task = asyncio.create_task(_one_shot_confirm_pump())
    dispatcher = CliControlDispatcher(
        client,
        json_mode=json_mode,
        printer=printer,
        input_fn=input_fn or input,
    )
    try:
        return await dispatcher.dispatch_namespace(args)
    finally:
        confirm_task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await confirm_task
        await client.close()
        if owned_mgr is not None:
            await owned_mgr.stop()

"""Unified async command dispatcher for one-shot CLI, `--cli` shell, and `--live-cli`."""

from __future__ import annotations

import argparse
import shlex
from collections.abc import Callable, Sequence

from jarvis.cli.client import ControlClient, ControlClientError
from jarvis.cli.formatters import render_json, strip_ansi
from jarvis.cli.handlers import (
    AudioHandlersMixin,
    ExtensionsHandlersMixin,
    PcFilesHandlersMixin,
    SecurityMemoryHandlersMixin,
    SystemHandlersMixin,
    WorkflowsRagHandlersMixin,
    WorkspaceHandlersMixin,
    _build_nested_settings,
    _coerce_setting_value,
    _format_settings_text,
)
from jarvis.cli.parser import CONTROL_GROUPS, CliParserExit, build_repl_parser

_DEFAULT_ACTIONS: dict[str, str] = {
    "session": "status",
    "pc": "status",
    "files": "list",
    "browser": "status",
    "gmail": "list",
    "calendar": "list",
    "drive": "list",
    "tasks": "list",
    "tool": "list",
    "security": "guardrails",
    "audit": "list",
    "settings": "show",
    "secrets": "status",
    "plugins": "list",
    "mcp": "list",
    "gallery": "list",
    "rest": "list",
    "workflows": "list",
    "alerts": "list",
    "notes": "list",
    "memory": "list",
    "rag": "list",
    "vision": "status",
    "logs": "tail",
    "telegram": "status",
    "audio": "status",
}

_TOP_LEVEL_ALIASES: dict[str, list[str]] = {
    "tools": ["tool", "list"],
    "confirmations": ["session", "confirmations"],
    "wake": ["session", "wake"],
    "sleep": ["session", "sleep"],
    "mute": ["session", "mute"],
    "unmute": ["session", "unmute"],
    "offline": ["session", "offline"],
    "online": ["session", "online"],
    "panic": ["session", "panic"],
    "stop": ["session", "stop"],
    "flush": ["session", "flush"],
    "reconnect": ["session", "reconnect"],
}


class CliControlDispatcher(
    AudioHandlersMixin,
    SystemHandlersMixin,
    PcFilesHandlersMixin,
    WorkspaceHandlersMixin,
    ExtensionsHandlersMixin,
    SecurityMemoryHandlersMixin,
    WorkflowsRagHandlersMixin,
):
    """Executes structured control commands across all 25 JARVIS control groups."""

    def __init__(
        self,
        client: ControlClient,
        *,
        json_mode: bool = False,
        printer: Callable[[str], None] = print,
        input_fn: Callable[[str], str] = input,
    ) -> None:
        self._client = client
        self._json_mode = bool(json_mode)
        self._printer = printer
        self._input_fn = input_fn
        self._repl_parser = build_repl_parser()

    def _emit(
        self,
        ns: argparse.Namespace,
        payload: object,
        text_formatter: Callable[[object], str],
    ) -> None:
        use_json = bool(getattr(ns, "json", self._json_mode))
        out = render_json(payload) if use_json else strip_ansi(text_formatter(payload))
        self._printer(out)

    @staticmethod
    def normalize_tokens(tokens: Sequence[str]) -> list[str]:
        """Expand convenience aliases and single-word group defaults cleanly."""
        if not tokens:
            return []
        cleaned = list(tokens)
        head = cleaned[0].lower()
        if head in _TOP_LEVEL_ALIASES:
            return _TOP_LEVEL_ALIASES[head] + cleaned[1:]

        if head in _DEFAULT_ACTIONS:
            non_flag = [t for t in cleaned[1:] if not t.startswith("-")]
            has_help = any(t in {"-h", "--help"} for t in cleaned[1:])
            if not non_flag and not has_help:
                return [head, _DEFAULT_ACTIONS[head], *cleaned[1:]]
        return [head, *cleaned[1:]]

    async def dispatch_line(self, raw_line: str) -> int:
        """Parse and execute a plain or slash command line inside REPL / `--live-cli`."""
        stripped = raw_line.strip()
        if not stripped:
            return 0
        if stripped.startswith("/"):
            stripped = stripped[1:].strip()
        try:
            tokens = shlex.split(stripped)
        except ValueError as exc:
            self._printer(f"Parse error: {exc}")
            return 2
        if not tokens:
            return 0

        cmd = tokens[0].lower()
        if cmd in {"help", "?"}:
            return await self._print_help(tokens[1] if len(tokens) > 1 else "")

        if cmd == "chat" and len(tokens) > 1:
            ns = argparse.Namespace(command="session", cli_action="send", text=tokens[1:])
            return await self.dispatch_namespace(ns)

        norm = self.normalize_tokens(tokens)
        try:
            ns = self._repl_parser.parse_args(norm)
        except CliParserExit as exc:
            if exc.output.strip():
                self._printer(strip_ansi(exc.output.rstrip()))
            return exc.status
        except Exception as exc:
            self._printer(f"Invalid command: {exc}")
            return 2
        return await self.dispatch_namespace(ns)

    async def _print_help(self, group: str = "") -> int:
        if group:
            try:
                self._repl_parser.parse_args([group.lower(), "--help"])
            except CliParserExit as exc:
                self._printer(strip_ansi(exc.output.rstrip()))
                return exc.status
            return 2
        self._printer(
            "JARVIS Plain-Text CLI Control Panel Commands (prefix '/' optional inside shell):\n"
            f"Groups: {', '.join(CONTROL_GROUPS)}\n"
            "Quick aliases: tools, confirmations, wake, sleep, mute, unmute, offline, online, "
            "panic, stop, flush, reconnect, chat <msg>\n"
            "Tips: Run `<group> --help` or `<group> <action> --help` for full options. "
            "Pass `--json` for JSON output. Type `quit` or `exit` to leave shell."
        )
        return 0

    async def dispatch_namespace(self, ns: argparse.Namespace) -> int:
        """Execute a parsed argparse Namespace against ControlClient."""
        group = str(getattr(ns, "command", "") or "").lower()
        try:
            handler = getattr(self, f"_cmd_{group}", None)
            if handler is None:
                self._printer(f"Unknown control group '{group}'. Run --help.")
                return 2
            await handler(ns)
            return 0
        except ControlClientError as exc:
            self._printer(f"Error ({exc.status_code or 'client'}): {exc}")
            return 1
        except (ValueError, KeyError, OSError) as exc:
            self._printer(f"Error: {exc}")
            return 1


__all__ = [
    "CliControlDispatcher",
    "_build_nested_settings",
    "_coerce_setting_value",
    "_format_settings_text",
]

"""JARVIS Plain-Text CLI Control Panel (`--cli`, `--attach`, and one-shot subcommands)."""

from jarvis.cli.client import ControlClient, ControlClientError, ControlPacket
from jarvis.cli.discovery import (
    RUNTIME_SESSION_FILENAME,
    RuntimeSessionInfo,
    clear_runtime_session,
    discover_runtime_session,
    read_runtime_session,
    runtime_session_path,
    write_runtime_session,
)
from jarvis.cli.dispatcher import CliControlDispatcher
from jarvis.cli.parser import (
    CONTROL_GROUPS,
    build_control_global_parent,
    register_control_subparsers,
)
from jarvis.cli.shell import CliControlShell, run_cli_command, run_cli_shell

__all__ = [
    "CONTROL_GROUPS",
    "CliControlDispatcher",
    "CliControlShell",
    "ControlClient",
    "ControlClientError",
    "ControlPacket",
    "RUNTIME_SESSION_FILENAME",
    "RuntimeSessionInfo",
    "build_control_global_parent",
    "clear_runtime_session",
    "discover_runtime_session",
    "read_runtime_session",
    "register_control_subparsers",
    "run_cli_command",
    "run_cli_shell",
    "runtime_session_path",
    "write_runtime_session",
]

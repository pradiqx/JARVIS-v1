"""Domain-organized CLI dispatcher handler mixins."""

from __future__ import annotations

from jarvis.cli.handlers.audio import AudioHandlersMixin
from jarvis.cli.handlers.extensions import ExtensionsHandlersMixin
from jarvis.cli.handlers.pc_files import PcFilesHandlersMixin
from jarvis.cli.handlers.security_memory import SecurityMemoryHandlersMixin
from jarvis.cli.handlers.system import (
    SystemHandlersMixin,
    _build_nested_settings,
    _coerce_setting_value,
    _format_settings_text,
)
from jarvis.cli.handlers.workflows_rag import WorkflowsRagHandlersMixin
from jarvis.cli.handlers.workspace import WorkspaceHandlersMixin

__all__ = [
    "AudioHandlersMixin",
    "ExtensionsHandlersMixin",
    "PcFilesHandlersMixin",
    "SecurityMemoryHandlersMixin",
    "SystemHandlersMixin",
    "WorkflowsRagHandlersMixin",
    "WorkspaceHandlersMixin",
    "_build_nested_settings",
    "_coerce_setting_value",
    "_format_settings_text",
]

"""Typing support base for CLI dispatcher domain handler mixins."""

from __future__ import annotations

import argparse
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from jarvis.cli.client import ControlClient


class DispatcherMixinBase:
    """Shared typing contract satisfied by `CliControlDispatcher`."""

    if TYPE_CHECKING:
        _client: ControlClient
        _json_mode: bool
        _printer: Callable[[str], None]
        _input_fn: Callable[[str], str]

        def _emit(
            self,
            ns: argparse.Namespace,
            payload: Any,
            text_formatter: Callable[[Any], str],
        ) -> None: ...

"""Optional loader and status helper for the native Rust acceleration extension."""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

_rs: Any | None = None
_REASON: str = ""
_LOGGED_UNAVAILABLE: bool = False

try:
    import jarvis.jarvis_core_rs as _loaded_rs
except ImportError as exc:
    _REASON = f"not_installed: {exc}"
except OSError as exc:
    _REASON = f"load_blocked: {exc}"
except Exception as exc:
    _REASON = f"load_error: {type(exc).__name__}: {exc}"
else:
    _rs = _loaded_rs
    _REASON = "loaded"

NATIVE_ACCEL_AVAILABLE: bool = _rs is not None

if not NATIVE_ACCEL_AVAILABLE and not _LOGGED_UNAVAILABLE:
    _LOGGED_UNAVAILABLE = True
    logger.info("Native Rust accelerator unavailable (%s); using Python fallbacks.", _REASON)


def rs_module() -> Any | None:
    """Return the loaded ``jarvis_core_rs`` module, or ``None`` if unavailable."""
    return _rs


def native_accel_status() -> dict[str, Any]:
    """Return a status dict describing whether the Rust or Python backend is active."""
    available = rs_module() is not None
    if available:
        reason = _REASON if _REASON == "loaded" else "loaded"
    else:
        reason = _REASON if _REASON and _REASON != "loaded" else "unavailable"
    return {
        "available": available,
        "backend": "rust" if available else "python",
        "reason": reason,
    }

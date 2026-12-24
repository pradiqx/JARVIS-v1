"""Native Windows DPAPI encrypted secret storage (zero external dependencies)."""

from __future__ import annotations

import base64
import contextlib
import ctypes
import ctypes.wintypes
import json
import sys
from collections.abc import Callable
from pathlib import Path

from jarvis.config.logging_setup import get_logger

logger = get_logger("jarvis.security.dpapi")

ProtectFn = Callable[[bytes], bytes]
UnprotectFn = Callable[[bytes], bytes]

_CRYPTPROTECT_UI_FORBIDDEN = 0x1


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", ctypes.wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_byte)),
    ]


def win32_dpapi_protect(plaintext: bytes) -> bytes:
    """Encrypt bytes for the current Windows user via Win32 CryptProtectData."""
    if sys.platform != "win32":
        raise RuntimeError("Windows DPAPI encryption is only available on win32.")
    if not plaintext:
        return b""

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        ctypes.c_wchar_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.wintypes.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    crypt32.CryptProtectData.restype = ctypes.wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    buf = ctypes.create_string_buffer(plaintext, len(plaintext))
    in_blob = _DATA_BLOB(len(plaintext), ctypes.cast(buf, ctypes.POINTER(ctypes.c_byte)))
    out_blob = _DATA_BLOB()

    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "JARVIS Secret",
        None,
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        err = ctypes.get_last_error()
        raise OSError(f"CryptProtectData failed with WinError {err}.")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        if out_blob.pbData:
            kernel32.LocalFree(out_blob.pbData)


def win32_dpapi_unprotect(ciphertext: bytes) -> bytes:
    """Decrypt bytes previously encrypted by win32_dpapi_protect."""
    if sys.platform != "win32":
        raise RuntimeError("Windows DPAPI decryption is only available on win32.")
    if not ciphertext:
        return b""

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.wintypes.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    crypt32.CryptUnprotectData.restype = ctypes.wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    buf = ctypes.create_string_buffer(ciphertext, len(ciphertext))
    in_blob = _DATA_BLOB(len(ciphertext), ctypes.cast(buf, ctypes.POINTER(ctypes.c_byte)))
    out_blob = _DATA_BLOB()

    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        None,
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        err = ctypes.get_last_error()
        raise OSError(f"CryptUnprotectData failed with WinError {err}.")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        if out_blob.pbData:
            kernel32.LocalFree(out_blob.pbData)


class DPAPISecretStore:
    """Atomic JSON store holding base64-encoded DPAPI-encrypted user secrets."""

    def __init__(
        self,
        secrets_path: Path,
        *,
        protect_fn: ProtectFn | None = None,
        unprotect_fn: UnprotectFn | None = None,
    ) -> None:
        self._path = secrets_path
        self._protect = protect_fn or win32_dpapi_protect
        self._unprotect = unprotect_fn or win32_dpapi_unprotect

    @property
    def path(self) -> Path:
        """Filesystem path of the encrypted secret store."""
        return self._path

    def _read_raw_map(self) -> dict[str, str]:
        if not self._path.exists():
            return {}
        try:
            payload = json.loads(self._path.read_text(encoding="utf-8"))
        except Exception:
            logger.warning("dpapi_secrets_read_failed", path=str(self._path))
            return {}
        if not isinstance(payload, dict):
            return {}
        raw_secrets = payload.get("secrets")
        if not isinstance(raw_secrets, dict):
            return {}
        return {
            str(k): str(v)
            for k, v in raw_secrets.items()
            if isinstance(k, str) and isinstance(v, str)
        }

    def _write_raw_map(self, secrets_map: dict[str, str]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"version": 1, "secrets": dict(sorted(secrets_map.items()))}
        tmp_path = self._path.with_name(f".{self._path.name}.tmp")
        tmp_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp_path.replace(self._path)

    def set_secret(self, key: str, value: str) -> None:
        """Encrypt and persist a secret string cleanly (empty value deletes the key)."""
        clean_key = key.strip()
        if not clean_key:
            raise ValueError("Secret key must be non-empty.")
        clean_val = value.strip()
        if not clean_val:
            self.delete_secret(clean_key)
            return

        encrypted = self._protect(clean_val.encode("utf-8"))
        encoded = base64.b64encode(encrypted).decode("ascii")
        secrets_map = self._read_raw_map()
        secrets_map[clean_key] = encoded
        self._write_raw_map(secrets_map)

    def get_secret(self, key: str) -> str | None:
        """Return decrypted secret value for `key`, or None if absent/unreadable."""
        clean_key = key.strip()
        if not clean_key:
            return None
        encoded = self._read_raw_map().get(clean_key)
        if not encoded:
            return None
        with contextlib.suppress(Exception):
            raw = base64.b64decode(encoded)
            decrypted = self._unprotect(raw).decode("utf-8").strip()
            return decrypted or None
        return None

    def delete_secret(self, key: str) -> bool:
        """Remove a stored secret key; returns True if it existed."""
        clean_key = key.strip()
        if not clean_key or not self._path.exists():
            return False
        secrets_map = self._read_raw_map()
        if clean_key not in secrets_map:
            return False
        del secrets_map[clean_key]
        self._write_raw_map(secrets_map)
        return True

    def list_keys(self) -> list[str]:
        """Return sorted key names present in the encrypted store (values never exposed)."""
        return sorted(self._read_raw_map())

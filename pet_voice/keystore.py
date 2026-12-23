"""OS-backed local API key storage using Windows DPAPI (no extra dependencies)."""

from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes as wt
import json
import os
from pathlib import Path
from typing import Literal

Provider = Literal["deepseek", "gemini"]
VALID_PROVIDERS = ("deepseek", "gemini")
STORE_PATH = Path.home() / ".kondream_keys.json"
_LEGACY_PATH = Path.home() / ".yinqi_pet_keys.json"


def _migrate_legacy() -> None:
    if not STORE_PATH.exists() and _LEGACY_PATH.is_file():
        try:
            _LEGACY_PATH.replace(STORE_PATH)
        except OSError:
            pass


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _protect(raw: bytes) -> bytes:
    if os.name != "nt":
        raise RuntimeError("DPAPI encryption is only supported on Windows.")
    buf = ctypes.create_string_buffer(raw, len(raw))
    inp = _DataBlob(len(raw), buf)
    out = _DataBlob()
    if not ctypes.windll.crypt32.CryptProtectData(
        ctypes.byref(inp), None, None, None, None, 0, ctypes.byref(out)
    ):
        raise OSError("Windows DPAPI CryptProtectData failed.")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)


def _unprotect(blob: bytes) -> bytes:
    if os.name != "nt":
        raise RuntimeError("DPAPI decryption is only supported on Windows.")
    buf = ctypes.create_string_buffer(blob, len(blob))
    inp = _DataBlob(len(blob), buf)
    out = _DataBlob()
    if not ctypes.windll.crypt32.CryptUnprotectData(
        ctypes.byref(inp), None, None, None, None, 0, ctypes.byref(out)
    ):
        raise OSError("Windows DPAPI CryptUnprotectData failed.")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)


def _read_store() -> dict[str, str]:
    _migrate_legacy()
    try:
        data = json.loads(STORE_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_store(data: dict[str, str]) -> None:
    if not data:
        try:
            STORE_PATH.unlink(missing_ok=True)
        except OSError:
            pass
        return
    tmp = STORE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=True), encoding="utf-8")
    tmp.replace(STORE_PATH)


def save_key(provider: str, key: str) -> None:
    if provider not in VALID_PROVIDERS:
        raise ValueError("Unsupported provider")
    data = _read_store()
    data[provider] = base64.b64encode(_protect(key.encode("utf-8"))).decode("ascii")
    _write_store(data)


def load_key(provider: str) -> str:
    if provider not in VALID_PROVIDERS:
        return ""
    encoded = _read_store().get(provider)
    if not isinstance(encoded, str) or not encoded:
        return ""
    try:
        return _unprotect(base64.b64decode(encoded)).decode("utf-8")
    except (OSError, ValueError, UnicodeDecodeError):
        return ""


def delete_key(provider: str) -> None:
    if provider not in VALID_PROVIDERS:
        raise ValueError("Unsupported provider")
    data = _read_store()
    if provider in data:
        del data[provider]
        _write_store(data)


def has_key(provider: str) -> bool:
    return bool(load_key(provider))

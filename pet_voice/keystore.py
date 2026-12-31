"""OS-backed local API key storage: Windows DPAPI, or the Linux desktop keyring via secret-tool."""

from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes as wt
import json
import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Literal

Provider = Literal["deepseek", "gemini"]
VALID_PROVIDERS = ("deepseek", "gemini")
STORE_PATH = Path.home() / ".kondream_keys.json"
_LEGACY_PATH = Path.home() / ".yinqi_pet_keys.json"


# Requests use the key file from worker threads.
_STORE_LOCK = threading.Lock()

_SECRET_SERVICE = "kondream"
_SECRET_TIMEOUT_S = 15


def _use_secret_tool() -> bool:
    return sys.platform.startswith("linux")


def _secret_tool(action: str, provider: str, *options: str, secret: str | None = None) -> subprocess.CompletedProcess:
    """Run secret-tool; the key travels over stdin so it never shows up in the process list."""
    try:
        return subprocess.run(
            ["secret-tool", action, *options, "service", _SECRET_SERVICE, "provider", provider],
            input=secret, capture_output=True, encoding="utf-8", timeout=_SECRET_TIMEOUT_S,
        )
    except FileNotFoundError:
        raise OSError("secret-tool is not installed (Arch: libsecret, Debian/Ubuntu: libsecret-tools).") from None
    except subprocess.TimeoutExpired:
        raise OSError("The desktop keyring did not respond.") from None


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
    if _use_secret_tool():
        if _secret_tool("store", provider, f"--label=KonDream {provider} API key", secret=key).returncode:
            raise OSError("Could not save the key to the desktop keyring.")
        return
    protected = base64.b64encode(_protect(key.encode("utf-8"))).decode("ascii")
    with _STORE_LOCK:
        data = _read_store()
        data[provider] = protected
        _write_store(data)


def load_key(provider: str) -> str:
    if provider not in VALID_PROVIDERS:
        return ""
    if _use_secret_tool():
        try:
            result = _secret_tool("lookup", provider)
        except (OSError, UnicodeDecodeError):
            return ""
        return result.stdout if result.returncode == 0 else ""
    with _STORE_LOCK:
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
    if _use_secret_tool():
        # "clear" also exits non-zero, but silently, when there was nothing to remove.
        result = _secret_tool("clear", provider)
        if result.returncode and (result.stderr.strip() or load_key(provider)):
            raise OSError("Could not remove the key from the desktop keyring.")
        return
    with _STORE_LOCK:
        data = _read_store()
        if provider in data:
            del data[provider]
            _write_store(data)


def has_key(provider: str) -> bool:
    return bool(load_key(provider))

"""Standalone Windows WebView2 host for KonDream (single-app, in-process backend)."""

from __future__ import annotations

import ctypes
import json
import os
import socket
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
HOME_DIR = APP_DIR.parent
ICON_PATH = APP_DIR / "KonDream.ico"
USER_DIR = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "KonDreamDesktop"
PORT_FILE = USER_DIR / "port.txt"
LOG_FILE = USER_DIR / "service.log"
WEIGHTS_DIR = APP_DIR / "outputs" / "fubuki_rust_lora_3000_merged" / "Irodori-TTS-v5-Small"


def setup_logging():
    USER_DIR.mkdir(parents=True, exist_ok=True)
    log_handle = LOG_FILE.open("w", encoding="utf-8", buffering=1, errors="replace")
    sys.stdout = log_handle
    sys.stderr = log_handle
    return log_handle


def set_app_user_model_id() -> None:
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("KonDream.Desktop.1")
    except Exception:
        pass


def show_error(message: str) -> None:
    try:
        ctypes.windll.user32.MessageBoxW(None, str(message), "KonDream", 0x10)
    except Exception:
        try:
            sys.stderr.write(f"{message}\n")
        except Exception:
            pass


def pick_port() -> int:
    for candidate in (18876, 18877, 18878, 0):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.bind(("127.0.0.1", candidate))
                return sock.getsockname()[1]
        except OSError:
            continue
    return 18876


def http_json(port: int, path: str, body: dict | None = None, timeout: float = 3.0) -> dict:
    data = None if body is None else json.dumps(body).encode("utf-8")
    headers = {"X-Pet-Voice": "stop"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=data,
        headers=headers,
        method="POST" if data is not None else "GET",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        return json.loads(raw) if raw else {}


def start_backend(port: int):
    for p in (str(APP_DIR / ".petdeps"), str(APP_DIR)):
        if p not in sys.path:
            sys.path.insert(0, p)

    os.environ["PYTHONUTF8"] = "1"
    os.environ["PET_VOICE_GPU_BACKUP_ROOT"] = str(APP_DIR)
    os.environ.setdefault("KONDREAM_LAUNCHER", str(HOME_DIR / "KonDream.exe"))
    os.environ.pop("IRODORI_MODELS", None)
    os.environ.pop("IRO_CUDA_TF32", None)

    from pet_voice.compact_model import restore_portable_weights
    restore_portable_weights()

    import uvicorn
    from pet_voice.prefs_store import load_prefs
    from pet_voice.server import make_app
    from pet_voice.voice_cache import DiskVoiceCache
    from pet_voice.voice_pool import configured_max_resident
    from pet_voice.worker import create_engine_instance

    prefs = load_prefs()
    threads = min(20, os.cpu_count() or 4)

    def create_voice(cpu=False, character="fubuki"):
        return create_engine_instance(
            cpu=cpu,
            threads=threads,
            eager=False,
            legacy=False,
            gpu_backup=False,
            character=character,
        )

    initial_engine = prefs.engine
    initial_character = prefs.character
    factories = {
        "rust": lambda character="fubuki": create_voice(False, character),
        "cpu": lambda character="fubuki": create_voice(True, character),
    }
    app = make_app(
        lambda: factories[initial_engine](character=initial_character),
        open_url=None,
        chat_only=True,
        factories=factories,
        initial=initial_engine,
        initial_character=initial_character,
        persist_prefs=True,
        disk_cache=DiskVoiceCache(),
        max_resident=configured_max_resident(),
    )
    config = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=port,
        ws="websockets-sansio",
        ws_max_size=16384,
        ws_per_message_deflate=False,
        access_log=False,
        proxy_headers=False,
        timeout_graceful_shutdown=2,
        log_config=None,
    )
    server = uvicorn.Server(config)
    server.install_signal_handlers = lambda: None
    app.state.server = server

    server_error: list[BaseException] = []

    def run_server() -> None:
        try:
            server.run()
        except BaseException as exc:
            server_error.append(exc)
            traceback.print_exc()

    thread = threading.Thread(target=run_server, name="kondream-server", daemon=True)
    thread.start()
    return server, thread, server_error


def wait_for_health(port: int, thread: threading.Thread, server_error: list[BaseException], timeout_s: float = 35.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if server_error:
            raise RuntimeError(f"语音服务启动失败：{server_error[0]}\n日志：{LOG_FILE}")
        if not thread.is_alive():
            raise RuntimeError(f"语音服务意外退出，请查看日志：\n{LOG_FILE}")
        try:
            data = http_json(port, "/health", timeout=2.0)
            if data.get("service") == "pet-voice-v1":
                return
        except (OSError, ValueError, urllib.error.URLError):
            pass
        time.sleep(0.15)
    raise RuntimeError(f"语音服务启动超时，请查看日志：\n{LOG_FILE}")


def stop_backend(port: int, server, thread: threading.Thread) -> None:
    try:
        PORT_FILE.unlink(missing_ok=True)
    except OSError:
        pass
    if thread.is_alive():
        try:
            http_json(port, "/local/shutdown", body={}, timeout=3.0)
        except Exception:
            if server is not None:
                server.should_exit = True
        thread.join(timeout=8.0)


def cleanup_expanded_weights() -> None:
    try:
        from pet_voice.characters import CHARACTERS
        from pet_voice.compact_model import cleanup_compact_safetensors

        for spec in CHARACTERS.values():
            cleanup_compact_safetensors(spec.voice_model, session_exit=True)
        return
    except Exception:
        pass
    if not (WEIGHTS_DIR / "compact.safetensors").is_file():
        return
    for name in ("model.safetensors", "KonDream.partial"):
        try:
            (WEIGHTS_DIR / name).unlink(missing_ok=True)
        except OSError:
            pass


def main() -> int:
    log_handle = setup_logging()
    args = sys.argv[1:]
    check_mode = "--check" in args
    smoke_ui = "--smoke-ui" in args
    set_app_user_model_id()

    port = pick_port()
    server = None
    server_thread = None
    smoke_error: list[BaseException] = []
    try:
        server, server_thread, server_error = start_backend(port)
        wait_for_health(port, server_thread, server_error)
        PORT_FILE.write_text(str(port), encoding="ascii")

        if check_mode:
            result = f"CHECK OK port={port}\n"
            (HOME_DIR / "check.txt").write_text(result, encoding="utf-8")
            print(result.strip())
            return 0

        # Allow startup welcome audio to play automatically inside the desktop app.
        os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = "--autoplay-policy=no-user-gesture-required"
        storage_dir = USER_DIR / "WebView2"
        storage_dir.mkdir(parents=True, exist_ok=True)
        import webview
        from pet_voice.prefs_store import load_prefs as _load_window_prefs

        win_prefs = _load_window_prefs()
        win_char = win_prefs.character
        from pet_voice.characters import get_character
        win_title = f"KonDream · {get_character(win_char).name}"
        win_bg = {"mio": "#fff6ee", "sora": "#edf2ff"}.get(win_char, "#dff3ff")

        window = webview.create_window(
            win_title,
            f"http://127.0.0.1:{port}/",
            width=1180,
            height=820,
            min_size=(760, 540),
            background_color=win_bg,
        )

        def run_smoke_ui() -> None:
            try:
                if not window.events.loaded.wait(25):
                    raise TimeoutError("WebView2 window did not finish loading within 25s")
                title = window.evaluate_js("document.title")
                result = f"SMOKE_UI OK port={port} title={title}\n"
                (HOME_DIR / "check.txt").write_text(result, encoding="utf-8")
            except BaseException as exc:
                smoke_error.append(exc)
            finally:
                try:
                    window.destroy()
                except Exception:
                    pass

        webview.start(
            func=run_smoke_ui if smoke_ui else None,
            gui="edgechromium",
            private_mode=False,
            storage_path=str(storage_dir),
            icon=str(ICON_PATH) if ICON_PATH.is_file() else None,
        )
        if smoke_error:
            raise smoke_error[0]
        return 0
    except Exception as exc:
        traceback.print_exc()
        if check_mode or smoke_ui:
            (HOME_DIR / "KonDream.error.txt").write_text(str(exc), encoding="utf-8")
        else:
            show_error(exc)
        return 1
    finally:
        if server_thread is not None:
            stop_backend(port, server, server_thread)
        cleanup_expanded_weights()
        try:
            log_handle.flush()
            log_handle.close()
        except OSError:
            pass


if __name__ == "__main__":
    raise SystemExit(main())

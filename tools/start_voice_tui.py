from pathlib import Path
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
SERVICE_URL = os.getenv("PET_VOICE_SERVICE_URL", "http://127.0.0.1:8876")
PYTHON = ROOT / ".petservice" / "Scripts" / "python.exe"
CPU_MONITOR_PY = ROOT / "Irodori-TTS" / ".venv" / "Scripts" / "python.exe"
MONITOR = ROOT / "pet_voice" / "rust_runtime" / "bin" / "irodori-monitor.exe"
SWITCH_EXIT = 42


def _service_port() -> int:
    parsed = urllib.parse.urlsplit(SERVICE_URL)
    return parsed.port or 8876


def reset_terminal():
    """Exit any leftover alternate screen buffer and clear stale TUI frames."""
    sys.stdout.write("\x1b[?1049l\x1b[?25h\x1b[0m\x1b[2J\x1b[H")
    sys.stdout.flush()


def run_rust_monitor(rust_port):
    """Run native Rust TUI until user exits or the service switches away from that port."""
    reset_terminal()
    proc = subprocess.Popen([
        str(MONITOR), "--lang", "zh", "--url",
        f"http://127.0.0.1:{rust_port}", "--interval", "1000",
    ], cwd=ROOT)
    try:
        while proc.poll() is None:
            time.sleep(0.8)
            try:
                h = request("/health")
            except (OSError, urllib.error.URLError):
                continue
            status = h.get("status")
            engine = h.get("engine")
            port = (h.get("runtime") or {}).get("rust_server_port")
            if engine == "cpu" or status in ("releasing", "loading", "warming") or (status == "ready" and port != rust_port):
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                reset_terminal()
                return SWITCH_EXIT
        reset_terminal()
        return proc.returncode or 0
    except KeyboardInterrupt:
        if proc.poll() is None:
            proc.terminate()
        reset_terminal()
        return 130


def run_cpu_monitor():
    """Run Python Rich monitor for CPU mode (and transitions). Returns 42 when Rust is ready again."""
    if not CPU_MONITOR_PY.is_file():
        raise RuntimeError(f"缺少 CPU 监控运行环境：{CPU_MONITOR_PY}")
    reset_terminal()
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONPATH"] = str(ROOT)
    code = subprocess.call([
        str(CPU_MONITOR_PY), "-X", "utf8", "-u", "-m", "pet_voice.monitor",
        "--port", str(_service_port()), "--auto-switch",
    ], cwd=ROOT, env=env)
    reset_terminal()
    return code


def request(path, payload=None):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        SERVICE_URL + path,
        data=data,
        headers={"Content-Type": "application/json"} if data is not None else {},
    )
    with urllib.request.urlopen(req, timeout=3) as response:
        return json.load(response)


def main():
    if not PYTHON.is_file() or not MONITOR.is_file():
        raise SystemExit("TUI 或桌宠服务运行环境缺失；请检查项目文件。")

    service_process = None
    log_handle = None
    try:
        try:
            health = request("/health")
        except (OSError, urllib.error.URLError):
            env = os.environ.copy()
            env["PYTHONUTF8"] = "1"
            env["PYTHONPATH"] = str(ROOT)
            env["UV_CACHE_DIR"] = str(ROOT / ".uv-cache")
            log_path = ROOT / "outputs" / "voice_tui_service.log"
            log_path.parent.mkdir(parents=True, exist_ok=True)
            with log_path.open("ab", buffering=0) as log_handle:
                service_process = subprocess.Popen(
                    [str(PYTHON), "-u", "-m", "pet_voice.server", "--no-open"],
                    cwd=ROOT,
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=log_handle,
                    stderr=subprocess.STDOUT,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            print("正在启动桌宠语音服务并加载 Rust/CUDA 引擎…")
            health = None

        deadline = time.monotonic() + 240
        while time.monotonic() < deadline:
            if service_process and service_process.poll() is not None:
                raise RuntimeError(
                    f"桌宠服务已退出，日志：{ROOT / 'outputs' / 'voice_tui_service.log'}"
                )
            if health is None:
                try:
                    health = request("/health")
                except (OSError, urllib.error.URLError):
                    time.sleep(0.5)
                    continue
            if health.get("service") != "pet-voice-v1":
                raise RuntimeError(f"{_service_port()} 端口由其他服务占用。")
            status = health.get("status")
            if status == "idle":
                request("/v1/wake", {})
                health = None
                print("正在唤醒桌宠语音引擎…")
            elif status == "ready":
                break
            elif status == "error":
                raise RuntimeError(
                    health.get("error") or "桌宠语音服务初始化失败。"
                )
            else:
                health = None
                time.sleep(0.5)
        else:
            raise TimeoutError("等待语音引擎就绪超时，请检查 outputs/voice_tui_service.log。")

        print("语音引擎已就绪，正在打开自适应 TUI（支持 Rust / CPU 自动切换）。退出 TUI 不会关闭桌宠服务。")
        while True:
            try:
                h = request("/health")
            except (OSError, urllib.error.URLError):
                time.sleep(0.8)
                continue
            status = h.get("status")
            engine = h.get("engine")
            port = (h.get("runtime") or {}).get("rust_server_port")
            if status == "ready" and engine == "rust" and port:
                code = run_rust_monitor(port)
            else:
                code = run_cpu_monitor()
            if code != SWITCH_EXIT:
                return code
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print(f"启动 TUI 失败：{exc}", file=sys.stderr)
        return 1
    finally:
        if log_handle:
            log_handle.close()


if __name__ == "__main__":
    raise SystemExit(main())

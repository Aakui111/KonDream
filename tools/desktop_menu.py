"""Project-only Windows shortcuts. Keep the packaged application independent."""
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
BACKUP = ROOT.parent / (ROOT.name + "_GPU备用")
SERVICE = ROOT / ".petservice/Scripts/python.exe"
MONITOR = ROOT / "Irodori-TTS/.venv/Scripts/python.exe"
ACCEL = BACKUP / "Irodori-TTS/.venv/Scripts/python.exe"
# key, command, menu label, interpreter, arguments
ACTIONS = [
    ("1", "chat", "启动桌宠聊天      8876", SERVICE, "-m pet_voice.server --chat --open"),
    ("2", "studio", "启动语音台        8876", SERVICE, "-m pet_voice.server --open"),
    ("3", "cpu", "CPU 加速聊天      8877", ACCEL, "-m pet_voice.server --cpu-fast --port 8877 --chat --open"),
    ("4", "gpu", "GPU 备用聊天      8879", ACCEL, "-m pet_voice.server --gpu-backup --port 8879 --chat --open"),
    ("5", "gpu-studio", "GPU 备用语音台    8879", ACCEL, "-m pet_voice.server --gpu-backup --port 8879 --open"),
    ("6", "tui", "Rust 原生监控     8876", SERVICE, "tools/start_voice_tui.py"),
    ("7", "progress", "详细合成进度      8876", MONITOR, "-m pet_voice.monitor"),
    ("A", "stop", "停止主服务        8876", SERVICE, "-m pet_voice.server --stop"),
    ("B", "stop-cpu", "停止 CPU 服务     8877", SERVICE, "-m pet_voice.server --port 8877 --stop"),
    ("C", "stop-gpu", "停止 GPU 备用服务 8879", SERVICE, "-m pet_voice.server --port 8879 --stop"),
]


def menu():
    print("\n  KonDream   桌宠管理\n")
    for key, _, title, *_ in ACTIONS:
        if key in ("6", "A"):
            print()
        print(f"  {key}   {title}")
    print("\n  0   退出菜单（已启动的服务继续运行）\n")


def main():
    interactive = len(sys.argv) == 1
    while True:
        if interactive:
            menu()
            try:
                choice = input("请选择 > ").strip()
            except (EOFError, KeyboardInterrupt):
                return 0
            if choice == "0":
                return 0
        else:
            choice = sys.argv[1]
            if choice in ("-h", "--help"):
                menu()
                print("命令参数：", ", ".join(a[1] for a in ACTIONS))
                return 0
        item = next((a for a in ACTIONS if a[0] == choice.upper() or a[1] == choice.lower()), None)
        if not item:
            print("无效选项。")
            if interactive:
                continue
            return 2
        _, command, label, python, args = item
        env = dict(os.environ, PYTHONUTF8="1", PYTHONPATH=str(ROOT),
                   UV_CACHE_DIR=str(ROOT / ".uv-cache"))
        if python == ACCEL:
            env["PET_VOICE_GPU_BACKUP_ROOT"] = str(BACKUP)
        argv = [str(python), "-X", "utf8", "-u", *args.split(), *sys.argv[2:]]
        try:
            if not python.is_file():
                raise FileNotFoundError(python)
            if interactive and not command.startswith("stop"):
                subprocess.Popen(argv, cwd=ROOT, env=env, creationflags=subprocess.CREATE_NEW_CONSOLE)
                print("已请求启动", label)
                continue
            result = subprocess.run(argv, cwd=ROOT, env=env).returncode
        except OSError as exc:
            print("运行失败：", exc)
            result = 1
        except KeyboardInterrupt:
            return 0
        if not interactive:
            return result
        print("操作完成。" if result == 0 else "操作失败，请查看上方提示。")


if __name__ == "__main__":
    sys.exit(main())

"""Attach to the desktop instance without booting another model."""
from pathlib import Path
import os,sys,time,subprocess
from tools import start_voice_tui as tui

def main():
    if len(sys.argv) >= 2 and sys.argv[1].isdigit():
        port = int(sys.argv[1])
    else:
        base = Path(os.environ.get('LOCALAPPDATA') or Path.home())
        port_file = base / 'KonDreamDesktop/port.txt'
        if not port_file.is_file():
            port_file = base / 'YinqiDesktop/port.txt'
        port = int(port_file.read_text())
    if not 1<=port<=65535:raise ValueError('Invalid port')
    tui.SERVICE_URL=f'http://127.0.0.1:{port}'
    while True:
        state=tui.request('/health')
        if state.get('service')!='pet-voice-v1':raise ValueError('Wrong service')
        native=state.get('runtime',{}).get('rust_server_port')
        if state['status']=='ready' and native:
            if tui.run_rust_monitor(native)!=42:return
        else:
            import pet_voice.monitor as monitor
            if monitor.watch(port,auto_switch=True)!=42:return
if __name__=='__main__':
    sys.path.insert(0,str(Path(__file__).parent/'Irodori-TTS/.venv/Lib/site-packages'))
    try:main()
    except (OSError, ValueError) as exc:
        print('请先打开 KonDream 主窗口。',exc)
        sys.exit(1)

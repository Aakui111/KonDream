"""Build a private Windows portable distribution, never copying keys or user history."""
from pathlib import Path
import shutil,os,sys
root=Path(__file__).resolve().parents[1]
backup=root.parent/(root.name+'_GPU备用')
app=root/'dist'/'KonDream-Lite'
out=app/'app'
py=Path(sys.base_prefix)
def copy(src,dst):
    dst.parent.mkdir(exist_ok=True,parents=True)
    if not dst.exists() or src.stat().st_size!=dst.stat().st_size or src.stat().st_mtime_ns>dst.stat().st_mtime_ns:
        shutil.copy2(src,dst)
def tree(src,dst,skip=()):
    if not src.is_dir():raise FileNotFoundError(src)
    for folder,dirs,files in os.walk(src):
        dirs[:]=[n for n in dirs if n not in (*skip,'__pycache__','.git','.cache')]
        for f in files:
            if f in skip or f.endswith(('.pyc','.log','.part','.whl')):continue
            p=Path(folder)/f
            copy(p,dst/p.relative_to(src))
rt=app/'runtime'
for n in ['python.exe','python312.dll','python3.dll','vcruntime140.dll','vcruntime140_1.dll','LICENSE.txt']:
    copy(py/n,rt/n)
tree(py/'DLLs',rt/'DLLs')
tree(py/'Lib',rt/'Lib',('site-packages','test','tests','idlelib','ensurepip','turtledemo'))
tree(root/'.petservice/Lib/site-packages',rt/'Lib/site-packages',('pip','tests'))
for name in ['__init__','engine','engine_types','server','socket_api','turns','chat','worker','gpu_fallback','history_store','memory_store','keystore','monitor']:
    copy(root/f'pet_voice/{name}.py',out/f'pet_voice/{name}.py')
for n in ['web','rust_runtime']:
    tree(root/'pet_voice'/n,out/'pet_voice'/n)
tree(root/'live2d',out/'live2d',('sound',))
tree(root/'models/DACVAE',out/'models/DACVAE')
tree(root/'models/Irodori-TTS-v5-Small',out/'models/Irodori-TTS-v5-Small',('model.safetensors',))
merged='outputs/fubuki_rust_lora_3000_merged/Irodori-TTS-v5-Small'
tree(root/merged,out/merged,('model.safetensors',))
assert (out/merged/'compact.safetensors').is_file(), 'Run desktop/compact_weights.py first'
for name in ['outputs/fubuki_round6_rust_bf16_merged_fixed/reference_003_reconstructed.wav','datasets/fubuki_round1/latents/003.pt']:
    copy(root/name,out/name)
tree(backup/'pet_voice/gpu_backup',out/'pet_voice/gpu_backup')
tree(backup/'Irodori-TTS/irodori_tts',out/'Irodori-TTS/irodori_tts')
copy(backup/'Irodori-TTS/LICENSE',out/'Irodori-TTS/LICENSE')
tree(backup/'.petcpu',out/'.petcpu',('include','test','tests','bin'))
site=Path('Irodori-TTS/.venv/Lib/site-packages')
skip=('torch','torchgen','torchaudio','functorch','torchcodec','torchao','wandb','gradio','gradio_client','tests','test','pyarrow','pyarrow.libs','datasets','pip','pandas','pandas.libs')
tree(backup/site,out/site,skip+tuple(p.name for p in (backup/site).glob('*+cu128.dist-info')))
# The portable CPU backend shares the exported FP32 LoRA model with Rust.
cpu=out/'pet_voice/gpu_backup/engine.py'
s=(backup/'pet_voice/gpu_backup/engine.py').read_text(encoding='utf8')
s=s.replace('models/Irodori-TTS-v5-Small/model.safetensors',merged+'/compact.safetensors').replace('ADAPTER / "adapter_model.safetensors", ','')
s=s.replace('            if not self.accelerator:\n                self.runtime.model.detach_checkpoint(BASE, text_only=True)\n','')
s=s[:s.index('        if merge:\n')]+s[s.index('        if compact:',s.index('        if merge:\n')):]
cpu.write_text(s,encoding='utf8')
engine=out/'pet_voice/engine.py'
s=(root/'pet_voice/engine.py').read_text(encoding='utf8')
s=s.replace('        for path in (BINARY, REFERENCE,','''        subprocess.run([os.environ["KONDREAM_LAUNCHER"], "--expand"], check=True,
                       creationflags=subprocess.CREATE_NO_WINDOW)
        for path in (BINARY, REFERENCE,''')
s=s.replace('    def close(self):\n        self._stop_process()', '''    def close(self):
        self._stop_process()
        (ROOT / "outputs/fubuki_rust_lora_3000_merged/Irodori-TTS-v5-Small/model.safetensors").unlink(missing_ok=True)''')
engine.write_text(s,encoding='utf8')
copy(root/'tools/start_voice_tui.py',out/'tools/start_voice_tui.py')
copy(root/'desktop/portable_monitor.py',out/'portable_monitor.py')
copy(root/'desktop/monitor.cmd',app/'语音监控.cmd')
copy(root/'desktop/Lite说明.txt',app/'使用说明.txt')
print(app)



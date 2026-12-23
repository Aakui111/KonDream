import os,sys,json,hashlib,time,threading,random,statistics
from pathlib import Path
import psutil
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
from pet_voice import engine as e
from pet_voice.gpu_counters import Counters
os.environ.pop('IRODORI_MODELS',None)
bench=root/'outputs/voice_bench'
out=bench/'rust_base_vs_3000_16'
out.mkdir(exist_ok=True)
lines=json.loads((bench/'rust_3000_3500_4000/config.json').read_text(encoding='utf8'))['lines']
src=(e.RUNTIME/'config.yaml').read_text(encoding='utf8')
merged='outputs/fubuki_rust_lora_3000_merged/Irodori-TTS-v5-Small'
assert merged in src
def save(name,obj):
 (out/name).write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf8')
save('config.json',dict(lines=lines,steps=16,ref=str(e.REFERENCE),engine=e.RUST_BUILD,backend='cuda',dtype='bf16',decoder='fp32'))
def run(i,model):
 d=out/model;d.mkdir(exist_ok=True)
 (d/'config.yaml').write_text(src.replace(merged,'models/Irodori-TTS-v5-Small') if model=='base' else src,encoding='utf8')
 e.RUNTIME=d
 v=e.Voice()
 t=time.perf_counter()
 try:
  v.warmup(16)
  pid=v.info['rust_server_pid'];p=psutil.Process(pid);meter=Counters()
  def sample():
   s=meter.read({pid})
   return [round(p.memory_info().rss/2**20,1)]+[round(sum(s.get(k,{}).get(pid,{}).values())/2**20,1) for k in ('ded','shared')]+[round(max(s.get('gpu',{}).get(pid,{}).values(),default=0),1)]
  info=dict(model=model,run=i,warmup=round(time.perf_counter()-t,2),health=json.loads(v._urlopen('/healthz')[0]))
  print(i,model,info['warmup'],sample())
  for k in lines:v.synthesize(lines[k],16,3010)
  from itertools import product
  jobs=list(product(lines,range(3000,3003)));random.Random(502).shuffle(jobs)
  events=[];stop=threading.Event()
  def track():
   while not stop.wait(.1):events.append(sample())
  th=threading.Thread(target=track,daemon=True);th.start()
  def cpu():
   t=p.cpu_times();return t.user+t.system
  a=cpu();start=time.perf_counter()
  rows=[]
  for k,seed in jobs:
   clip=v.synthesize(lines[k],16,seed)[0]
   file=d/f'{k}_{seed}.wav'
   if not file.exists():file.write_bytes(clip.wav)
   rows.append(dict(line=k,seed=seed,count=1,model=model,run=i,files=[model+'/'+file.name],ms=clip.ms,seconds=clip.seconds,peak=clip.peak,repeat_equal=file.read_bytes()==clip.wav,sha=hashlib.sha256(clip.wav).hexdigest()))
  info.update(wall=time.perf_counter()-start,cpu=cpu()-a)
  stop.set();th.join();info.update(peak_rss=p.memory_info().peak_wset/2**20,stats=json.loads(v._urlopen('/stats')[0]),samples=events,idle=sample())
  meter.close();save(f'run{i}.json',dict(info=info,rows=rows))
  print(model,statistics.median(r['ms'] for r in rows),info['idle'],info['peak_rss'],len(events))
 finally:v.close()
if __name__=='__main__':
 for i,m in enumerate(['base','lora','lora','base']):
  if not (out/f'run{i}.json').exists():run(i,m)
 with (out/'timings.jsonl').open('w',encoding='utf8') as f:
  for i in range(2):
   for r in json.loads((out/f'run{i}.json').read_text(encoding='utf8'))['rows']:print(json.dumps(r),file=f)

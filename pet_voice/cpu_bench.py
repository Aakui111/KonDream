"""CPU-only timing. Run with python -m pet_voice.cpu_bench new_run."""
import os
os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
import json
import sys
import time
import statistics
import psutil
from .benchmark import LINES
from .engine_types import ROOT
from .gpu_fallback import gpu_voice_class

Voice = gpu_voice_class()

out = ROOT / "outputs/voice_bench" / sys.argv[1]
out.mkdir(exist_ok=False)
proc = psutil.Process()
start = time.perf_counter()
v = Voice(precision="fp32", backend="cpu", threads=8)
torch = v.torch
assert all(p.device.type=="cpu" for m in (v.runtime.model,v.runtime.codec.model) for p in m.parameters())
assert not torch.cuda.is_available()
print(v.info,flush=True)
(out/"config.json").write_text(json.dumps(dict(lines=LINES, runtime=v.info),ensure_ascii=False),encoding="utf8")
def run(line,steps,rep,threads,phase="test"):
    torch.set_num_threads(threads)
    t=time.perf_counter()
    clip=v.synthesize(LINES[line],steps,3000+rep)[0]
    ms=round(1000*(time.perf_counter()-t),2)
    assert not torch.cuda.is_initialized()
    file=f"{phase}_{line}_{steps}_{threads}_{rep}.wav"
    (out/file).write_bytes(clip.wav)
    mem=proc.memory_info()
    row=dict(phase=phase,line=line,count=1,steps=steps,threads=threads,seed=3000+rep,ms=ms,seconds=clip.seconds,
             rtf=round(ms/1000/clip.seconds,3),rss_mib=round(mem.rss/2**20),peak_mib=round(mem.peak_wset/2**20),
             available_mib=round(psutil.virtual_memory().available/2**20),stages=clip.stages_ms,files=[file])
    with (out/"timings.jsonl").open("a") as f: print(json.dumps(row),file=f)
    print(file,ms,clip.seconds,row["rss_mib"],flush=True)
    return ms
run("name",8,0,8,"warmup")
print("startup",time.perf_counter()-start)
times={n:[] for n in (4,8,12,20)}
for i,order in enumerate([list(times),list(reversed(times))]):
    for n in order: times[n].append(run("name",8,i,n,"tune"))
best=min(times,key=lambda n:statistics.mean(times[n]))
print("threads",best)
for i in range(3):
    for steps in ([24,12] if i!=1 else [12,24]):
        for line in ("name","short","long"):
            run(line,steps,i,best)
    run("name",40,i,best)

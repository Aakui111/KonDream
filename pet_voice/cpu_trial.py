import os
os.environ['CUDA_VISIBLE_DEVICES']='-1'
import json, time, sys, psutil
from .engine_types import ROOT
from .gpu_fallback import gpu_voice_class

Voice = gpu_voice_class()
from .benchmark import LINES
from .gpu_fallback import cpu_optimizer_module

optimize = cpu_optimizer_module().optimize
out=ROOT/'outputs/voice_bench'/sys.argv[1]
out.mkdir(exist_ok=False)
v=Voice(precision='fp32',backend='cpu',threads=20)
proc=psutil.Process()
(out/'config.json').write_text(json.dumps(dict(lines=LINES,runtime=v.info),ensure_ascii=False),encoding='utf8')
def run(phase,n=20,steps=8,line='name',seed=3000):
    v.torch.set_num_threads(n)
    start=time.perf_counter()
    c=v.synthesize(LINES[line],steps,seed)[0]
    elapsed=round((time.perf_counter()-start)*1000,2)
    assert not v.torch.cuda.is_initialized()
    file=f'{phase}_{line}_{steps}_{n}_{seed}.wav'
    (out/file).write_bytes(c.wav)
    row=dict(phase=phase,line=line,steps=steps,threads=n,seed=seed,ms=elapsed,seconds=c.seconds,
             stages=c.stages_ms,files=[file],count=1,rss=round(proc.memory_info().rss/2**20))
    with (out/'timings.jsonl').open('a') as f: print(json.dumps(row),file=f)
    print(file,elapsed,c.stages_ms['sample_rf'],c.stages_ms['decode_latent'],row['rss'])
    return elapsed
if len(sys.argv)==2:
    run('warm')
    run('control',steps=24)
    optimize(v,False)
    run('fold',steps=24)
    optimize(v)
    run('quantwarm')
    for n in [20,12,8,16,20]:
        run('int8',n,12)
    run('int8',20,24)

if sys.argv[-1]=='decode':
    from .gpu_fallback import cpu_optimizer_module
    fast_decode = cpu_optimizer_module().fast_decode
    optimize(v)
    run('warm')
    torch=v.torch
    with torch.inference_mode():
        latent=torch.randn(1,72,32)
        decode=v.runtime.codec.decode_latent
        baseline=decode(latent)
        for mode in ('base','snake','layout'):
            if mode!='base':fast_decode(v,mode)
            for n in (20,12,8,16,20):
                torch.set_num_threads(n)
                t=time.perf_counter()
                y=decode(latent)
                print(mode,n,round((time.perf_counter()-t)*1000),float((baseline-y).abs().max()))
    for i in range(2):
        run('fast',20,24,seed=3000+i)

if sys.argv[-1]=='bench':
    from .gpu_fallback import enable_fast_cpu
    enable_fast_cpu(v)
    (out/'config.json').write_text(json.dumps(dict(lines=LINES,runtime=v.info),ensure_ascii=False),encoding='utf8')
    run("warm",20,24)
    for i in range(3):
        for steps in ([24,12,8] if i!=1 else [8,12,24]):
            for line in ('name','short','long'):
                run("test",20,steps,line,3000+i)
    run("repeat",20,24)

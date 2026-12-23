"""Isolated per-backend benchmarks. Each invocation owns one process and one model."""

import argparse
import hashlib
import json
import os
import random
import statistics
import time
from pathlib import Path

import psutil

from .benchmark import LINES
from .engine_types import ROOT
from .gpu_fallback import gpu_voice_class

Voice = gpu_voice_class()

CASES = {**LINES,
         "story": "静かな夜に、窓を開けたら、遠くの駅から電車の音が聞こえてきたんだ。",
         "bright": "[cheerful and animated]おかえり！また会えてうれしいよ。",
         "surprise": "[startled, breathy]あれ？もうこんな時間なの？"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name")
    parser.add_argument("backend", choices=("cpu", "cuda"))
    parser.add_argument("--legacy", action="store_true")
    parser.add_argument("--steps", type=int)
    parser.add_argument("--reps", type=int, default=3)
    parser.add_argument("--threads", type=int)
    parser.add_argument("--lines", choices=CASES, nargs="+", default=list(LINES))
    parser.add_argument("--compare")
    args = parser.parse_args()
    if not args.name or Path(args.name).name != args.name or args.reps < 1:
        parser.error("Choose a new run name and at least one repeat")
    gpu = args.backend != "cpu"
    cuda_graphs = args.backend == "cuda"
    if not gpu:
        os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
    threads = args.threads or (4 if gpu else min(20, os.cpu_count() or 4))
    steps = args.steps or (24 if cuda_graphs else 12)
    root = ROOT / "outputs/voice_tuning"
    out = root / args.name
    out.mkdir(exist_ok=False, parents=True)
    proc = psutil.Process()
    start = time.perf_counter()
    opts = {} if args.legacy else {"compact": True}
    print("starting", args.name, proc.pid, "free MiB", round(psutil.virtual_memory().available/2**20))
    v = Voice(precision="bf16" if gpu else "fp32", graphs=cuda_graphs,
              backend=args.backend, threads=threads, **opts)
    if not gpu:
        from .gpu_fallback import enable_fast_cpu
        enable_fast_cpu(v)
    cuda = v.accelerator
    if gpu:
        cuda.synchronize()

    def memory():
        mi = proc.memory_info()
        result = dict(rss=mi.rss, peak_rss=mi.peak_wset, private=mi.private,
                      free=psutil.virtual_memory().available)
        if gpu:
            result.update(allocated=cuda.memory_allocated(), reserved=cuda.memory_reserved(),
                          peak_allocated=cuda.max_memory_allocated(), peak_reserved=cuda.max_memory_reserved())
        else:
            assert not v.torch.cuda.is_initialized()
        return {k:round(value/2**20,1) for k,value in result.items()}

    def save(name, obj):
        (out / name).write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf8")

    loaded = memory()
    print("loaded",loaded)
    v.warmup(steps=steps)
    for i, phrase in enumerate(("おはよう！", "おかえり！", "ありがとう！")):
        v.synthesize(phrase, steps, 3000 + i)
    if hasattr(v, "trim"):
        v.trim()
    ready_s = round(time.perf_counter()-start,3)
    initial = memory()
    meta = dict(options=vars(args), runtime=v.info, lines=CASES, pid=proc.pid, loaded=loaded,
                initial=initial, ready_s=ready_s, steps=steps, threads=threads)
    save("config.json", meta)
    print("ready", ready_s, initial)
    if gpu:
        cuda.reset_peak_memory_stats()
    rng = random.Random(420)
    rows = []
    with (out/"timings.jsonl").open("w",encoding="utf8") as f:
        for rep in range(args.reps):
            lines = list(args.lines)
            rng.shuffle(lines)
            for name in lines:
                seed = 3000+rep
                if gpu:
                    cuda.synchronize()
                t = time.perf_counter()
                cpu = time.process_time()
                c = v.synthesize(CASES[name],steps,seed)[0]
                if gpu:
                    cuda.synchronize()
                ms = round((time.perf_counter()-t)*1000,2)
                cpu_ms = round((time.process_time()-cpu)*1000,1)
                file = f"{name}_{seed}.wav"
                (out/file).write_bytes(c.wav)
                row = dict(line=name, steps=steps, seed=seed, count=1, ms=ms, cpu_ms=cpu_ms,
                           seconds=c.seconds, stages=c.stages_ms, peak=c.peak, memory=memory(),
                           files=[file], sha256=hashlib.sha256(c.wav).hexdigest())
                if args.compare:
                    other = root/args.compare/file
                    if other.exists():
                        row["equal"] = other.read_bytes() == c.wav
                rows.append(row)
                print(json.dumps(row), file=f, flush=True)
                print(name, seed, ms, c.seconds, row.get("equal", "-"), c.stages_ms, row["memory"]["rss"])
    end = memory()
    if hasattr(v,"trim"):
        v.trim()
    idle = memory()
    medians = {name: statistics.median(r["ms"] for r in rows if r["line"] == name)
               for name in args.lines}
    save("summary.json",dict(medians=medians, end=end, idle=idle))
    print("end",end,"idle",idle,"medians",medians)


if __name__ == "__main__":
    main()

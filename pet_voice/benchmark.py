"""Interleaved real-GPU timing and sample export, using the service inference path."""

import argparse
import itertools
import json
import random
import statistics
import time
from pathlib import Path

from .engine_types import GREETING, ROOT, STEPS
from .gpu_fallback import gpu_voice_class

Voice = gpu_voice_class()

LINES = {
    "short": "おはよう！",
    "name": GREETING,
    "long": "今日はいい天気だから、駅の近くのパン屋さんまで、一緒に散歩に行こうよ。",
    "warm": "[gentle, reassuring]今日も一日、お疲れさま。",
    "question": "[playful, teasing]もしかして、また寝坊したの？",
    "break": "少し休んでから、続きをやろうね。",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", help="New directory under outputs/voice_bench")
    parser.add_argument("--steps", type=int, choices=STEPS, nargs="+", default=STEPS)
    parser.add_argument("--lines", choices=LINES, nargs="+", default=["short", "name", "long"])
    parser.add_argument("--counts", choices=(1, 3), type=int, nargs="+", default=[1, 3])
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--graphs", action="store_true")
    parser.add_argument("--dynamic", action="store_true")
    parser.add_argument("--precision", choices=["bf16", "fp32"], default="bf16")
    args = parser.parse_args()
    if Path(args.run).name != args.run or args.repeats < 1:
        parser.error("Choose a new run name and at least one repeat")
    out = ROOT / "outputs/voice_bench" / args.run
    out.mkdir(parents=True, exist_ok=False)
    voice = Voice(precision=args.precision, merge=not args.dynamic, graphs=args.graphs)
    voice.warmup()
    cuda = voice.torch.cuda
    settings = list(itertools.product(args.lines, args.steps, args.counts))
    for name, count in itertools.product(args.lines, args.counts):
        voice.synthesize(LINES[name], 8, 1, candidates=count)
    print(voice.info)
    meta = dict(options=vars(args), runtime=voice.info, lines={k: LINES[k] for k in args.lines})
    (out / "config.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf8")
    rng = random.Random(156)
    rows = []
    with (out / "timings.jsonl").open("w", encoding="utf8") as log:
        for rep in range(args.repeats):
            rng.shuffle(settings)
            for name, steps, count in settings:
                if cuda.mem_get_info()[0] < 700 * 2**20:
                    cuda.empty_cache()
                if cuda.mem_get_info()[0] < 350 * 2**20:
                    raise RuntimeError("GPU memory pressure, stop before the next batch.")
                cuda.synchronize()
                cuda.reset_peak_memory_stats()
                replays = voice.graphs.replays if voice.graphs else 0
                start = time.perf_counter()
                clips = voice.synthesize(LINES[name], steps, 3000 + rep, candidates=count)
                cuda.synchronize()
                ms = round(1000 * (time.perf_counter() - start), 2)
                assert len(clips) == count
                files = []
                for i, clip in enumerate(clips):
                    file = f"{name}_{steps:02d}_n{count}_r{rep + 1}_{i + 1}.wav"
                    (out / file).write_bytes(clip.wav)
                    files.append(file)
                row = dict(
                    line=name, steps=steps, count=count, rep=rep + 1, ms=ms,
                    seed=clips[0].seed, seconds=clips[0].seconds,
                    rtf=round(ms / (1000 * clips[0].seconds), 4),
                    peak_mib=round(cuda.max_memory_allocated() / 2**20),
                    graph_steps=voice.graphs.replays - replays if voice.graphs else 0,
                    stages_ms=clips[0].stages_ms,
                    peaks=[c.peak for c in clips], files=files,
                )
                print(json.dumps(row), file=log, flush=True)
                rows.append(row)
            print(f"Repeat {rep + 1}: {len(rows)} requests complete")
    for name, steps, count in sorted(settings):
        subset = [r for r in rows if (r["line"], r["steps"], r["count"]) == (name, steps, count)]
        print(name, steps, count, statistics.median(r["ms"] for r in subset), "ms")


if __name__ == "__main__":
    main()

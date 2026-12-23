from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pet_voice import engine
import hashlib, io, json, random, statistics, wave
OUT = ROOT / "outputs" / "voice_bench" / "step_sweep_3000_lora"
OUT.mkdir(parents=True, exist_ok=True)
STEPS = (8, 12, 16, 20, 24, 30, 40)
SEEDS = (3000, 3001, 3002)
LINES = {
    "short": "おはよう！",
    "greeting": "あさくらつき、また会えたね！",
    "long": "今日はいい天気だから、駅の近くのパン屋さんまで、一緒に散歩に行こうよ。",
    "gentle": "[gentle, reassuring]今日も一日、お疲れさま。",
    "question": "[playful, teasing]もしかして、また寝坊したの？",
    "rest": "少し休んでから、続きをやろうね。",
}
for step in STEPS:
    (OUT / str(step)).mkdir(exist_ok=True)

voice = engine.Voice()
rows = []
try:
    voice.warmup(steps=24)
    base = voice._base
    # Pair every step count on identical text/seed; rotate execution order reproducibly.
    for line_id, (name, text) in enumerate(LINES.items()):
        for seed_id, seed in enumerate(SEEDS):
            order = list(STEPS)
            random.Random(7301 + line_id * 17 + seed_id).shuffle(order)
            for steps in order:
                clip = voice.synthesize(text, steps=steps, seed=seed)[0]
                with wave.open(io.BytesIO(clip.wav), "rb") as wav:
                    params = (wav.getnchannels(), wav.getsampwidth(), wav.getframerate(), wav.getnframes())
                    pcm = wav.readframes(wav.getnframes())
                if params[:3] != (1, 2, 48000) or not params[3] or not any(pcm):
                    raise RuntimeError(f"Invalid WAV: {name=} {seed=} {steps=} {params=}")
                path = OUT / str(steps) / f"{name}_{seed}.wav"
                path.write_bytes(clip.wav)
                rows.append({
                    "steps": steps, "name": name, "text": text, "seed": seed,
                    "seconds": clip.seconds, "ms": clip.ms, "stages_ms": clip.stages_ms,
                    "peak": clip.peak, "frames": params[3], "wav_bytes": len(clip.wav),
                    "sha256": hashlib.sha256(clip.wav).hexdigest(),
                    "file": path.relative_to(OUT).as_posix(),
                })
                print(f"{steps:2} {name:8} seed={seed} {clip.ms:7.2f} ms {clip.seconds:.2f}s", flush=True)
    import urllib.request
    with urllib.request.urlopen(base + "/monitor", timeout=5) as response:
        monitor = json.load(response)
    with urllib.request.urlopen(base + "/healthz", timeout=5) as response:
        health = json.load(response)
finally:
    voice.close()

(OUT / "timings.jsonl").write_text("".join(json.dumps(x, ensure_ascii=False)+"\n" for x in rows), encoding="utf-8")
summary = {}
for steps in STEPS:
    group = [r for r in rows if r["steps"] == steps]
    summary[str(steps)] = {
        "count": len(group),
        "median_ms": round(statistics.median(r["ms"] for r in group), 2),
        "mean_ms": round(statistics.mean(r["ms"] for r in group), 2),
        "median_rf_ms": round(statistics.median(r["stages_ms"].get("sample", 0) for r in group), 2),
        "min_ms": round(min(r["ms"] for r in group), 2),
        "max_ms": round(max(r["ms"] for r in group), 2),
        "median_audio_seconds": round(statistics.median(r["seconds"] for r in group), 3),
        "unique_waveforms": len({r["sha256"] for r in group}),
    }
summary["runtime"] = {
    "engine": "Rust RSVK", "model": "fubuki_rust_lora_3000_merged",
    "backend": health.get("backend"), "dtype": health.get("dtype"),
    "codec_math": health.get("codec_math"),
    "jobs_finished": monitor.get("jobs_finished"), "failed": monitor.get("failed"),
    "pool_reserved_mib": round(monitor.get("memory", {}).get("reserved", 0)/2**20,1),
    "pool_peak_mib": round(monitor.get("memory", {}).get("peak", 0)/2**20,1),
    "host_rss_mib": round(monitor.get("host", {}).get("rss", 0)/2**20,1),
}
(OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
print("SUMMARY")
print(json.dumps(summary, ensure_ascii=False, indent=2))


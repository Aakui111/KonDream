"""Local step sweep validation. Does not change deployed voice configuration."""
from __future__ import annotations
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import random
import statistics
import sys
import time
import urllib.request
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT / "outputs/voice_bench/step_sweep_3000_lora/validation"
STEPS = (8, 12, 16, 24, 40)
SEEDS = (4101, 5203, 6307, 7409, 8513)
LINES = {
    "welcome": "おかえりなさい。今日も会えてうれしいな。ゆっくりしていってね。",
    "comfort": "[gentle, reassuring]無理しなくても大丈夫だよ。疲れたときは、ちゃんと休んでね。",
    "playful": "[playful, teasing]そんなに急がなくても、ちゃんと待ってるよ。一緒に出かけようね。",
    "question": "どうしてそんなに楽しそうなの？何かいいことがあったなら、私にも教えてほしいな。",
    "surprise": "えっ、本当なの？まさかこんなところで会えるなんて、思ってもみなかったよ！",
    "plan": "明日は図書館で本を借りてから、公園の近くにある喫茶店でお茶を飲みましょう。",
    "numbers": "集合時間は午後三時です。駅の西口で、十分くらい前から待っています。",
    "instructions": "画面の右下にある青いボタンを押して、設定を保存してから、もう一度試してください。",
    "contrast": "昨日は雨が降っていたけれど、今日は空がきれいに晴れて、風も気持ちいいね。",
    "long": "買い物が終わったら、駅前の小さなパン屋さんに寄って、明日の朝ご飯を選んでから、一緒に家へ帰ろうね。",
    "promise": "すぐに答えが見つからなくても、焦らなくていいよ。少しずつ、一緒に考えていこう。",
    "goodnight": "[gentle]今日も一緒にいてくれてありがとう。暖かくして、ゆっくり眠ってね。おやすみなさい。",
}
# Declared before ASR: spelling equivalents only; raw ASR and original targets are retained.
SPELLINGS = (
    ("嬉しい", "うれしい"), ("無理", "むり"), ("大丈夫", "だいじょうぶ"),
    ("一緒", "いっしょ"), ("本当", "ほんとう"), ("気持ち", "きもち"),
    ("朝ご飯", "あさごはん"), ("朝ごはん", "あさごはん"), ("朝御飯", "あさごはん"),
    ("暖かく", "あたたかく"), ("温かく", "あたたかく"), ("お休み", "おやすみ"),
    ("午後3時", "午後三時"), ("10分", "十分"), ("三時", "3時"),
    ("十分", "10分"), ("もう1度", "もういちど"), ("もう一度", "もういちど"),
    ("あったかく", "あったかく"),
)


def dump(name, value):
    (OUT / name).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def generate():
    from pet_voice import engine
    OUT.mkdir(parents=True, exist_ok=True)
    for s in STEPS:
        (OUT / str(s)).mkdir(exist_ok=True)
    if (OUT / "timings.jsonl").exists():
        raise RuntimeError("Validation already exists; preserving previous results.")
    manifest = {
        "steps": STEPS, "seeds": SEEDS, "lines": LINES,
        "model": "outputs/fubuki_rust_lora_3000_merged/Irodori-TTS-v5-Small/model.safetensors",
        "active_config": (engine.RUNTIME / "config.yaml").read_text(encoding="utf-8"),
        "engine_sha256": hashlib.sha256(engine.BINARY.read_bytes()).hexdigest(),
        "reference_sha256": hashlib.sha256(engine.REFERENCE.read_bytes()).hexdigest(),
        "spelling_equivalences": SPELLINGS,
        "order": "Reproducibly shuffled step order within each paired text/seed block",
        "selection_rule": "Fastest candidate with exact transcript count >= 24-step baseline and total normalized edits <= baseline. ASR-only recommendation, not perceptual optimum.",
        "limits": "12 new synthetic prompt templates x 5 seeds, no human listening or speaker similarity test. ASR is a proxy and spelling/recognizer errors remain possible.",
    }
    with (ROOT / manifest["model"]).open("rb") as f:
        manifest["model_sha256"] = hashlib.file_digest(f, "sha256").hexdigest()
    dump("config.json", manifest)
    voice = engine.Voice()
    try:
        voice.warmup(steps=24)
        for s in STEPS:
            voice.synthesize("準備ができたよ。", steps=s, seed=100)[0]
        with (OUT / "timings.jsonl").open("w", encoding="utf-8") as log:
            block = 0
            for name, text in LINES.items():
                for seed in SEEDS:
                    order = list(STEPS)
                    random.Random(98371 + block).shuffle(order)
                    for s in order:
                        clip = voice.synthesize(text, steps=s, seed=seed)[0]
                        raw, _ = voice._urlopen("/monitor")
                        m = json.loads(raw)
                        assert m["last"]["steps"] == s and m["last"]["seed"] == seed
                        with wave.open(io.BytesIO(clip.wav), "rb") as wav:
                            assert (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) == (1, 2, 48000)
                            frames = wav.getnframes()
                        file = f"{s}/{name}_{seed}.wav"
                        (OUT / file).write_bytes(clip.wav)
                        row = dict(steps=s, name=name, seed=seed, file=file, ms=clip.ms,
                                   frames=frames, seconds=clip.seconds, peak=clip.peak,
                                   sha256=hashlib.sha256(clip.wav).hexdigest(),
                                   engine=m["last"], memory=m.get("memory"), cuda=m.get("cuda"), host=m.get("host"))
                        print(json.dumps(row, ensure_ascii=False), file=log, flush=True)
                    block += 1
                print(f"Generated {block * len(STEPS)}/{len(LINES) * len(SEEDS) * len(STEPS)} samples ({name})", flush=True)
            dump("final_monitor.json", m)
    finally:
        voice.close()
    print("Validation generation complete; Rust engine closed.", flush=True)


def evaluate():
    import ctypes
    dlls = ROOT / "Irodori-TTS/.venv/Lib/site-packages/torch/lib"
    dll_handle = os.add_dll_directory(str(dlls))
    os.environ["PATH"] = str(dlls) + os.pathsep + os.environ.get("PATH", "")
    cublas = ctypes.WinDLL(str(dlls / "cublas64_12.dll"))
    import numpy as np
    import soundfile as sf
    from faster_whisper import WhisperModel
    from pet_voice.transcribe import normalize, distance

    def norm(text):
        # Project normalization followed by the fixed spelling mapping.
        text = normalize(text)
        for a, b in SPELLINGS:
            text = text.replace(normalize(a), normalize(b))
        return text

    model = WhisperModel(str(ROOT / "Whisper语音识别模型/whisper-medium"),
                         device="cuda", compute_type="float16", cpu_threads=4, local_files_only=True)
    taps = np.sinc(np.arange(-48, 49) * .31) * np.hanning(97)
    taps = (taps / taps.sum()).astype("float32")
    rows = [json.loads(x) for x in (OUT / "timings.jsonl").read_text(encoding="utf-8").splitlines()]
    asr_file = OUT / "whisper-medium-cuda.jsonl"
    done = {json.loads(x)["file"] for x in asr_file.read_text(encoding="utf-8").splitlines()} if asr_file.exists() else set()
    with asr_file.open("a", encoding="utf-8") as log:
        for i, row in enumerate(rows, 1):
            if row["file"] in done:
                continue
            audio, rate = sf.read(OUT / row["file"], dtype="float32")
            assert rate == 48000 and audio.ndim == 1
            samples = np.convolve(audio, taps, mode="same")[::3].copy()
            segments, _ = model.transcribe(samples, language="ja", beam_size=5,
                                           temperature=0, condition_on_previous_text=False, vad_filter=False)
            heard = "".join(x.text for x in segments)
            target = norm(LINES[row["name"]])
            record = dict(file=row["file"], steps=row["steps"], name=row["name"], seed=row["seed"],
                          heard=heard, target=LINES[row["name"]], normalized_heard=norm(heard),
                          normalized_target=target, edits=distance(target, norm(heard)), ref_chars=len(target),
                          project_edits=distance(normalize(LINES[row["name"]]), normalize(heard)))
            print(json.dumps(record, ensure_ascii=False), file=log, flush=True)
            if i % 25 == 0:
                print(f"ASR {i}/{len(rows)}", flush=True)
    asr = [json.loads(x) for x in asr_file.read_text(encoding="utf-8").splitlines()]
    assert len(asr) == len(rows) == len(LINES) * len(SEEDS) * len(STEPS)
    summary = {}
    for s in STEPS:
        timings = [r for r in rows if r["steps"] == s]
        scored = [r for r in asr if r["steps"] == s]
        summary[str(s)] = dict(
            count=len(scored), median_ms=round(statistics.median(r["ms"] for r in timings), 2),
            mean_ms=round(statistics.mean(r["ms"] for r in timings), 2),
            total_ms=round(sum(r["ms"] for r in timings), 2),
            engine_median_ms=round(statistics.median(r["engine"]["total_ms"] for r in timings), 2),
            exact=sum(r["edits"] == 0 for r in scored), edits=sum(r["edits"] for r in scored),
            ref_chars=sum(r["ref_chars"] for r in scored),
            project_exact=sum(r["project_edits"] == 0 for r in scored),
            project_edits=sum(r["project_edits"] for r in scored),
            final_pool_reserved_mib=round(timings[-1]["memory"]["reserved"] / 2**20, 2),
        )
    dump("summary.json", summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("generate", "evaluate"))
    args = parser.parse_args()
    globals()[args.phase]()

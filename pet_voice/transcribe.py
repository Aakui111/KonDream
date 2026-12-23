"""Offline Whisper evaluation. Run with the workspace's .prepare Python."""

import argparse
import json
import os
import re
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def normalize(text):
    # Small, explicit reading equivalences for the Japanese evaluation set.
    text = re.sub(r"\[[^\]]*\]", "", text)
    text = unicodedata.normalize("NFKC", text)
    text = "".join(c for c in text if c.isalnum() or c == "ー")
    text = "".join(chr(ord(c) - 96) if "ァ" <= c <= "ヶ" else c for c in text)
    for word, reading in (
        ("浅倉", "あさくら"), ("朝倉", "あさくら"), ("浅蔵", "あさくら"),
        ("あさくら月", "あさくらつき"), ("会えた", "あえた"), ("逢えた", "あえた"),
        ("一日", "いちにち"), ("1日", "いちにち"), ("お疲れ様", "お疲れさま"),
        ("おつかれさま", "お疲れさま"), ("良い", "いい"), ("一緒", "いっしょ"),
        ("行こう", "いこう"), ("お早う", "おはよう"),
    ):
        text = text.replace(word, reading)
    return text


def distance(a, b):
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        row = [i]
        for j, y in enumerate(b, 1):
            row.append(min(row[-1] + 1, prev[j] + 1, prev[j - 1] + (x != y)))
        prev = row
    return prev[-1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run")
    parser.add_argument("--device", choices=["cuda", "cpu"], default="cuda")
    parser.add_argument("--model", choices=["medium", "small"], default="medium")
    parser.add_argument("--all", action="store_true", help="Include multi-candidate batches")
    args = parser.parse_args()
    dlls = ROOT / "Irodori-TTS/.venv/Lib/site-packages/torch/lib"
    if os.name == "nt" and dlls.is_dir():
        import ctypes
        _handle = os.add_dll_directory(str(dlls))
        if args.device == "cuda":
            _cublas = ctypes.WinDLL(str(dlls / "cublas64_12.dll"))
        os.environ["PATH"] = str(dlls) + os.pathsep + os.environ.get("PATH", "")
    import numpy as np
    import soundfile as sf
    from faster_whisper import WhisperModel

    taps = np.sinc(np.arange(-48, 49) * 0.31) * np.hanning(97)
    taps = (taps / taps.sum()).astype("float32")

    folder = ROOT / "outputs/voice_bench" / args.run
    config = json.loads((folder / "config.json").read_text(encoding="utf8"))
    path = ROOT / "Whisper语音识别模型" / ("whisper-" + args.model)
    whisper_device = args.device
    model = WhisperModel(
        str(path), device=whisper_device,
        compute_type="int8" if whisper_device == "cpu" else "float16",
        cpu_threads=4, local_files_only=True,
    )
    output = folder / f"whisper-{args.model}-{whisper_device}.jsonl"
    done = set()
    if output.exists():
        done = {json.loads(r)["file"] for r in output.read_text(encoding="utf8").splitlines()}
    with output.open("a", encoding="utf8") as f:
        for line in (folder / "timings.jsonl").read_text(encoding="utf8").splitlines():
            row = json.loads(line)
            if row["count"] != 1 and not args.all:
                continue
            ref = normalize(config["lines"][row["line"]])
            for file in row["files"]:
                if file in done:
                    continue
                audio, sr = sf.read(folder / file, dtype="float32")
                if sr != 48000 or audio.ndim != 1:
                    raise ValueError(file)
                samples = np.convolve(audio, taps, mode="same")[::3].copy()
                segments, _ = model.transcribe(
                    samples, language="ja", beam_size=5, temperature=0,
                    condition_on_previous_text=False, vad_filter=False,
                )
                heard = "".join(segment.text for segment in segments)
                errors = distance(ref, normalize(heard))
                print(json.dumps(dict(file=file, text=heard, normalized=normalize(heard),
                                      ref=ref, edits=errors), ensure_ascii=False), file=f, flush=True)
                if errors:
                    print(file, errors, heard)
                done.add(file)
    print(len(done), "transcribed", output)


if __name__ == "__main__":
    main()

"""Build an offline listening comparison and CSV from the local benchmark runs."""

import csv
import json
import statistics
import wave
from pathlib import Path

from .engine_types import ROOT

OUT = ROOT / "outputs/voice_bench"
RUNS = ("original", "matrix", "express", "graphs")


def read_lines(path):
    return [json.loads(line) for line in path.read_text(encoding="utf8").splitlines()]


def main():
    records = []
    lines = {}
    files = 0
    for run in RUNS:
        folder = OUT / run
        cfg = json.loads((folder / "config.json").read_text(encoding="utf8"))
        heard = {x["file"]: x for x in read_lines(folder / "whisper-medium-cuda.jsonl")}
        lines.update(cfg["lines"])
        for r in read_lines(folder / "timings.jsonl"):
            for wav in r["files"]:
                with wave.open(str(folder / wav), "rb") as stream:
                    assert stream.getframerate() == 48000 and stream.getnchannels() == 1
                    assert stream.getnframes() > 0
                files += 1
            item = heard.get(r["files"][0], {})
            records.append(dict(
                run=run, line=r["line"], steps=r["steps"], seed=r["seed"], count=r["count"],
                ms=r["ms"], seconds=r["seconds"], rtf=r["rtf"], peak_mib=r["peak_mib"],
                graph_steps=r.get("graph_steps", 0), wav=run + "/" + r["files"][0],
                text=cfg["lines"][r["line"]], whisper=item.get("text", ""), edits=item.get("edits"),
            ))
    with (OUT / "results.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=records[0].keys())
        writer.writeheader()
        writer.writerows(records)
    print("requests", len(records), "files", files)
    for n in (12, 16, 20, 24, 40):
        group = [x for x in records if x["run"] == "graphs" and x["steps"] == n]
        assert len(group) == 24 and all(x["edits"] is not None for x in group)
        print(n, "steps", sum(x["edits"] == 0 for x in group), "exact after normalization",
              {key: round(statistics.median(x["ms"] for x in group if x["line"] == key), 1)
               for key in lines})
    template = Path(__file__).with_name("comparison.html").read_text(encoding="utf8")
    payload = json.dumps(records, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    (OUT / "试听对照.html").write_text(template.replace("/*DATA*/[]", payload), encoding="utf8")


if __name__ == "__main__":
    main()

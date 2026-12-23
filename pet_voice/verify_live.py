"""Local HTTP acceptance test. Use only on an idle instance; it exercises barge-in."""

import argparse
import base64
import io
import json
import math
import statistics
import sys
import time
import wave

import httpx

from .engine_types import GREETING, ROOT


def timer():
    return time.perf_counter() * 1000


def check_wave(data, duration):
    with wave.open(io.BytesIO(data), "rb") as source:
        assert source.getframerate() == 48000 and source.getnchannels() == 1
        assert source.getsampwidth() == 2 and source.getnframes() == round(duration * 48000)
        assert any(source.readframes(source.getnframes()))


def check_ws(cli, reference):
    sys.path.insert(0, str(ROOT / ".petdeps"))
    from websockets.sync.client import connect

    url = str(cli.base_url).replace("http:", "ws:").rstrip("/") + "/v1/voice"

    def read(ws):
        return json.loads(ws.recv(timeout=8))

    with connect(url, proxy=None, max_size=8 * 2**20) as ws:
        ws.send(json.dumps(dict(text="あさくら", final=False, seed=3000)))
        assert read(ws)["type"] == "started"
        ws.send(json.dumps(dict(text="つき、また会えたね！", final=False)))
        first = read(ws)
        assert first["type"] == "audio" and first["text"] == GREETING
        assert base64.b64decode(first["wav_base64"]) == reference
        ws.send(json.dumps(dict(text="おはよう！", final=True)))
        assert read(ws)["index"] == 1
        assert read(ws) == {"type": "done", "count": 2}

    with connect(url, proxy=None) as ws:
        ws.send(json.dumps(dict(text=GREETING * 2, steps=40)))
        assert read(ws)["type"] == "started"
        time.sleep(0.1)
        ws.send(json.dumps({"interrupt": True}))
        assert read(ws)["type"] == "interrupted"
    with connect(url, proxy=None) as ws:
        ws.send('{"steps":-1}')
        assert read(ws)["type"] == "error"
    print("WebSocket OK")


def run(cli):
    health = cli.get("/health").raise_for_status().json()
    assert health["status"] == "ready", health
    assert not health["active"], "Please wait for the current turn to finish"
    for path in ["/", "/app.js", "/style.css"]:
        assert cli.get(path).status_code == 200
    result = dict(runtime=health["runtime"])
    speaker = {"text": GREETING, "steps": 24, "seed": 3000}
    assert cli.post("/v1/turns", json={}).status_code == 422
    assert cli.post("/v1/speech", json={**speaker, "steps": -1}).status_code == 422
    assert cli.post("/v1/speech", json=speaker, headers={"Origin": "https://example.org"}).status_code == 403
    assert cli.get("/health", headers={"Host": "other.invalid"}).status_code == 400

    def say(data):
        then = timer()
        response = cli.post("/v1/speech", json=data).raise_for_status()
        ms = round(timer() - then, 2)
        check_wave(response.content, float(response.headers["x-duration-seconds"]))
        return response, ms

    ref, result["first_ms"] = say(speaker)
    assert ref.headers["x-cached"] == "0"
    result["warm_ms"] = []
    result["cached_ms"] = []
    for _ in range(6):
        response, ms = say(speaker)
        assert ref.content == response.content
        result["warm_ms"].append(ms)
        cached, ms = say({"text": "おはよう！", "steps": health.get("cache_steps", 24)})
        assert cached.headers["x-cached"] == "1"
        result["cached_ms"].append(ms)
    for trial in ("warm", "cached"):
        result[trial + "_median_ms"] = round(statistics.median(result[trial + "_ms"]), 2)
    print(result)

    def create(**options):
        return cli.post("/v1/turns", json=options).raise_for_status().json()

    def send(turn, text, final):
        return cli.post("/v1/turns/" + turn["id"] + "/text",
                        json=dict(text=text, final=final)).raise_for_status().json()

    def audio(lines, index, text):
        event = json.loads(next(lines))
        assert event["type"] == "audio" and event["index"] == index and event["text"] == text
        assert len(event["mouth"]) == math.ceil(event["seconds"] * event["mouth_hz"] - 1e-8)
        assert 0 <= min(event["mouth"]) < max(event["mouth"]) <= 1
        data = base64.b64decode(event["wav_base64"], validate=True)
        check_wave(data, event["seconds"])
        return data

    turn = create(text="あさ", final=False, seed=3000)
    with cli.stream("GET", turn["stream"]) as stream:
        stream.raise_for_status()
        lines = stream.iter_lines()
        assert send(turn, "くらつき、", False)["accepted"] == 0
        then = timer()
        assert send(turn, "また会えたね！今日も", False)["accepted"] == 1
        assert audio(lines, 0, GREETING) == ref.content
        result["stream_first_ms"] = round(timer() - then, 2)
        assert send(turn, "一日、お疲れさま。少し休んでね", True)["accepted"] == 3
        audio(lines, 1, "今日も一日、お疲れさま。")
        audio(lines, 2, "少し休んでね")
        assert json.loads(next(lines)) == {"type": "done", "count": 3}
        assert list(lines) == []
    print("Incremental input and mouth track OK")

    result["cancel_ms"] = []
    for mode in ("delete", "replace", "disconnect"):
        turn = create(text=GREETING + "古い台詞だよ。", steps=40, emotion="happy")
        with cli.stream("GET", turn["stream"]) as stream:
            stream.raise_for_status()
            # Rust reports phrase/request boundaries rather than individual sampler steps.
            # Wait briefly after attaching to the already-started stream, then interrupt by turn ID.
            time.sleep(0.1)
            info = cli.get("/health").raise_for_status().json()
            if not info["active"]:
                raise RuntimeError("Synthesis finished before the cancellation check")
            then = timer()
            if mode == "delete":
                assert cli.delete("/v1/turns/" + turn["id"]).status_code == 204
            if mode == "replace":
                new = create(**speaker)
                cli.delete("/v1/turns/" + turn["id"]).raise_for_status()
            if mode != "disconnect":
                assert [json.loads(row)["type"] for row in stream.iter_lines()] == ["interrupted"]
        if mode == "disconnect":
            deadline = timer() + 3000
            while cli.get("/health").json()["active"]:
                assert timer() < deadline, "Disconnect did not release the active turn"
                time.sleep(.02)
        ms = round(timer() - then, 2)
        print(mode, ms)
        result["cancel_ms"].append(dict(mode=mode, ms=ms))
        if mode == "replace":
            with cli.stream("GET", new["stream"]) as stream:
                lines = stream.iter_lines()
                assert audio(lines, 0, GREETING) == ref.content
                assert json.loads(next(lines))["type"] == "done"
        else:
            recovered, _ = say(speaker)
            assert recovered.content == ref.content
    assert not cli.get("/health").json()["active"]
    check_ws(cli, ref.content)
    result["websocket"] = "passed"
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8876)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    with httpx.Client(base_url=f"http://127.0.0.1:{args.port}", trust_env=False, timeout=15) as client:
        report = run(client)
    if args.save:
        folder = ROOT / "outputs/voice_bench"
        folder.mkdir(exist_ok=True, parents=True)
        (folder / "live.json").write_text(json.dumps(report, indent=2), encoding="utf8")
    print("Passed")

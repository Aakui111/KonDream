"""Offline tests. No models, CUDA, audio device, browser or external services."""

import asyncio
import base64
import io
import json
import os
import select
import signal
import subprocess
import sys
import time
import unittest
import wave
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from textwrap import dedent

import numpy as np
from fastapi import HTTPException

from .engine_types import Clip, Interrupted, encode_wave
from .server import Desktop, Input
from .turns import (
    MAX_PIECE, MAX_SEGMENTS, MAX_TURN, Turn,
    denoise_hf, merge_short_pieces, mouth_track, polish_pcm, speech_rms, split_text,
)
from .runtime_paths import (
    MARKER_CONTENT, MARKER_NAME, PROJECT_ROOT, ensure_project_directory,
)

def _project_tempdir(prefix="test-"):
    root = ensure_project_directory(PROJECT_ROOT, Path(".cache/tmp"), create=True)
    temp = TemporaryDirectory(prefix=prefix, dir=root)
    (Path(temp.name) / MARKER_NAME).write_text(MARKER_CONTENT, encoding="utf-8")
    return temp


def _symlink_for_test(test_case, link: Path, target: Path, **kwargs) -> None:
    import os

    try:
        link.symlink_to(target, **kwargs)
    except OSError as exc:
        if os.name == "nt" and getattr(exc, "winerror", None) == 1314:
            test_case.skipTest("Windows symlink creation requires Developer Mode or elevated privileges")
        raise


class SplitTests(unittest.TestCase):
    def test_keep_complete_clause(self):
        text = "今日はいい天気だから、駅の近くのパン屋さんまで、一緒に散歩に行こうよ。"
        self.assertEqual(split_text(text, True), ([text], ""))
        turn = Turn()
        for c in text:
            turn.feed(c, False)
        self.assertEqual(list(turn.pending), [text])

    def test_reported_speech(self):
        text = "彼は「明日も来る？」って聞いてくれたよ。"
        self.assertEqual(split_text(text, True), ([text], ""))

    def test_basic(self):
        result = split_text("  「おかえり！」今日も3.14時間。\nよく頑張ったね")
        self.assertEqual(result, (["「おかえり！」", "今日も3.14時間。"], "よく頑張ったね"))

    def test_force_flush(self):
        self.assertEqual(split_text("えっ！？　うん", True), (["えっ！？", "うん"], ""))

    def test_long_text(self):
        text = "明日は早起きして、" + "楽しみだね" * 90
        segments, rest = split_text(text, True)
        self.assertEqual(rest, "")
        self.assertEqual("".join(segments), text)
        self.assertLessEqual(max(map(len, segments)), MAX_PIECE)
        self.assertTrue(segments[0].endswith("、"))

    def test_bad_input_does_not_change_turn(self):
        for bad in ("!", "あ" * (MAX_TURN + 1), "あ。" * (MAX_SEGMENTS + 1), "[tag]あ", "<img>"):
            turn = Turn()
            with self.assertRaises(ValueError):
                turn.feed(bad, True)
            self.assertFalse(turn.pending)
            self.assertEqual(turn.length, 0)
            self.assertFalse(turn.final)

    def test_partial(self):
        turn = Turn()
        for c in "おはよう！お疲れさま。今日は":
            turn.feed(c, False)
        self.assertEqual(list(turn.pending), ["おはよう！", "お疲れさま。"])
        self.assertEqual(turn.buffer, "今日は")
        turn.feed("いい天気", True)
        self.assertEqual(turn.pending[-1], "今日はいい天気")
        with self.assertRaises(ValueError):
            turn.feed("続き", True)

    def test_validation(self):
        self.assertIsNone(Input().steps)
        self.assertEqual(Input(engine="rust", steps=60).steps, 60)
        self.assertEqual(Input(engine="cpu", steps=16).steps, 16)
        for body in (dict(steps=15), dict(engine="rust", steps=16), dict(engine="cpu", steps=60),
                     dict(steps="20"), dict(steps=True), dict(emotion="x"),
                     dict(seed=-1), dict(lora_adapter="../other")):
            with self.assertRaises(ValueError):
                Input(**body)


class AudioTests(unittest.TestCase):
    def test_pause_accounts_for_existing_silence(self):
        from .turns import join_pause
        wav, _ = encode_wave(np.r_[np.zeros(2400), np.ones(4800)*.1], 48000)
        self.assertEqual(join_pause("いいね。", 7200, wav, 48000), wav)
        joined = join_pause("いいね。", 4800, wav, 48000)
        self.assertEqual(joined[44:], bytes(2400*2) + wav[44:])
        with wave.open(io.BytesIO(joined)) as f:
            self.assertEqual(f.getnframes(),9600)

    def test_mouth(self):
        data = np.concatenate([np.zeros(960), np.ones(960) * 2.5, np.zeros(960 * 9)])
        wav, peak = encode_wave(data, 48000)
        self.assertEqual(peak, 2.5)
        with wave.open(io.BytesIO(wav), "rb") as f:
            self.assertEqual(f.getnframes(), len(data))
            self.assertEqual(f.getnchannels(), 1)
            self.assertEqual(f.getframerate(), 48000)
        values = mouth_track(wav)
        self.assertEqual(len(values), 11)
        self.assertEqual(values[0], 0)
        self.assertGreater(values[1], 0.65)
        self.assertLess(values[-1], 0.01)

    def test_merge_short_dialogue_on_final_without_seed(self):
        text = "コンコンキーツネ！白上フブキだよ！今日はどんな一日だった？"
        self.assertEqual(merge_short_pieces(split_text(text, True)[0]), [text])
        turn = Turn()
        turn.feed(text, True)
        self.assertEqual(list(turn.pending), [text])
        seeded = Turn(seed=100)
        seeded.feed(text, True)
        self.assertEqual(len(seeded.pending), 3)
        streaming = Turn()
        streaming.feed(text, False)
        self.assertEqual(len(streaming.pending), 3)

    def test_polish_pcm_trims_fades_and_levels(self):
        rate = 48000
        # 250 ms dead head + 200 ms loud tone + 250 ms dead tail
        tone = np.sin(np.linspace(0, 2 * np.pi * 220 * 0.2, rate // 5)) * 0.25
        wav, _ = encode_wave(np.r_[np.zeros(rate // 4), tone, np.zeros(rate // 4)], rate)
        polished = polish_pcm(wav[44:], rate, target_rms=0.08)
        samples = np.frombuffer(polished, dtype="<i2").astype("float32") / 32768.0
        # Excessive dead margins should be trimmed (original 700 ms -> ~310 ms)
        self.assertLess(len(samples), int(rate * 0.4))
        # Edges should fade smoothly to near zero
        self.assertLess(abs(float(samples[0])), 0.002)
        self.assertLess(abs(float(samples[-1])), 0.002)
        # Leveling moves RMS toward target within the clamped 0.7x..1.4x range
        self.assertLess(speech_rms(polished, rate), speech_rms(wav[44:], rate))
        self.assertAlmostEqual(speech_rms(polished, rate), speech_rms(wav[44:], rate) * 0.7, delta=0.01)
        mild = polish_pcm(wav[44:], rate, target_rms=0.14)
        self.assertLess(abs(speech_rms(mild, rate) - 0.14), 0.01)

    def test_denoise_hf_preserves_voice_and_calms_fizz(self):
        rate = 48000
        t = np.arange(rate // 2, dtype="float32") / rate
        voice = np.sin(2 * np.pi * 880 * t) * 4000.0
        fizz = np.sin(2 * np.pi * 18500 * t) * 1500.0
        mixed = voice + fizz
        cleaned = denoise_hf(mixed, rate)
        spec_in = np.abs(np.fft.rfft(mixed))
        spec_out = np.abs(np.fft.rfft(cleaned))
        freqs = np.fft.rfftfreq(len(mixed), 1.0 / rate)
        voice_bin = int(np.argmin(np.abs(freqs - 880.0)))
        fizz_bin = int(np.argmin(np.abs(freqs - 18500.0)))
        # Main vocal harmonic stays virtually unchanged; 18.5 kHz fizz is strongly reduced
        self.assertGreater(spec_out[voice_bin] / spec_in[voice_bin], 0.95)
        self.assertLess(spec_out[fizz_bin] / spec_in[fizz_bin], 0.45)

    def test_invalid_samples(self):
        for values in ([], [0.0], [np.nan], [np.inf]):
            with self.assertRaises(ValueError):
                encode_wave(np.array(values), 48000)


class Dummy:
    info = {"unit_test": True}

    def __init__(self):
        self.calls = []

    def warmup(self):
        pass

    def synthesize(self, text, steps, seed, cancel=None, progress=None):
        self.calls.append((text, steps, seed))
        if progress:
            progress(0, steps)
        wav, peak = encode_wave(np.ones(960) * .2, 48000)
        return [Clip(wav, .02, 48000, seed or 0, 1, {}, peak)]


class TurnTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.desk = Desktop(Dummy)
        await self.desk.boot()
        self.desk.voice.calls.clear()

    async def asyncTearDown(self):
        self.desk.worker.shutdown()

    async def test_unset_steps_use_backend_defaults(self):
        from .engine_types import DEFAULT_STEPS

        for metadata, expected in (({}, DEFAULT_STEPS), ({"cpu_mode": "int8", "default_steps": 12}, 12),
                                   ({"default_steps": 40}, 40)):
            with self.subTest(metadata=metadata):
                class Backend(Dummy):
                    info = metadata
                desk = Desktop(Backend)
                try:
                    await desk.boot()
                    self.assertEqual(desk.default_steps, expected)
                    self.assertEqual(desk.cache_steps, expected)
                    self.assertTrue(all(call[1] == expected for call in desk.voice.calls))
                    turn = desk.begin(Input(text="今日は。"))
                    self.assertEqual(turn.steps, expected)
                    desk.finish(turn)
                    manual = desk.begin(Input(text="今日は。", steps=40))
                    self.assertEqual(manual.steps, 40)
                    desk.finish(manual)
                finally:
                    desk.worker.shutdown(wait=True, cancel_futures=True)

    async def test_release_and_reload(self):
        turn = self.desk.begin(Input(text="今日は。"))
        with self.assertRaises(HTTPException):
            await self.desk.release()
        self.assertEqual(self.desk.phase, "ready")
        self.desk.finish(turn)
        await self.desk.release()
        self.assertEqual(self.desk.phase, "idle")
        self.assertFalse(self.desk.cache)
        self.assertIsNone(self.desk.voice)
        await self.desk.boot()
        self.assertEqual(self.desk.phase, "ready")
        self.assertIn("おはよう！", self.desk.cache)

    async def test_waiting_for_more_text(self):
        turn = self.desk.begin(Input(text="おはよう！今日は", final=False))
        events = self.desk.events(turn)
        first = json.loads(await anext(events))
        self.assertTrue(first["cached"])
        self.assertTrue(base64.b64decode(first["wav_base64"]).startswith(b"RIFF"))
        self.assertEqual(self.desk.voice.calls, [])
        turn.feed("休み", True)
        remainder = [json.loads(x) async for x in events]
        self.assertEqual(remainder[0]["text"], "今日は休み")
        self.assertEqual(remainder[-1], {"type": "done", "count": 2})
        self.assertIsNone(self.desk.active)

    async def test_stale_replacement(self):
        old = self.desk.begin(Input(text="古い台詞。次の台詞。"))
        new = self.desk.begin(Input(text="新しい台詞。"))
        self.assertTrue(old.stop.is_set())
        self.assertFalse(old.pending)
        self.assertEqual([json.loads(x) async for x in self.desk.events(old)],
                         [{"type": "interrupted"}])
        self.assertIs(self.desk.active, new)
        with self.assertRaises(HTTPException):
            self.desk.begin(Input(text=""))
        self.assertIs(self.desk.active, new)

    async def test_cache_bypass(self):
        turn = self.desk.begin(Input(text="おはよう！次。", seed=67, emotion="happy"))
        events = [json.loads(x) async for x in self.desk.events(turn)]
        self.assertFalse(events[0]["cached"])
        self.assertEqual([x["seed"] for x in events[:-1]], [67, 68])
        self.assertTrue(self.desk.voice.calls[0][0].startswith("[cheerful and animated]"))

    async def test_interrupt_without_input(self):
        turn = Turn()
        waiting = asyncio.create_task(anext(turn.pieces()))
        await asyncio.sleep(0)
        turn.cancel()
        with self.assertRaises(Interrupted):
            await asyncio.wait_for(waiting, 1)

    async def test_unclaimed_request_expires(self):
        abandoned = self.desk.begin(Input(text="おかえり！"))
        self.desk._expire(abandoned)
        self.assertIsNone(self.desk.active)
        self.assertTrue(abandoned.stop.is_set())
        live = self.desk.begin(Input(text="次の台詞。"))
        live.attached = True
        self.desk._expire(live)
        self.assertIs(self.desk.active, live)
        self.desk.finish(live)

    async def test_turn_reuses_base_seed_across_segments(self):
        long_text = "今日はいい天気だよ。" + "みんなと一緒に遊ぼう。" * 6
        turn = self.desk.begin(Input(text=long_text))
        events = [json.loads(x) async for x in self.desk.events(turn)]
        audio_events = [e for e in events if e["type"] == "audio"]
        self.assertGreater(len(audio_events), 1)
        seeds = {call[2] for call in self.desk.voice.calls}
        self.assertEqual(len(seeds), 1)
        self.assertIsNotNone(next(iter(seeds)))

    async def test_timeout(self):
        with self.assertRaises(TimeoutError):
            await anext(Turn().pieces(timeout=.01))

    async def test_switch_character_via_wake(self):
        from fastapi.testclient import TestClient
        from pet_voice.server import make_app

        created = []

        def factory(character="fubuki"):
            created.append(character)
            d = Dummy()
            d.info = {**d.info, "character": character}
            return d

        app = make_app(
            lambda: factory("fubuki"),
            factories={"rust": factory, "cpu": factory},
            initial="rust",
        )
        with TestClient(app, base_url="http://127.0.0.1") as client:
            for _ in range(50):
                h = client.get("/health").json()
                if h["status"] == "ready":
                    break
                await asyncio.sleep(0.02)
            self.assertEqual(h["character"], "fubuki")
            res = client.post("/v1/wake?engine=rust&character=mio", json={})
            self.assertEqual(res.status_code, 200)
            body = res.json()
            self.assertEqual(body["character"], "mio")
            for _ in range(50):
                h = client.get("/health").json()
                if h["status"] == "ready":
                    break
                await asyncio.sleep(0.02)
            self.assertEqual(h["character"], "mio")
            self.assertEqual(h["runtime"].get("character"), "mio")
        self.assertIn("mio", created)

    async def test_wake_cpu_factory_signature_and_active_turn(self):
        from fastapi.testclient import TestClient
        from pet_voice.server import make_app

        calls = []

        def create_voice(cpu=False, character="fubuki"):
            calls.append((cpu, character))
            d = Dummy()
            d.info = {**d.info, "character": character, "cpu": cpu}
            return d

        app = make_app(
            lambda: create_voice(False, "fubuki"),
            factories={"rust": create_voice, "cpu": lambda character="fubuki": create_voice(True, character)},
            initial="rust",
        )
        with TestClient(app, base_url="http://127.0.0.1") as client:
            for _ in range(50):
                if client.get("/health").json()["status"] == "ready":
                    break
                await asyncio.sleep(0.02)

            # Active turn blocks direct /v1/release with 409.
            turn = app.state.desk.begin(Input(text="テストだよ。"))
            self.assertEqual(client.post("/v1/release", json={}).status_code, 409)
            self.assertIs(app.state.desk.active, turn)

            # /v1/wake cleanly cancels the active turn and switches character without clobbering cpu.
            res = client.post("/v1/wake?engine=rust&character=mio", json={})
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.json()["character"], "mio")
            for _ in range(50):
                h = client.get("/health").json()
                if h["status"] == "ready":
                    break
                await asyncio.sleep(0.02)
            self.assertEqual(h["character"], "mio")
            self.assertEqual(h["runtime"]["cpu"], False)
            self.assertIn((False, "mio"), calls)

            catalog = client.get("/v1/characters")
            self.assertEqual(catalog.status_code, 200)
            ids = {item["id"] for item in catalog.json()["items"]}
            self.assertTrue({"fubuki", "mio"}.issubset(ids))

    def test_canonical_wav_and_compact_roundtrip(self):
        from pathlib import Path
        from desktop.compact_weights import convert
        from .compact_model import cleanup_compact_safetensors, expand_compact_safetensors
        from .engine_types import canonical_pcm16_wav

        pcm = b"\x00\x00\x01\x00\xff\xff"
        wav = canonical_pcm16_wav(pcm, 48000)
        self.assertEqual(len(wav), 44 + len(pcm))
        self.assertEqual(wav[44:], pcm)
        with wave.open(io.BytesIO(wav), "rb") as stream:
            self.assertEqual((stream.getframerate(), stream.getnchannels(), stream.getsampwidth()), (48000, 1, 2))
            self.assertEqual(stream.readframes(stream.getnframes()), pcm)

        # Build a tiny safetensors file containing an exact BF16-aligned F32 tensor and an I8 tail tensor.
        with _project_tempdir() as tmp:
            base = Path(tmp)
            f32 = np.array([1.0, -2.5, 0.25, 3.0], dtype="<f4").tobytes()
            i8 = np.array([1, 2, -3, 4], dtype="<i1").tobytes()
            header = {
                "weight": {"dtype": "F32", "shape": [4], "data_offsets": [0, len(f32)]},
                "table": {"dtype": "I8", "shape": [4], "data_offsets": [len(f32), len(f32) + len(i8)]},
            }
            raw_hdr = json.dumps(header, separators=(",", ":")).encode("utf-8")
            raw_hdr += b" " * (-len(raw_hdr) % 8)
            orig_bytes = len(raw_hdr).to_bytes(8, "little") + raw_hdr + f32 + i8
            orig_path = base / "model.safetensors"
            orig_path.write_bytes(orig_bytes)

            convert(orig_path, base / "compact.safetensors")
            (base / "header.bin").write_bytes(len(raw_hdr).to_bytes(8, "little") + raw_hdr)
            orig_path.unlink()

            self.assertTrue(expand_compact_safetensors(orig_path))
            self.assertEqual(orig_path.read_bytes(), orig_bytes)
            marker = Path(str(orig_path) + ".kondream-expanded")
            self.assertTrue(marker.is_file())
            cleanup_compact_safetensors(orig_path, session_exit=False)
            self.assertTrue(orig_path.is_file())
            cleanup_compact_safetensors(orig_path, session_exit=True)
            self.assertFalse(orig_path.exists())
            self.assertFalse(marker.exists())
            self.assertTrue((base / "compact.safetensors").is_file())


class AccelerationTests(unittest.IsolatedAsyncioTestCase):
    def test_prefs_store_fallback_merge_and_atomic_write(self):
        from pathlib import Path
        from unittest.mock import patch
        from . import prefs_store

        with _project_tempdir() as tmp:
            store = Path(tmp) / "prefs.json"
            with patch.object(prefs_store, "STORE_PATH", store):
                # Missing file falls back to defaults.
                prefs = prefs_store.load_prefs()
                self.assertEqual((prefs.character, prefs.engine), ("fubuki", "rust"))

                # Corrupt JSON falls back safely.
                store.write_text("{bad json", encoding="utf-8")
                prefs = prefs_store.load_prefs()
                self.assertEqual((prefs.character, prefs.engine), ("fubuki", "rust"))

                # Save merges valid fields and ignores invalid ones.
                saved = prefs_store.save_prefs(character="mio", engine="cpu")
                self.assertEqual((saved.character, saved.engine), ("mio", "cpu"))
                loaded = prefs_store.load_prefs()
                self.assertEqual((loaded.character, loaded.engine), ("mio", "cpu"))

                merged = prefs_store.save_prefs(character="unknown", engine=None)
                self.assertEqual((merged.character, merged.engine), ("mio", "cpu"))
                self.assertFalse(list(Path(tmp).glob("*.tmp")))

    def test_disk_voice_cache_hit_validation_invalidation_and_lru(self):
        import os
        import time
        from pathlib import Path
        from .voice_cache import DiskVoiceCache, VoiceCacheKey

        wav, peak = encode_wave(np.ones(960) * 0.2, 48000)
        clip = Clip(wav, 0.02, 48000, 3000, 12.5, {"sample": 10.0}, peak)

        with _project_tempdir() as tmp:
            cache = DiskVoiceCache(cache_dir=Path(tmp), max_entries=2)
            k1 = VoiceCacheKey("rev1", "fubuki", "a", 100, 40, "neutral", None, "おはよう！")
            k2 = VoiceCacheKey("rev1", "fubuki", "a", 100, 40, "neutral", None, "おかえり！")
            k3 = VoiceCacheKey("rev1", "fubuki", "a", 100, 40, "neutral", None, "ありがとう！")

            cache.put(k1, clip)
            hit = cache.get(k1)
            self.assertIsNotNone(hit)
            self.assertEqual(hit.wav, wav)
            self.assertEqual(hit.ms, 0.0)
            self.assertEqual(hit.seed, 3000)

            # Different model_mtime_ns invalidates cache lookup.
            k1_new = VoiceCacheKey("rev1", "fubuki", "a", 200, 40, "neutral", None, "おはよう！")
            self.assertIsNone(cache.get(k1_new))

            # Corrupt/short WAV header is rejected.
            bad_wav = Path(tmp) / f"{k1.digest()}.wav"
            bad_wav.write_bytes(b"NOPE" + b"\x00" * 50)
            self.assertIsNone(cache.get(k1))

            # Restore k1, insert k2 and k3 with staggered mtimes; k1 oldest -> evicted.
            cache.put(k1, clip)
            now = time.time()
            for idx, key in enumerate((k1,)):
                for ext in (".wav", ".json"):
                    os.utime(Path(tmp) / f"{key.digest()}{ext}", (now - 30, now - 30))
            cache.put(k2, clip)
            for ext in (".wav", ".json"):
                os.utime(Path(tmp) / f"{k2.digest()}{ext}", (now - 20, now - 20))
            cache.put(k3, clip)
            self.assertIsNone(cache.get(k1))
            self.assertIsNotNone(cache.get(k2))
            self.assertIsNotNone(cache.get(k3))

    def test_voice_pool_eviction_and_lru(self):
        from .voice_pool import VoicePool

        pool1 = VoicePool(max_resident=1)
        self.assertEqual(pool1.put_warm(("rust", "fubuki"), "v_f"), [])
        self.assertEqual(pool1.put_warm(("rust", "mio"), "v_m"), ["v_f"])
        self.assertIsNone(pool1.get_warm(("rust", "fubuki")))
        self.assertEqual(pool1.get_warm(("rust", "mio")), "v_m")

        pool2 = VoicePool(max_resident=2)
        self.assertEqual(pool2.put_warm(("rust", "fubuki"), "v_f"), [])
        self.assertEqual(pool2.put_warm(("rust", "mio"), "v_m"), [])
        # Touch fubuki so mio becomes LRU.
        self.assertEqual(pool2.get_warm(("rust", "fubuki")), "v_f")
        self.assertEqual(pool2.put_warm(("cpu", "fubuki"), "v_cf"), ["v_m"])
        self.assertEqual(pool2.get_warm(("rust", "fubuki")), "v_f")
        self.assertIsNone(pool2.get_warm(("rust", "mio")))

    def test_create_engine_instance_dispatches_rust_voice(self):
        from unittest.mock import patch
        from . import worker

        sentinel = object()
        with patch.object(worker, "RustVoice", return_value=sentinel) as rust_cls:
            result = worker.create_engine_instance(cpu=False, gpu_backup=False, character="mio")
            self.assertIs(result, sentinel)
            rust_cls.assert_called_once_with(character="mio")

    async def test_wake_pool_warm_hit_and_max_resident_one_order(self):
        from fastapi.testclient import TestClient
        from .server import make_app

        events = []

        class TrackedDummy(Dummy):
            def __init__(self, char):
                super().__init__()
                self.char = char
                self.info = {"unit_test": True, "character": char}
                events.append(("create", char))

            def close(self):
                events.append(("close", self.char))

        # max_resident=1: old voice MUST close BEFORE new voice is created.
        app1 = make_app(
            lambda: TrackedDummy("fubuki"),
            factories={"rust": TrackedDummy},
            initial="rust",
            max_resident=1,
        )
        with TestClient(app1, base_url="http://127.0.0.1") as client:
            for _ in range(50):
                if client.get("/health").json()["status"] == "ready":
                    break
                await asyncio.sleep(0.02)
            res = client.post("/v1/wake?engine=rust&character=mio", json={})
            self.assertEqual(res.status_code, 200)
            for _ in range(50):
                if client.get("/health").json()["status"] == "ready":
                    break
                await asyncio.sleep(0.02)
        self.assertEqual(
            events,
            [("create", "fubuki"), ("close", "fubuki"), ("create", "mio"), ("close", "mio")],
        )

        # max_resident=2: switching back to fubuki is a warm hit (no second create).
        events.clear()
        app2 = make_app(
            lambda: TrackedDummy("fubuki"),
            factories={"rust": TrackedDummy},
            initial="rust",
            max_resident=2,
        )
        with TestClient(app2, base_url="http://127.0.0.1") as client:
            for _ in range(50):
                if client.get("/health").json()["status"] == "ready":
                    break
                await asyncio.sleep(0.02)
            client.post("/v1/wake?engine=rust&character=mio", json={})
            for _ in range(50):
                if client.get("/health").json()["status"] == "ready":
                    break
                await asyncio.sleep(0.02)
            res_back = client.post("/v1/wake?engine=rust&character=fubuki", json={})
            self.assertEqual(res_back.status_code, 200)
            self.assertEqual(res_back.json()["status"], "ready")
            self.assertEqual(res_back.json()["character"], "fubuki")
        self.assertEqual(events.count(("create", "fubuki")), 1)
        self.assertEqual(events.count(("create", "mio")), 1)
        self.assertEqual(len([e for e in events if e[0] == "close"]), 2)

    async def test_prefetch_endpoint(self):
        from unittest.mock import patch
        from fastapi.testclient import TestClient
        from . import server

        app = server.make_app(Dummy, initial="rust")
        with patch.object(server, "prefetch_character_assets", return_value=True) as mock_prefetch:
            with TestClient(app, base_url="http://127.0.0.1") as client:
                ok_res = client.post("/v1/prefetch?character=mio", json={})
                self.assertEqual(ok_res.status_code, 200)
                self.assertEqual(ok_res.json(), {"queued": True, "character": "mio"})
                mock_prefetch.assert_called_once_with("mio")

                bad_res = client.post("/v1/prefetch?character=not_real", json={})
                self.assertEqual(bad_res.status_code, 422)

    def test_soft_cancel_keeps_process_warm_within_grace(self):
        import threading
        import time
        from unittest.mock import patch
        from . import engine

        voice = object.__new__(engine.Voice)
        voice._reference = "ref.wav"
        voice._base = "http://127.0.0.1:1"
        voice._ensure_started = lambda: None
        voice._log_tail = lambda: ""
        voice._close_log = lambda: None

        class AliveProc:
            def poll(self):
                return None

        voice._process = AliveProc()
        wav, _ = encode_wave(np.ones(960) * 0.2, 48000)
        headers = {"X-TTS-Stats": json.dumps({"seed": 42, "total_ms": 150})}
        stop_calls = []
        voice._stop_process = lambda *, force=False: stop_calls.append(force)

        def slow_urlopen(_path, _payload=None, *, timeout=5):
            time.sleep(0.15)
            return wav, headers

        voice._urlopen = slow_urlopen
        cancel = threading.Event()
        timer = threading.Timer(0.03, cancel.set)
        timer.start()
        try:
            with self.assertRaises(Interrupted):
                voice.synthesize("おはよう！", steps=40, cancel=cancel)
        finally:
            timer.cancel()
        self.assertEqual(stop_calls, [])

        # Subsequent call still works without restart because process stayed alive.
        clips = voice.synthesize("おはよう！", steps=40)
        self.assertEqual(len(clips), 1)
        self.assertEqual(clips[0].seed, 42)
        self.assertEqual(stop_calls, [])

    def test_soft_cancel_force_kills_after_grace_timeout(self):
        import threading
        import time
        from unittest.mock import patch
        from . import engine

        voice = object.__new__(engine.Voice)
        voice._reference = "ref.wav"
        voice._base = "http://127.0.0.1:1"
        voice._ensure_started = lambda: None
        voice._log_tail = lambda: ""
        voice._close_log = lambda: None

        class AliveProc:
            def poll(self):
                return None

        voice._process = AliveProc()
        release = threading.Event()
        stop_calls = []

        def fake_stop(*, force=False):
            stop_calls.append(force)
            release.set()

        voice._stop_process = fake_stop

        def stuck_urlopen(_path, _payload=None, *, timeout=5):
            release.wait(2.0)
            raise OSError("closed")

        voice._urlopen = stuck_urlopen
        cancel = threading.Event()
        cancel.set()
        with patch.object(engine, "GRACEFUL_CANCEL_S", 0.1):
            # Trigger cancel right after _post_synthesize_interruptible starts.
            cancel.clear()
            timer = threading.Timer(0.02, cancel.set)
            timer.start()
            try:
                with self.assertRaises(Interrupted):
                    voice.synthesize("おはよう！", steps=40, cancel=cancel)
            finally:
                timer.cancel()
                release.set()
        self.assertEqual(stop_calls, [True])

    def test_cacheable_phrases_include_all_greeting_and_welcome_back_pieces(self):
        from .characters import CHARACTERS

        desk = Desktop(Dummy)
        try:
            for char_id, spec in CHARACTERS.items():
                desk.character = char_id
                cacheable = desk._cacheable_phrases()
                lines = ([spec.greeting_ja] if spec.greeting_ja else []) + list(spec.welcome_back_ja)
                self.assertTrue(lines, f"{char_id} should have greeting/welcome_back lines")
                for line in lines:
                    turn = Turn()
                    turn.feed(line, True)
                    for piece in turn.pending:
                        self.assertIn(piece, cacheable, f"missing piece {piece!r} for {char_id}")
        finally:
            desk.worker.shutdown(wait=True, cancel_futures=True)

    async def test_prewarm_resumes_after_initial_greeting_turn_finishes(self):
        from pathlib import Path
        from unittest.mock import patch
        from .characters import CHARACTERS
        from .turns import canonical_tts_pieces
        from .voice_cache import DiskVoiceCache

        with _project_tempdir() as tmp:
            disk_cache = DiskVoiceCache(cache_dir=Path(tmp))
            desk = Desktop(Dummy, disk_cache=disk_cache)
            try:
                with (
                    patch.object(Desktop, "PREWARM_IDLE_DELAY_S", 0.01),
                    patch.object(Desktop, "PREWARM_INTER_PIECE_DELAY_S", 0.0),
                ):
                    await desk.boot()
                    first_task = desk._prewarm_task
                    self.assertIsNotNone(first_task)

                    # Simulate frontend tryAutoGreet() interrupting the initial prewarm.
                    turn = desk.begin(Input(text="おはよう！"))
                    self.assertTrue(first_task.cancelled() or first_task.cancelling())
                    desk.finish(turn, result="done")

                    resumed_task = desk._prewarm_task
                    self.assertIsNotNone(resumed_task)
                    self.assertIsNot(resumed_task, first_task)
                    await resumed_task

                spec = CHARACTERS["fubuki"]
                expected_pieces = set()
                for line in [spec.greeting_ja, *spec.welcome_back_ja]:
                    expected_pieces.update(canonical_tts_pieces(line))
                warm_cache = desk._warm_state[("rust", "fubuki")][0]
                for piece in expected_pieces:
                    self.assertIn(piece, desk.cache)
                    self.assertIn(piece, warm_cache)
                    key = desk._cache_key(piece, desk.cache_steps, "neutral", None)
                    self.assertIsNotNone(disk_cache.get(key), f"missing disk cache for {piece!r}")

                self.assertIn(("rust", "fubuki"), desk._prewarmed_done)
                desk._start_prewarm()
                self.assertIsNone(desk._prewarm_task)
            finally:
                desk._cancel_prewarm()
                desk.worker.shutdown(wait=True, cancel_futures=True)

    async def test_same_character_wake_cancels_prewarm_and_sets_event(self):
        from pathlib import Path
        from unittest.mock import patch
        from fastapi.testclient import TestClient
        from .server import make_app
        from .voice_cache import DiskVoiceCache

        with _project_tempdir() as tmp:
            disk_cache = DiskVoiceCache(cache_dir=Path(tmp))
            with (
                patch.object(Desktop, "PREWARM_IDLE_DELAY_S", 30.0),
                patch.object(Desktop, "PREWARM_INTER_PIECE_DELAY_S", 0.0),
            ):
                app = make_app(Dummy, initial="rust", disk_cache=disk_cache)
                with TestClient(app, base_url="http://127.0.0.1") as client:
                    for _ in range(50):
                        if client.get("/health").json()["status"] == "ready":
                            break
                        await asyncio.sleep(0.02)
                    desk = app.state.desk
                    prewarm_task = desk._prewarm_task
                    prewarm_cancel = desk._prewarm_cancel
                    self.assertIsNotNone(prewarm_task)
                    self.assertIsNotNone(prewarm_cancel)
                    self.assertFalse(prewarm_cancel.is_set())

                    res = client.post("/v1/wake?engine=rust&character=fubuki", json={})
                    self.assertEqual(res.status_code, 200)
                    self.assertEqual(res.json()["character"], "fubuki")
                    self.assertTrue(prewarm_cancel.is_set())
                    self.assertTrue(prewarm_task.cancelled() or prewarm_task.cancelling())
                    self.assertIsNone(desk._prewarm_task)

    async def test_prefs_roundtrip_and_restart_restores_all_settings(self):
        from pathlib import Path
        from unittest.mock import patch
        from fastapi.testclient import TestClient
        from . import prefs_store
        from .server import make_app

        payload = {
            "character": "mio",
            "engine": "cpu",
            "voice_steps": 40,
            "ui_language": "ja",
            "chat_model": "gemini-3.5-flash-lite",
            "voice_volume": 125,
            "ui_volume": 30,
            "live2d_fps": 120,
            "live2d_aa": False,
            "avatar_zoom": 1.15,
            "outfits": {"mio": "mio/models/00014_002/00014_002.model3.json"},
            "bgm_mode": "shuffle",
            "bgm_volume": 60,
            "bgm_enabled": True,
            "bgm_track": "builtin_house_night",
        }
        with _project_tempdir() as tmp:
            store_path = Path(tmp) / "prefs.json"
            with patch.object(prefs_store, "STORE_PATH", store_path):
                app1 = make_app(Dummy, initial="rust", persist_prefs=True)
                with TestClient(app1, base_url="http://127.0.0.1") as c1:
                    before = c1.get("/v1/prefs").json()
                    with patch.object(Path, "replace", side_effect=PermissionError("denied")):
                        failed = c1.put("/v1/prefs", json=payload)
                    self.assertEqual(failed.status_code, 500)
                    self.assertEqual(c1.get("/v1/prefs").json(), before)
                    self.assertFalse(store_path.exists())
                    put_res = c1.put("/v1/prefs", json=payload)
                    self.assertEqual(put_res.status_code, 200)
                    saved = put_res.json()
                    for k, v in payload.items():
                        self.assertEqual(saved[k], v, f"mismatch on {k}")

                # Simulate full app restart with a fresh FastAPI instance.
                app2 = make_app(Dummy, initial="cpu", initial_character="mio", persist_prefs=True)
                with TestClient(app2, base_url="http://127.0.0.1") as c2:
                    for _ in range(50):
                        if c2.get("/health").json()["status"] == "ready":
                            break
                        await asyncio.sleep(0.02)
                    got = c2.get("/v1/prefs").json()
                    for k, v in payload.items():
                        self.assertEqual(got[k], v, f"restart mismatch on {k}")
                    self.assertEqual(app2.state.desk.default_steps, 40)


class RuntimePathTests(unittest.TestCase):
    def test_platform_binary_selection_and_decoder_defaults(self):
        from pathlib import Path
        from .runtime_paths import (
            configured_decoder_math, select_runtime_binary, select_runtime_monitor_binary,
        )

        with _project_tempdir() as tmp:
            root = Path(tmp)
            self.assertEqual(
                select_runtime_binary(env={}, system="windows", root=root),
                root / "pet_voice" / "rust_runtime" / "bin" / "irodori.exe",
            )
            linux_binary = select_runtime_binary(env={}, system="linux", root=root)
            self.assertEqual(linux_binary.name, "irodori")
            self.assertEqual(linux_binary.relative_to(root).parts[:3], (".cache", "irodori", "runtime"))
            self.assertIn("linux-", linux_binary.parent.name)
            self.assertEqual(
                select_runtime_binary(
                    env={"KONDREAM_IRODORI_BIN": "custom/bin/irodori"},
                    system="linux", root=root,
                ),
                (root / "custom/bin/irodori").resolve(),
            )
            self.assertEqual(
                select_runtime_monitor_binary(
                    env={"KONDREAM_IRODORI_MONITOR_BIN": "custom/bin/irodori-monitor"},
                    system="linux", root=root,
                ),
                (root / "custom/bin/irodori-monitor").resolve(),
            )
            self.assertEqual(configured_decoder_math(env={}, system="windows"), "fp16_acc32")
            self.assertEqual(configured_decoder_math(env={}, system="linux"), "auto")
            from .runtime_paths import build_child_environment, RuntimeSession
            session = RuntimeSession(
                root / "run", root / "run/cuda", root / "run/tmp", root / "run/logs/server.log"
            )
            windows_binary = root / "windows-runtime" / "irodori.exe"
            windows_env = build_child_environment(
                windows_binary, decoder_math="fp16_acc32", session=session,
                system="windows", env={"PATH": "C:/Windows/System32"},
            )
            self.assertEqual(
                windows_env["PATH"],
                f"{windows_binary.parent};C:/Windows/System32",
            )
            self.assertNotIn("LD_LIBRARY_PATH", windows_env)
            self.assertEqual(windows_env["KONDREAM_IRODORI_DECODER_MATH"], "fp16_acc32")
            self.assertEqual(
                configured_decoder_math(
                    env={"IRODORI_DECODER_MATH": "fp32", "KONDREAM_IRODORI_DECODER_MATH": "auto"},
                    system="linux",
                ),
                "auto",
            )
            self.assertEqual(
                configured_decoder_math(env={"IRODORI_DECODER_MATH": "tf32"}, system="linux"),
                "tf32",
            )
            with self.assertRaises(ValueError):
                configured_decoder_math(
                    env={"KONDREAM_IRODORI_DECODER_MATH": "unsafe"}, system="linux"
                )

    def test_project_local_environment_and_safe_cleanup(self):
        from pathlib import Path
        from .runtime_paths import (
            MARKER_CONTENT, MARKER_NAME, build_child_environment, clean_managed_artifacts,
            clean_runtime_artifacts, create_runtime_session, prepare_runtime_directory,
        )

        with _project_tempdir() as tmp:
            root = Path(tmp) / "project"
            root.mkdir()
            session = create_runtime_session(root=root)
            old_lib = root / "existing" / "cuda" / "libs"
            runtime_lib_dir = root / ".cache" / "irodori" / "runtime" / "bin"
            child = build_child_environment(
                runtime_lib_dir / "irodori",
                decoder_math="auto", session=session, system="linux",
                env={
                    "PATH": str(root / "system-bin"), "LD_LIBRARY_PATH": str(old_lib),
                    "HF_HUB_OFFLINE": "0", "TRANSFORMERS_OFFLINE": "0",
                    "IRODORI_MODELS": str(root / "user-models"), "IRO_CUDA_TF32": "1",
                },
            )
            self.assertEqual(
                child["LD_LIBRARY_PATH"],
                f"{runtime_lib_dir}:{old_lib}",
            )
            self.assertNotIn("IRODORI_MODELS", child)
            self.assertNotIn("IRO_CUDA_TF32", child)
            self.assertEqual(child["HF_HUB_OFFLINE"], "1")
            self.assertEqual(child["TRANSFORMERS_OFFLINE"], "1")
            self.assertEqual(child["KONDREAM_IRODORI_DECODER_MATH"], "auto")
            self.assertEqual(child["HOME"], str(session.root / "home"))
            self.assertEqual(child["XDG_CACHE_HOME"], str(session.root / "xdg-cache"))
            self.assertEqual(child["XDG_CONFIG_HOME"], str(session.root / "xdg-config"))
            self.assertEqual(child["XDG_DATA_HOME"], str(session.root / "xdg-data"))
            for key in (
                "HOME", "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME",
                "CUDA_CACHE_PATH", "TMPDIR", "TMP", "TEMP",
            ):
                Path(child[key]).resolve().relative_to(root.resolve())

            runtime = prepare_runtime_directory(env={}, system="linux", root=root)
            binary = runtime / "irodori"
            library = runtime / "libcublas.so.13"
            binary.write_bytes(b"user-provided runtime executable")
            library.write_bytes(b"user-provided runtime library")
            model = root / "outputs" / "voice-model.safetensors"
            reference = root / "outputs" / "reference.wav"
            model.parent.mkdir(parents=True)
            model.write_bytes(b"user model")
            reference.write_bytes(b"user reference")
            with self.assertRaises(FileExistsError):
                prepare_runtime_directory(env={}, system="linux", root=root)
            unowned = root / ".cache" / "irodori" / "runs" / "run-user-data"
            unowned.mkdir(parents=True)
            (unowned / "keep.txt").write_text("user data", encoding="utf-8")
            other_cache = root / ".cache" / "kondream-linux-setup"
            other_cache.mkdir(parents=True)
            (other_cache / "keep.txt").write_text("preserve", encoding="utf-8")
            stale_test = root / ".cache" / "irodori" / "test-runs" / "test-stale"
            stale_test.mkdir(parents=True)
            (stale_test / MARKER_NAME).write_text(MARKER_CONTENT, encoding="utf-8")

            removed = clean_managed_artifacts(root=root)
            self.assertEqual(set(removed), {session.root, stale_test})
            self.assertTrue((unowned / "keep.txt").is_file())
            self.assertEqual((other_cache / "keep.txt").read_text(encoding="utf-8"), "preserve")
            self.assertEqual(binary.read_bytes(), b"user-provided runtime executable")
            self.assertEqual(library.read_bytes(), b"user-provided runtime library")
            self.assertEqual(model.read_bytes(), b"user model")
            self.assertEqual(reference.read_bytes(), b"user reference")

            # Runtime cleanup is separate and defaults to a non-destructive listing.
            self.assertEqual(clean_runtime_artifacts(root=root), [runtime])
            self.assertTrue(binary.is_file())
            self.assertTrue(library.is_file())

    def test_project_directory_creation_rejects_symlink_escape_at_each_level(self):
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import patch
        from . import runtime_paths
        from .runtime_paths import create_runtime_session, prepare_runtime_directory

        with _project_tempdir() as tmp:
            base = Path(tmp)
            cases = (
                ("cache", Path(".cache"), create_runtime_session),
                ("irodori", Path(".cache/irodori"), prepare_runtime_directory),
                ("runtime", Path(".cache/irodori/runtime"), prepare_runtime_directory),
                ("runs", Path(".cache/irodori/runs"), create_runtime_session),
            )
            for name, relative_link, operation in cases:
                with self.subTest(level=name):
                    root = base / f"project-{name}"
                    root.mkdir()
                    outside = base / f"outside-{name}"
                    outside.mkdir()
                    link = root / relative_link
                    link.parent.mkdir(parents=True, exist_ok=True)
                    _symlink_for_test(self, link, outside, target_is_directory=True)
                    with self.assertRaisesRegex(RuntimeError, "symlink|escapes|inside project"):
                        if operation is create_runtime_session:
                            operation(root=root)
                        else:
                            operation(env={}, system="linux", root=root)
                    self.assertFalse(any(outside.iterdir()))

            root = base / "project-session"
            root.mkdir()
            outside = base / "outside-session"
            outside.mkdir()
            runs = root / ".cache" / "irodori" / "runs"
            runs.mkdir(parents=True)
            _symlink_for_test(self, runs / "run-fixed", outside, target_is_directory=True)
            with patch.object(runtime_paths.uuid, "uuid4", return_value=SimpleNamespace(hex="fixed")):
                with self.assertRaisesRegex(RuntimeError, "symlink for runtime session path"):
                    create_runtime_session(root=root)
            self.assertFalse(any(outside.iterdir()))

    def test_explicit_binary_and_monitor_paths_must_resolve_inside_project(self):
        from pathlib import Path
        from .runtime_paths import (
            RuntimeSession, build_child_environment, select_runtime_binary,
            select_runtime_monitor_binary,
        )

        with _project_tempdir() as tmp:
            base = Path(tmp)
            root = base / "project"
            root.mkdir()
            outside = base / "outside"
            outside.mkdir()
            outside_binary = outside / "irodori"
            outside_binary.write_bytes(b"mock")
            outside_monitor = outside / "irodori-monitor"
            outside_monitor.write_bytes(b"mock monitor")

            with self.assertRaisesRegex(ValueError, "KONDREAM_IRODORI_BIN.*project root"):
                select_runtime_binary(
                    env={"KONDREAM_IRODORI_BIN": str(outside_binary)},
                    system="linux", root=root,
                )
            with self.assertRaisesRegex(ValueError, "monitor binary.*project root"):
                select_runtime_monitor_binary(
                    env={"KONDREAM_IRODORI_MONITOR_BIN": str(outside_monitor)},
                    system="linux", root=root,
                )

            bin_dir = root / "bin"
            bin_dir.mkdir()
            session = RuntimeSession(
                root / ".cache/session", root / ".cache/session/cuda",
                root / ".cache/session/tmp", root / ".cache/session/logs/server.log", root,
            )
            with self.assertRaisesRegex(ValueError, "Irodori runtime binary.*project root"):
                build_child_environment(
                    outside_binary, decoder_math="auto", session=session,
                    env={}, system="linux",
                )

    def test_explicit_binary_symlink_escape_is_rejected(self):
        from pathlib import Path
        from .runtime_paths import select_runtime_binary

        with _project_tempdir() as tmp:
            base = Path(tmp)
            root = base / "project"
            root.mkdir()
            outside = base / "outside"
            outside.mkdir()
            outside_binary = outside / "irodori"
            outside_binary.write_bytes(b"mock")
            bin_dir = root / "bin"
            bin_dir.mkdir()
            link = bin_dir / "escape-irodori"
            _symlink_for_test(self, link, outside_binary)
            with self.assertRaisesRegex(ValueError, "KONDREAM_IRODORI_BIN.*project root"):
                select_runtime_binary(
                    env={"KONDREAM_IRODORI_BIN": str(link)},
                    system="linux", root=root,
                )

    def test_runtime_cleanup_requires_explicit_confirmation(self):
        from pathlib import Path
        from .runtime_paths import clean_runtime_artifacts, prepare_runtime_directory

        with _project_tempdir() as tmp:
            root = Path(tmp) / "project"
            root.mkdir()
            runtime = prepare_runtime_directory(env={}, system="linux", root=root)
            (runtime / "irodori").write_bytes(b"user-provided runtime")
            self.assertEqual(clean_runtime_artifacts(root=root), [runtime])
            self.assertTrue((runtime / "irodori").is_file())
            self.assertEqual(clean_runtime_artifacts(root=root, confirm=True), [runtime])
            self.assertFalse(runtime.exists())

    def test_runtime_revision_is_stable_and_separates_binary_platform_and_precision(self):
        from pathlib import Path
        from .runtime_paths import runtime_revision

        with _project_tempdir() as tmp:
            missing = Path(tmp) / "missing-irodori"
            env = {"KONDREAM_IRODORI_BIN": str(missing)}
            first = runtime_revision(
                missing, env=env, system="linux", machine="x86_64",
                backend="cuda", dtype="bf16", codec_math="tf32",
            )
            self.assertEqual(first, runtime_revision(
                missing, env=env, system="linux", machine="x86_64",
                backend="cuda", dtype="bf16", codec_math="tf32",
            ))
            self.assertIn("binary-missing", first)
            self.assertNotEqual(first, runtime_revision(
                missing, env=env, system="windows", machine="x86_64",
                backend="cuda", dtype="bf16", codec_math="tf32",
            ))
            self.assertNotEqual(first, runtime_revision(
                missing, env=env, system="linux", machine="x86_64",
                backend="cuda", dtype="fp16", codec_math="tf32",
            ))
            binary = Path(tmp) / "irodori"
            binary.write_bytes(b"small mock runtime")
            hashed_env = {"KONDREAM_IRODORI_BIN": str(binary)}
            hashed = runtime_revision(binary, env=hashed_env, system="linux", machine="x86_64")
            binary.write_bytes(b"different mock runtime")
            self.assertNotEqual(hashed, runtime_revision(
                binary, env=hashed_env, system="linux", machine="x86_64",
            ))

    def test_compact_fallback_ignores_windows_launcher_and_preserves_unowned_model(self):
        from pathlib import Path
        from unittest.mock import patch
        from desktop.compact_weights import convert
        from . import compact_model
        from .compact_model import cleanup_compact_safetensors, expand_compact_safetensors

        with _project_tempdir() as tmp:
            root = Path(tmp)
            original = root / "model.safetensors"
            raw = np.array([1.0, -2.5], dtype="<f4").tobytes()
            header = {"weight": {"dtype": "F32", "shape": [2], "data_offsets": [0, len(raw)]}}
            encoded = json.dumps(header, separators=(",", ":")).encode("utf-8")
            encoded += b" " * (-len(encoded) % 8)
            original.write_bytes(len(encoded).to_bytes(8, "little") + encoded + raw)
            convert(original, root / "compact.safetensors")
            (root / "header.bin").write_bytes(len(encoded).to_bytes(8, "little") + encoded)
            original.unlink()
            launcher = root / "KonDream.exe"
            launcher.write_bytes(b"mock executable")
            with (
                patch.dict("os.environ", {"KONDREAM_LAUNCHER": str(launcher)}),
                patch.object(compact_model, "_DEFAULT_FUBUKI_MODEL", original),
                patch.object(compact_model, "_windows_launcher_requested", return_value=False),
                patch.object(compact_model.subprocess, "run") as launch,
            ):
                self.assertTrue(expand_compact_safetensors(original))
                launch.assert_not_called()
            self.assertEqual(original.read_bytes(), len(encoded).to_bytes(8, "little") + encoded + raw)

            # The Windows portable launcher can remove its expansion when it exits.
            # A valid orphaned sidecar must not block a later managed expansion.
            original.unlink()
            with patch.object(compact_model, "_windows_launcher_requested", return_value=False):
                self.assertTrue(expand_compact_safetensors(original))
            self.assertTrue(Path(str(original) + ".kondream-expanded").is_file())
            cleanup_compact_safetensors(original)
            self.assertFalse(original.exists())

            marker = Path(str(original) + ".kondream-expanded")
            marker.write_text("user marker", encoding="utf-8")
            with (
                patch.object(compact_model, "_windows_launcher_requested", return_value=False),
                self.assertRaises(FileExistsError),
            ):
                expand_compact_safetensors(original)
            self.assertEqual(marker.read_text(encoding="utf-8"), "user marker")
            marker.unlink()

            launcher_source = (Path(__file__).resolve().parents[1] / "desktop" / "main.rs").read_text(
                encoding="utf-8"
            )
            cleanup_source = launcher_source.split("struct Cleanup", 1)[1].split("fn run()", 1)[0]
            self.assertIn("ownership::remove_if_owned(", cleanup_source)
            self.assertIn('"model.safetensors.kondream-expanded"', cleanup_source)
            self.assertIn('"KonDream.partial.kondream-managed"', cleanup_source)
            self.assertNotIn('fs::remove_file(self.0.join("KonDream.partial"))', cleanup_source)
            self.assertNotIn("fs::remove_file(tmp)", launcher_source)

            # A full model that predates compact mode is never claimed or deleted.
            original.write_bytes(b"pre-existing user model")
            cleanup_compact_safetensors(original)
            self.assertEqual(original.read_bytes(), b"pre-existing user model")
            partial = root / "KonDream.partial"
            partial.write_bytes(b"pre-existing partial data")
            cleanup_compact_safetensors(original)
            self.assertEqual(partial.read_bytes(), b"pre-existing partial data")


class RuntimeEngineTests(unittest.TestCase):
    @staticmethod
    def _fake_voice(engine, binary, decoder_math="auto"):
        voice = object.__new__(engine.Voice)
        voice._binary = binary
        voice._config = engine.ROOT / "pet_voice/rust_runtime/config.yaml"
        voice._decoder_math = decoder_math
        voice._session = None
        voice._process = None
        voice._port = None
        voice._base = None
        voice._log = None
        voice.info = {"engine_revision": "before-start"}
        return voice

    def test_linux_startup_argv_environment_and_actual_health_metadata(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from . import engine
        from .runtime_paths import RuntimeSession

        class Process:
            pid = 4321
            returncode = None

            def poll(self):
                return self.returncode

        with _project_tempdir(prefix="irodori-engine-mock-") as tmp:
            root = Path(tmp)
            binary_dir = root / "runtime"
            binary_dir.mkdir()
            binary = binary_dir / "irodori"
            binary.write_bytes(b"mock")
            session_root = root / "runs/run-mock"
            cuda_cache = session_root / "cuda"
            temporary = session_root / "tmp"
            logs = session_root / "logs"
            for directory in (cuda_cache, temporary, logs):
                directory.mkdir(parents=True)
            session = RuntimeSession(session_root, cuda_cache, temporary, logs / "rust_tts_server.log")
            voice = self._fake_voice(engine, binary)
            health = {
                "status": "ok", "backend": "cuda", "dtype": "bf16",
                "codec_math": "tf32", "sample_rate": 48000,
                "device": 0, "setup_ms": 12.5,
            }
            captured = {}

            def fake_popen(args, **kwargs):
                captured["args"] = args
                captured["kwargs"] = kwargs
                return Process()

            from . import runtime_paths

            def linux_child_environment(binary, *, decoder_math, session):
                return runtime_paths.build_child_environment(
                    binary, decoder_math=decoder_math, session=session, system="linux"
                )

            def linux_runtime_revision(binary, **kwargs):
                return runtime_paths.runtime_revision(
                    binary, system="linux", machine="x86_64", env={}, **kwargs
                )

            with (
                patch.dict(os.environ, {
                    "IRODORI_TILE": "",
                    "LD_LIBRARY_PATH": "/existing/cuda/libs",
                    "IRODORI_MODELS": "/must/not/inherit",
                    "IRO_CUDA_TF32": "1",
                }),
                patch.object(engine, "sys", SimpleNamespace(platform="linux")),
                patch.object(engine, "build_child_environment", side_effect=linux_child_environment),
                patch.object(engine, "runtime_revision", side_effect=linux_runtime_revision),
                patch.object(engine, "create_runtime_session", return_value=session),
                patch.object(engine, "_is_port_listening", return_value=True),
                patch.object(engine, "_assign_to_kill_on_close_job", return_value=False),
                patch.object(engine, "_get_libc_prctl"),
                patch.object(engine.signal, "SIGKILL", 9, create=True),
                patch.object(engine.subprocess, "Popen", side_effect=fake_popen),
                patch.object(engine.time, "sleep"),
            ):
                voice._urlopen = lambda path, payload=None, timeout=5: (
                    json.dumps(health).encode("utf-8"), {}
                )
                try:
                    voice._ensure_started()
                finally:
                    voice._close_log()

            args = captured["args"]
            self.assertEqual(args[:7], [
                str(binary), "--config", str(voice._config), "--backend", "cuda",
                "--dtype", "bf16",
            ])
            self.assertEqual(args[7:9], ["--decoder-math", "auto"])
            self.assertEqual(args[9:11], ["--tile", "1024"])
            self.assertEqual(args[11:14], ["serve", "--bind", f"127.0.0.1:{voice._port}"])
            self.assertIsInstance(args, list)
            kwargs = captured["kwargs"]
            self.assertEqual(kwargs["cwd"], engine.ROOT)
            self.assertTrue(callable(kwargs["preexec_fn"]))
            self.assertEqual(kwargs["env"]["LD_LIBRARY_PATH"], f"{binary_dir}:/existing/cuda/libs")
            self.assertNotIn("IRODORI_MODELS", kwargs["env"])
            self.assertNotIn("IRO_CUDA_TF32", kwargs["env"])
            self.assertEqual(kwargs["env"]["HF_HUB_OFFLINE"], "1")
            self.assertEqual(kwargs["env"]["TRANSFORMERS_OFFLINE"], "1")
            self.assertEqual(kwargs["env"]["CUDA_CACHE_PATH"], str(cuda_cache))
            self.assertEqual(kwargs["env"]["TMPDIR"], str(temporary))
            self.assertTrue(kwargs["env"]["HOME"].startswith(str(session.root)))
            self.assertTrue(kwargs["env"]["XDG_CACHE_HOME"].startswith(str(session.root)))
            self.assertTrue(kwargs["env"]["XDG_CONFIG_HOME"].startswith(str(session.root)))
            self.assertTrue(kwargs["env"]["XDG_DATA_HOME"].startswith(str(session.root)))
            self.assertEqual(voice.info["backend"], "cuda")
            self.assertEqual(voice.info["precision"], "bf16")
            self.assertEqual(voice.info["codec_math"], "tf32")
            self.assertEqual(voice.info["tile_requested"], "1024")
            self.assertIn("linux", voice.info["engine_revision"])
            self.assertIn("tf32", voice.info["engine_revision"])

    def test_windows_startup_keeps_default_popen_args(self):
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        from . import engine
        from .runtime_paths import RuntimeSession

        with _project_tempdir(prefix="irodori-win-argv-") as tmp:
            root = Path(tmp)
            binary = root / "irodori.exe"
            binary.touch()
            session = RuntimeSession(root, root / "cuda", root / "tmp", root / "server.log")
            voice = self._fake_voice(engine, binary)
            voice._free_port = lambda: 41234
            voice._urlopen = lambda *a, **kw: (
                b'{"status":"ok","backend":"cuda","dtype":"bf16","codec_math":"tf32","sample_rate":48000}',
                {},
            )
            process = Mock(pid=4321)
            process.poll.return_value = None
            with (
                patch.dict(os.environ, {"IRODORI_TILE": ""}),
                patch.object(engine, "sys", SimpleNamespace(platform="win32")),
                patch.object(engine, "create_runtime_session", return_value=session),
                patch.object(engine, "build_child_environment", return_value={}),
                patch.object(engine, "_is_port_listening", return_value=True),
                patch.object(engine, "_assign_to_kill_on_close_job", return_value=True),
                patch.object(engine, "_get_libc_prctl") as get_prctl,
                patch.object(engine.subprocess, "Popen", return_value=process) as popen,
                patch.object(engine.time, "sleep"),
            ):
                try:
                    voice._ensure_started()
                finally:
                    voice._close_log()

            popen.assert_called_once()
            self.assertEqual(popen.call_args.args, ([
                str(binary), "--config", str(voice._config), "--backend", "cuda",
                "--dtype", "bf16", "--decoder-math", "auto", "serve", "--bind",
                "127.0.0.1:41234",
            ],))
            self.assertNotIn("preexec_fn", popen.call_args.kwargs)
            self.assertIsNone(voice.info["tile_requested"])
            get_prctl.assert_not_called()

    def test_synthesize_uses_native_http_payload_and_pcm16_wav_response(self):
        import json
        from . import engine
        from .engine_types import canonical_pcm16_wav

        class Process:
            def poll(self):
                return None

        voice = object.__new__(engine.Voice)
        voice._reference = "/project/outputs/reference.wav"
        voice._base = "http://127.0.0.1:12345"
        voice._process = Process()
        voice._ensure_started = lambda: None
        pcm = b"\xe8\x03" * 960
        wav = canonical_pcm16_wav(pcm, 48000)
        headers = {"X-TTS-Stats": json.dumps({
            "seed": 42, "total_ms": 12.5, "sample_ms": 4.0, "decode_ms": 7.0,
        })}
        calls = []
        voice._urlopen = lambda path, payload=None, timeout=5: (
            calls.append((path, payload, timeout)) or (wav, headers)
        )
        progress = []
        clips = voice.synthesize("こんにちは", steps=40, seed=42, progress=lambda done, total: progress.append((done, total)))
        self.assertEqual(calls, [(
            "/v1/irodori/synthesize",
            {
                "text": "こんにちは", "num_steps": 40,
                "reference_audio": "/project/outputs/reference.wav",
                "response_format": "wav", "seed": 42,
            },
            900,
        )])
        self.assertEqual(len(clips), 1)
        self.assertEqual((clips[0].sample_rate, clips[0].seed, clips[0].seconds), (48000, 42, 0.02))
        self.assertEqual(clips[0].stages_ms, {"sample": 4.0, "decode": 7.0})
        self.assertEqual(progress, [(0, 40), (40, 40)])

    def test_runtime_missing_and_startup_errors_are_distinguishable(self):
        from pathlib import Path
        from unittest.mock import patch
        from . import engine

        with _project_tempdir() as tmp:
            missing = Path(tmp) / "missing-irodori"
            with patch.object(engine, "BINARY", missing), patch.dict("os.environ", {"KONDREAM_IRODORI_BIN": ""}):
                with self.assertRaises(engine.RuntimeBinaryMissingError):
                    engine.Voice()
            kind, _ = engine._startup_failure_message(
                "irodori: error while loading shared libraries: libcublas.so.13",
                Path("runtime.log"), 127,
            )
            self.assertIs(kind, engine.RuntimeDynamicLibraryError)
            kind, _ = engine._startup_failure_message(
                "CUDA driver unavailable", Path("runtime.log"), 1,
            )
            self.assertIs(kind, engine.RuntimeCudaInitializationError)
            kind, _ = engine._startup_failure_message("unexpected", Path("runtime.log"), 2)
            self.assertIs(kind, engine.RuntimeStartupError)

    def test_health_contract_mismatch_stops_the_child(self):
        from pathlib import Path
        from unittest.mock import patch
        from . import engine
        from .runtime_paths import RuntimeSession

        class Process:
            pid = 1
            returncode = None

            def poll(self):
                return self.returncode

        with _project_tempdir(prefix="irodori-api-mock-") as tmp:
            root = Path(tmp)
            binary = root / "irodori"
            binary.write_bytes(b"mock")
            (root / "cuda").mkdir()
            (root / "tmp").mkdir()
            (root / "logs").mkdir()
            session = RuntimeSession(root, root / "cuda", root / "tmp", root / "logs/server.log")
            voice = self._fake_voice(engine, binary)
            process = Process()
            stopped = []
            voice._stop_process = lambda *, force=False: stopped.append(force)
            voice._urlopen = lambda path, payload=None, timeout=5: (
                json.dumps({"status": "ok", "backend": "cuda", "dtype": "bf16", "sample_rate": 48000}).encode(), {}
            )
            with (
                patch.object(engine, "create_runtime_session", return_value=session),
                patch.object(engine, "_is_port_listening", return_value=True),
                patch.object(engine, "_assign_to_kill_on_close_job", return_value=False),
                patch.object(engine.subprocess, "Popen", return_value=process),
                patch.object(engine.time, "sleep"),
            ):
                with self.assertRaises(engine.RuntimeAPIIncompatibleError):
                    voice._ensure_started()
            self.assertEqual(stopped, [True])
            voice._close_log()

    def test_stop_process_graceful_and_forced_paths(self):
        from unittest.mock import patch
        from . import engine

        class Process:
            pid = 12

            def __init__(self, *, exit_on_wait):
                self.returncode = None
                self.exit_on_wait = exit_on_wait
                self.killed = False
                self.wait_timeouts = []

            def poll(self):
                return self.returncode

            def wait(self, timeout=None):
                self.wait_timeouts.append(timeout)
                if self.exit_on_wait or self.killed:
                    self.returncode = 0 if not self.killed else -9
                    return self.returncode
                raise engine.subprocess.TimeoutExpired("irodori", timeout)

            def kill(self):
                self.killed = True

        for force in (False, True):
            with self.subTest(force=force):
                voice = object.__new__(engine.Voice)
                process = Process(exit_on_wait=not force)
                voice._process = process
                voice._base = "http://127.0.0.1:1"
                voice._port = 1
                voice._log = None
                voice.info = {}
                requests = []
                voice._urlopen = lambda path, payload=None, timeout=5: (
                    requests.append((path, payload, timeout)) or (b"null", {})
                )
                with patch.object(voice, "_close_log"):
                    voice._stop_process(force=force)
                self.assertEqual(voice._process, None)
                self.assertEqual(voice._base, None)
                self.assertEqual(voice.info["status"], "stopped")
                self.assertEqual(process.killed, force)
                if force:
                    self.assertEqual(requests, [])
                else:
                    self.assertEqual(requests[0][0:2], ("/control", {"command": "exit"}))

    def test_unreaped_child_remains_tracked_after_kill_timeout(self):
        from unittest.mock import patch
        from . import engine

        class StubbornProcess:
            pid = 99

            def poll(self):
                return None

            def kill(self):
                pass

            def wait(self, timeout=None):
                raise engine.subprocess.TimeoutExpired("irodori", timeout)

        voice = object.__new__(engine.Voice)
        process = StubbornProcess()
        voice._process = process
        voice._base = "http://127.0.0.1:1"
        voice._port = 1
        voice._log = None
        voice.info = {}
        with patch.object(voice, "_close_log") as close_log:
            self.assertFalse(voice._stop_process(force=True))
        self.assertIs(voice._process, process)
        self.assertEqual(voice._base, "http://127.0.0.1:1")
        self.assertEqual(voice.info["status"], "stopping")
        close_log.assert_not_called()
        with self.assertRaisesRegex(
            engine.RuntimeStartupError, "still running after stop timeout; refusing to reuse it"
        ):
            voice._ensure_started()


class EngineTileAndPdeathsigTests(unittest.TestCase):
    def test_configured_tile_defaults_and_overrides(self):
        from unittest.mock import patch
        from . import engine

        with patch.dict(os.environ):
            os.environ.pop("IRODORI_TILE", None)
            self.assertEqual(engine._configured_tile(system="linux"), "1024")
            self.assertIsNone(engine._configured_tile(system="win32"))
            self.assertIsNone(engine._configured_tile(system="darwin"))
        for raw, expected in (
            ("4096", "4096"), ("0", "0"), ("65536", "65536"), (" 2048 ", "2048"),
            ("0" * 5000 + "2048", "2048"),
        ):
            with patch.dict(os.environ, {"IRODORI_TILE": raw}):
                self.assertEqual(engine._configured_tile(system="linux"), expected)
                self.assertEqual(engine._configured_tile(system="win32"), expected)
        for bad in ("-1", "65537", "abc", "1.5", "１", "9" * 5000):
            with patch.dict(os.environ, {"IRODORI_TILE": bad}):
                with self.assertLogs(engine.LOG, level="WARNING") as logs:
                    self.assertEqual(engine._configured_tile(system="linux"), "1024")
                    self.assertIsNone(engine._configured_tile(system="win32"))
                self.assertEqual(len(logs.records), 2)

    def test_pdeathsig_preexec_checks_prctl_and_parent(self):
        from unittest.mock import Mock, patch
        from . import engine

        for result, ppid, task_exists in ((0, 4242, True), (-1, 4242, True), (0, 1, True), (0, 4242, False)):
            with (
                self.subTest(result=result, ppid=ppid, task_exists=task_exists),
                patch.object(engine.signal, "SIGKILL", 9, create=True),
                patch.object(engine.os, "getppid", return_value=ppid),
                patch.object(engine.os.path, "exists", return_value=task_exists) as exists,
                patch.object(engine.os, "_exit") as exit_mock,
            ):
                prctl = Mock(return_value=result)
                engine._make_pdeathsig_preexec(prctl=prctl, parent_pid=4242, parent_tid=4243)()
                prctl.assert_called_once_with(1, 9, 0, 0, 0)
                if result == 0 and ppid == 4242:
                    exists.assert_called_once_with("/proc/4242/task/4243")
                if result == 0 and ppid == 4242 and task_exists:
                    exit_mock.assert_not_called()
                else:
                    exit_mock.assert_called_once_with(1)

    def test_spawn_routing_uses_persistent_thread_for_linux_only(self):
        import threading
        from unittest.mock import patch
        from . import engine

        calls = []

        def fake_popen(args, **kwargs):
            calls.append((threading.get_native_id(), kwargs))
            return object()

        caller_tids = []

        def caller(system):
            caller_tids.append(threading.get_native_id())
            engine._popen_engine_process(["dummy"], system=system, stdout=-1)

        threads = [threading.Thread(target=caller, args=("linux",), daemon=True) for _ in range(2)]
        with (
            patch.object(engine.subprocess, "Popen", side_effect=fake_popen) as popen,
            patch.object(engine, "_get_libc_prctl", return_value=lambda *a: 0) as get_prctl,
            patch.object(engine.signal, "SIGKILL", 9, create=True),
        ):
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=10)
                self.assertFalse(t.is_alive())
            get_prctl.reset_mock()
            engine._popen_engine_process(["dummy"], system="win32", stdout=-1)
            get_prctl.assert_not_called()

            error = OSError("mock spawn failure")
            popen.side_effect = error
            with self.assertRaises(OSError) as raised:
                engine._popen_engine_process(["dummy"], system="linux")
            self.assertIs(raised.exception, error)
            self.assertTrue(engine._SPAWN_THREAD.is_alive())

        self.assertEqual(len(calls), 3)
        spawn_tid_1, kw1 = calls[0]
        spawn_tid_2, kw2 = calls[1]
        self.assertEqual(spawn_tid_1, spawn_tid_2)
        self.assertNotIn(spawn_tid_1, caller_tids)
        self.assertIn("preexec_fn", kw1)
        self.assertIn("preexec_fn", kw2)
        win_tid, win_kw = calls[2]
        self.assertEqual(win_kw, {"stdout": -1})
        self.assertEqual(win_tid, threading.get_native_id())
        self.assertNotEqual(win_tid, spawn_tid_1)


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux process semantics only")
class LinuxEngineProcessTests(unittest.TestCase):
    @contextmanager
    def _helper(self, source):
        import ctypes
        from . import engine

        # Adopt orphaned grandchildren in this test so even a non-reaping PID 1
        # cannot leave zombies. Wait only for children in the helper's own group.
        prctl = engine._get_libc_prctl()
        initial = ctypes.c_int()

        def subreaper(option, arg):
            if prctl(option, arg, 0, 0, 0) != 0:
                errno = ctypes.get_errno()
                raise OSError(errno, os.strerror(errno))

        subreaper(37, ctypes.addressof(initial))  # PR_GET_CHILD_SUBREAPER
        subreaper(36, 1)  # PR_SET_CHILD_SUBREAPER
        try:
            with _project_tempdir(prefix="pdeathsig-") as tmp, subprocess.Popen(
                [sys.executable, "-B", "-E", "-s", "-c", dedent(source)],
                cwd=PROJECT_ROOT,
                env={
                    "PATH": os.defpath, "HOME": tmp, "TMPDIR": tmp, "TMP": tmp, "TEMP": tmp,
                    "XDG_CACHE_HOME": tmp, "XDG_CONFIG_HOME": tmp, "XDG_DATA_HOME": tmp,
                },
                start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            ) as helper:
                try:
                    yield helper
                finally:
                    # Also covers a child created before the helper could report its PID.
                    try:
                        os.killpg(helper.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    helper.wait(timeout=5)
                    deadline = time.monotonic() + 5
                    while True:
                        try:
                            pid, _ = os.waitpid(-helper.pid, os.WNOHANG)
                        except ChildProcessError:
                            break
                        if not pid:
                            self.assertLess(time.monotonic(), deadline, "test process group did not exit")
                            time.sleep(0.02)
        finally:
            subreaper(36, initial.value)

    def test_child_survives_short_lived_caller_thread(self):
        with self._helper("""
            import subprocess, sys, threading, time
            from pet_voice.engine import _popen_engine_process

            children = []

            def caller():
                children.append(_popen_engine_process(
                    [sys.executable, "-B", "-c", "import time; time.sleep(20)"],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                ))

            thread = threading.Thread(target=caller)
            thread.start()
            thread.join(timeout=10)
            if thread.is_alive() or not children:
                raise RuntimeError("caller thread did not complete the spawn")
            child, = children
            try:
                time.sleep(0.5)
                if child.poll() is not None:
                    raise RuntimeError("child died when its caller thread exited")
            finally:
                child.kill()
                child.wait(timeout=5)
        """) as helper:
            self.assertEqual(helper.wait(timeout=15), 0)

    def test_child_is_killed_and_reaped_after_parent_sigkill(self):
        with self._helper("""
            import subprocess, sys
            from pet_voice.engine import _popen_engine_process

            child = _popen_engine_process(
                [sys.executable, "-B", "-c", "import time; time.sleep(20)"],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            print(child.pid, flush=True)
            child.wait(timeout=30)
        """) as helper:
            ready, _, _ = select.select([helper.stdout], [], [], 10)
            self.assertTrue(ready, "outer helper did not report child PID in time")
            data = os.read(helper.stdout.fileno(), 128).strip()
            self.assertTrue(data.isdigit(), f"unexpected helper output: {data!r}")
            child_pid = int(data)
            stat = Path(f"/proc/{child_pid}/stat").read_text(encoding="utf-8")
            self.assertNotIn(stat.rsplit(")", 1)[1].split()[0], ("Z", "X", "x"))

            # Kill just the outer server here; group cleanup only runs after the assertion.
            helper.kill()
            self.assertEqual(helper.wait(timeout=5), -signal.SIGKILL)
            deadline = time.monotonic() + 3
            while True:
                pid, status = os.waitpid(child_pid, os.WNOHANG)
                if pid:
                    self.assertEqual(os.waitstatus_to_exitcode(status), -signal.SIGKILL)
                    break
                self.assertLess(time.monotonic(), deadline, f"child {child_pid} survived parent SIGKILL")
                time.sleep(0.02)


if __name__ == "__main__":
    unittest.main()

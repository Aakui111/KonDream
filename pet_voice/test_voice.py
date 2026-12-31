"""Offline tests. No models, CUDA, audio device, browser or external services."""

import asyncio
import base64
import io
import json
import unittest
import wave

import numpy as np
from fastapi import HTTPException

from .engine_types import Clip, Interrupted, encode_wave
from .server import Desktop, Input
from .turns import (
    MAX_PIECE, MAX_SEGMENTS, MAX_TURN, Turn,
    denoise_hf, merge_short_pieces, mouth_track, polish_pcm, speech_rms, split_text,
)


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
        from tempfile import TemporaryDirectory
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
        with TemporaryDirectory() as tmp:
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
            cleanup_compact_safetensors(orig_path, session_exit=False)
            self.assertTrue(orig_path.is_file())
            cleanup_compact_safetensors(orig_path, session_exit=True)
            self.assertFalse(orig_path.exists())
            self.assertTrue((base / "compact.safetensors").is_file())


class AccelerationTests(unittest.IsolatedAsyncioTestCase):
    def test_python_worker_dispatches_character_to_both_backends(self):
        import os
        import sys
        from pathlib import Path
        from unittest.mock import MagicMock, patch
        from . import gpu_fallback, worker

        for cpu in (True, False):
            pipe = MagicMock()
            pipe.recv.return_value = ("close", ())
            factory = MagicMock()
            factory.return_value.info = {}
            with (patch.object(gpu_fallback, "runtime_root", return_value=Path.cwd()),
                  patch.object(gpu_fallback, "gpu_voice_class", return_value=factory),
                  patch.object(gpu_fallback, "enable_fast_cpu"),
                  patch.object(sys, "path", sys.path.copy()), patch.dict(os.environ)):
                worker._serve(pipe, None, cpu, 2, True, False, not cpu, "sora")
                self.assertEqual(factory.call_args.kwargs["character"], "sora")
                self.assertEqual(pipe.send.call_args.args[0][0], "ok")

    def test_registered_character_portable_assets(self):
        from dataclasses import replace
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from desktop.package import stage_character
        from .characters import CHARACTERS, character_catalog
        from .gpu_backup.engine import voice_assets

        self.assertEqual(len({s.voice_latent for s in CHARACTERS.values()}), len(CHARACTERS))
        with TemporaryDirectory() as folder:
            root = Path(folder)
            out = root / "app"
            spec = replace(CHARACTERS["sora"], id="guest", voice_config=root / "config_guest.yaml",
                           voice_model=root / "guest/model.safetensors", voice_reference=root / "ref.wav",
                           voice_latent=root / "speaker.pt")
            (root / "guest/tokenizer").mkdir(parents=True)
            (root / "guest/tokenizer/config.json").write_text("{}")
            header = json.dumps({"test": {"dtype": "F32", "shape": [1], "data_offsets": [0, 4]}}).encode()
            spec.voice_model.write_bytes(len(header).to_bytes(8, "little") + header + bytes(4))
            spec.voice_config.touch()
            spec.voice_reference.touch()
            with self.assertRaises(FileNotFoundError):
                stage_character(spec, out, root)
            spec.voice_latent.write_bytes(b"guest")
            stage_character(spec, out, root)
            self.assertEqual((out / "speaker.pt").read_bytes(), b"guest")
            self.assertTrue((out / "ref.wav").is_file())
            self.assertTrue((out / "guest/header.bin").is_file())
            self.assertTrue((out / "guest/tokenizer/config.json").is_file())
            self.assertFalse((out / "guest/model.safetensors").exists())
            portable = replace(spec, voice_model=out / "guest/model.safetensors", voice_latent=out / "speaker.pt")
            with patch.dict(CHARACTERS, guest=portable):
                self.assertEqual(voice_assets("guest"), (portable, out / "guest/compact.safetensors"))
                with self.assertRaises(ValueError):
                    voice_assets("unregistered")
                def guest_status():
                    return next(row for row in character_catalog() if row["id"] == "guest")
                self.assertTrue(guest_status()["voice_ready"])
                self.assertTrue(guest_status()["cpu_assets_ready"])
                portable.voice_latent.unlink()
                self.assertFalse(guest_status()["cpu_assets_ready"])
                with self.assertRaises(FileNotFoundError):
                    voice_assets("guest")
                (out / "guest/header.bin").unlink()
                self.assertFalse(guest_status()["voice_ready"])

    def test_prefs_store_fallback_merge_and_atomic_write(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from . import prefs_store

        with TemporaryDirectory() as tmp:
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
        from tempfile import TemporaryDirectory
        from .voice_cache import DiskVoiceCache, VoiceCacheKey

        wav, peak = encode_wave(np.ones(960) * 0.2, 48000)
        clip = Clip(wav, 0.02, 48000, 3000, 12.5, {"sample": 10.0}, peak)

        with TemporaryDirectory() as tmp:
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

    def test_graph_warmup_uses_registered_steps(self):
        from unittest.mock import Mock
        from .engine_types import STEPS
        from .gpu_backup.engine import Voice

        voice = Voice.__new__(Voice)
        voice.greeting = "おはよう！"
        voice.info = {}
        voice.accelerator = None
        voice.graphs = Mock(slots={})
        voice.synthesize = Mock()
        for steps in STEPS:
            voice.synthesize.reset_mock()
            voice.warmup(steps)
            self.assertEqual([call.kwargs["steps"] for call in voice.synthesize.call_args_list],
                             [steps, steps])
            self.assertFalse(voice.graphs.warming)

    def test_release_after_warm_switch_rebuilds_selected_voice(self):
        from fastapi.testclient import TestClient
        from .server import make_app
        import time

        class TaggedVoice(Dummy):
            def __init__(self, character):
                super().__init__()
                self.character = character

        for count in (1, 2, 3):
            app = make_app(lambda: TaggedVoice("sora"), initial_character="sora",
                           factories={"rust": TaggedVoice}, max_resident=count)
            with self.subTest(count=count), TestClient(app, base_url="http://127.0.0.1") as client:
                def wake(character):
                    client.post("/v1/wake", params={"character": character}, json={}).raise_for_status()
                    for _ in range(100):
                        if client.get("/health").json()["status"] == "ready":
                            break
                        time.sleep(.01)
                    else:
                        self.fail("voice did not become ready")
                    self.assertEqual(app.state.desk.voice.character, character)
                    return app.state.desk.voice

                first = wake("sora")
                wake("mio")
                client.put("/v1/prefs", json={"voice_steps": 40}).raise_for_status()
                cached = wake("sora")
                if count > 1:
                    self.assertIs(cached, first)
                    self.assertEqual(app.state.desk.cache_steps, 24)
                self.assertEqual(client.get("/health").json()["default_steps"], 40)
                client.post("/v1/turns", json={"text": "こんにちは！"}).raise_for_status()
                self.assertEqual(app.state.desk.active.steps, 40)
                client.delete("/v1/turns/" + app.state.desk.active.id).raise_for_status()
                client.post("/v1/release", json={}).raise_for_status()
                self.assertIsNot(wake("sora"), cached)
                self.assertEqual(app.state.desk.default_steps, 40)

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
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from .characters import CHARACTERS
        from .turns import canonical_tts_pieces
        from .voice_cache import DiskVoiceCache

        with TemporaryDirectory() as tmp:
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
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from fastapi.testclient import TestClient
        from .server import make_app
        from .voice_cache import DiskVoiceCache

        with TemporaryDirectory() as tmp:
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
        from tempfile import TemporaryDirectory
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
        with TemporaryDirectory() as tmp:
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


if __name__ == "__main__":
    unittest.main()

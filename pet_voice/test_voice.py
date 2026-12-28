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
        for metadata, expected in (({}, 24), ({"cpu_mode": "int8", "default_steps": 12}, 12),
                                   ({"default_steps": 24}, 24)):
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
                    manual = desk.begin(Input(text="今日は。", steps=24))
                    self.assertEqual(manual.steps, 24)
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


if __name__ == "__main__":
    unittest.main()

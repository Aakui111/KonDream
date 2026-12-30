"""A single desktop's conversation, with incremental plain-text input."""

import asyncio
import secrets
import threading
import time
from collections import deque
from dataclasses import dataclass, field

from .engine_types import DEFAULT_STEPS, Interrupted

EMOTIONS = {
    "neutral": "",
    "happy": "[cheerful and animated]",
    "gentle": "[gentle, reassuring]",
    "playful": "[playful, teasing]",
    "surprised": "[startled, breathy]",
}
END = "。！？!?\n"
PAUSE = "、，,；;：: "
CLOSERS = "」』”’）)]"
MAX_TURN = 1200
MAX_SEGMENTS = 40
MAX_PIECE = 48
MAX_JOIN = 56


OPEN = "「『（“‘("
LINKS = ("けれども", "けれど", "だけど", "けど", "ので", "から", "ながら", "それから",
         "たら", "ても", "でも", "そして", "ですが", "のに", "ましょう")
SMALL = "ぁぃぅぇぉゃゅょっァィゥェォャュョッー゛゜"


def split_text(text, final=False):
    """Keep whole sentences when possible. Rank clause breaks with lookahead."""
    ready = []
    rest = text.lstrip()
    while rest:
        depth = 0
        cuts = []
        cut = None
        for pos, c in enumerate(rest[:MAX_PIECE + 1], 1):
            nxt = rest[pos:pos+1]
            if c in OPEN:
                depth += 1
            elif c in CLOSERS:
                depth = max(0, depth - 1)
            if c in END or (c == "." and nxt.isspace()):
                end = pos
                while end < len(rest) and rest[end] in END + CLOSERS:
                    end += 1
                if depth and (end == pos or rest[end:].startswith(("と", "って", "なんて"))):
                    continue
                if pos <= MAX_PIECE:
                    cut = end
                break
            if pos > MAX_PIECE or not nxt or nxt in END + CLOSERS + SMALL + PAUSE:
                continue
            if c.isdigit() and nxt.isdigit():
                continue
            if c in ",.:，：" and nxt.isdigit() and pos > 1 and rest[pos-2].isdigit():
                continue
            if c in PAUSE or c == "…":
                weight = 110 if not c.isspace() else 65
            elif rest[:pos].endswith(LINKS):
                weight = 72
            elif c in "はをがにへでもと" and not nxt in "てすし":
                weight = 38
            elif c.isascii() and c.isalnum() and nxt.isascii() and nxt.isalnum():
                continue
            else:
                weight = 0
            target = min(34, len(rest) / 2)
            score = weight - abs(pos-target) - 85*bool(depth) - 100*(min(pos,len(rest)-pos)<7)
            cuts.append((score,pos))
        if cut is None:
            if len(rest) > MAX_PIECE:
                cut = max(cuts)[1] if cuts else MAX_PIECE
            elif final:
                cut = len(rest)
            else:
                break
        piece = rest[:cut].strip()
        if any(c.isalnum() for c in piece):
            ready.append(piece)
        rest = rest[cut:].lstrip()
    return ready, rest


def merge_short_pieces(pieces, max_len=MAX_JOIN):
    """Merge adjacent short clauses into one continuous TTS request when safe."""
    if len(pieces) <= 1:
        return list(pieces)
    merged = []
    current = ""
    for piece in pieces:
        if not current:
            current = piece
            continue
        candidate = current + piece
        if len(candidate) <= max_len:
            current = candidate
        else:
            merged.append(current)
            current = piece
    if current:
        merged.append(current)
    return merged


def canonical_tts_pieces(text: str) -> list[str]:
    """Split and merge text identically to a final unseeded Turn."""
    pieces, rest = split_text(text, final=True)
    if rest.strip():
        pieces.append(rest.strip())
    if len(pieces) > 1:
        pieces = merge_short_pieces(pieces)
    return pieces


def speech_rms(pcm, rate):
    """Compute RMS over active 10 ms frames to avoid silence skewing loudness."""
    import numpy as np
    data = np.frombuffer(pcm, dtype="<i2").astype("float32") / 32768.0
    width = max(1, rate // 100)
    frames = len(data) // width
    if not frames:
        return 0.0
    blocks = data[:frames * width].reshape(frames, width)
    rms = np.sqrt(np.mean(blocks ** 2, axis=1))
    active = rms[rms > 0.012]
    return float(np.median(active)) if active.size else 0.0


def denoise_hf(data, rate):
    """Lightly attenuate HF vocoder fizz and inter-harmonic grain without muffling speech."""
    import numpy as np
    if rate < 24000 or data.size < 2048:
        return data
    n_fft = 1024
    hop = 256
    window = np.hanning(n_fft).astype("float32")
    pad = n_fft
    padded = np.pad(data.astype("float32"), (pad, pad), mode="constant")
    num_frames = 1 + (len(padded) - n_fft) // hop
    if num_frames < 4:
        return data

    # Build framed matrix cleanly using stride tricks (read-only view).
    stride = padded.strides[0]
    frames = np.lib.stride_tricks.as_strided(
        padded, shape=(num_frames, n_fft), strides=(hop * stride, stride)
    )
    spec = np.fft.rfft(frames * window, axis=1)
    mag = np.abs(spec)
    freqs = np.fft.rfftfreq(n_fft, 1.0 / rate).astype("float32")

    # 1. Smooth HF roll-off above 12.5 kHz to calm DACVAE ultrasonic fizz while keeping clarity.
    hf_gain = np.ones_like(freqs)
    t1 = (freqs >= 12500.0) & (freqs <= 17500.0)
    hf_gain[t1] = 0.69 + 0.31 * np.cos(np.pi * (freqs[t1] - 12500.0) / 5000.0)
    t2 = (freqs > 17500.0) & (freqs <= 22000.0)
    hf_gain[t2] = 0.265 + 0.115 * np.cos(np.pi * (freqs[t2] - 17500.0) / 4500.0)
    hf_gain[freqs > 22000.0] = 0.15

    # 2. Gentle Wiener-style suppression of weak inter-harmonic noise above 5.5 kHz (max ~4.4 dB).
    #    Strong harmonics and consonants stay near 1.0 so speech does not sound dull or watery.
    noise_mask = freqs >= 5500.0
    gains = np.broadcast_to(hf_gain, mag.shape).copy()
    if np.any(noise_mask):
        band_mag = mag[:, noise_mask]
        floor = np.percentile(band_mag, 20, axis=0, keepdims=True)
        # Keep a tiny absolute floor so pure silence isn't amplified or distorted.
        floor = np.maximum(floor, 1e-3)
        snr = band_mag / floor
        # Smooth soft mask: 0.60 at floor, approaching 1.0 once > 3.5x above floor.
        wiener = 0.60 + 0.40 * np.clip((snr - 1.0) / 2.5, 0.0, 1.0)
        gains[:, noise_mask] *= wiener

    spec *= gains
    out_frames = np.fft.irfft(spec, n=n_fft, axis=1).astype("float32") * window
    out = np.zeros(len(padded), dtype="float32")
    norm = np.zeros(len(padded), dtype="float32")
    win_sq = window * window
    for i in range(num_frames):
        s = i * hop
        out[s:s + n_fft] += out_frames[i]
        norm[s:s + n_fft] += win_sq
    valid = norm > 1e-6
    out[valid] /= norm[valid]
    return out[pad:pad + len(data)]


def polish_pcm(pcm, rate, *, target_rms=None, fade_ms=8,
               keep_head_ms=35, keep_tail_ms=75, max_edge_ms=260, denoise=True):
    """Trim excessive dead margins, reduce HF fizz, gently match loudness, and soften edges."""
    import numpy as np
    data = np.frombuffer(pcm, dtype="<i2").astype("float32")
    if data.size == 0:
        return pcm
    # Remove any slight DC offset before spectral filtering and fading.
    data = data - float(np.mean(data))
    width = max(1, rate // 200)  # 5 ms frames
    max_frames = max(1, max_edge_ms // 5)
    frames = len(data) // width
    if frames > 4:
        scan = min(frames, max_frames)
        head_peaks = np.abs(data[:scan * width].reshape(scan, width)).max(axis=1)
        tail_peaks = np.abs(data[(frames - scan) * width:frames * width].reshape(scan, width)).max(axis=1)
        head_active = np.flatnonzero(head_peaks > 120)
        tail_active = np.flatnonzero(tail_peaks[::-1] > 120)
        head_sil = int(head_active[0]) if head_active.size else scan
        tail_sil = int(tail_active[0]) if tail_active.size else scan
        keep_head = keep_head_ms // 5
        keep_tail = keep_tail_ms // 5
        start = max(0, head_sil - keep_head) * width if head_sil > keep_head else 0
        end = len(data) - max(0, tail_sil - keep_tail) * width if tail_sil > keep_tail else len(data)
        if end - start >= rate // 10:  # keep at least 100 ms
            data = data[start:end]

    if denoise:
        data = denoise_hf(data, rate)

    if target_rms and target_rms > 0.01:
        current = speech_rms(np.clip(data, -32768, 32767).astype("<i2").tobytes(), rate)
        if current > 0.01:
            gain = min(1.4, max(0.7, target_rms / current))
            data = data * gain
    peak = float(np.max(np.abs(data)))
    if peak > 31000.0:
        data = data * (31000.0 / peak)

    fade = min(len(data) // 4, max(1, rate * fade_ms // 1000))
    if fade > 1:
        ramp = 0.5 - 0.5 * np.cos(np.linspace(0.0, np.pi, fade, dtype="float32"))
        data = data.copy()
        data[:fade] *= ramp
        data[-fade:] *= ramp[::-1]

    return np.clip(np.rint(data), -32768, 32767).astype("<i2").tobytes()


def wrap_wav(header, pcm):
    """Wrap PCM16 mono bytes using a fixed 44-byte WAV header."""
    import struct
    result = bytearray(header[:44]) + pcm
    struct.pack_into("<I", result, 4, len(result) - 8)
    struct.pack_into("<I", result, 40, len(result) - 44)
    return bytes(result)


def edge_silence(pcm, rate, tail=False):
    """Count only fully quiet 5 ms frames, preserving speech and breaths."""
    import numpy as np
    width = rate // 200
    data = np.frombuffer(pcm, dtype="<i2")
    if tail:
        data = data[::-1]
    frames = min(60, len(data)//width)
    if not frames:
        return 0
    peaks = np.abs(data[:frames*width].astype("int32").reshape(frames,width)).max(axis=1)
    active = np.flatnonzero(peaks > 100)
    return int(active[0] if active.size else frames) * width


def join_pause(previous, trailing, wav, rate):
    """Pad only missing pauses. Input is the engine's fixed PCM16 mono WAV."""
    import struct
    end = previous.rstrip(CLOSERS)
    ms = (240 if end.endswith(("…","...")) else 200 if end.endswith(("。",".","！","？","!","?"))
          else 115 if end.endswith(tuple(PAUSE)) else 65)
    count = max(0, rate*ms//1000 - trailing - edge_silence(wav[44:],rate))
    if not count:
        return wav
    result = bytearray(wav[:44]) + bytes(count*2) + wav[44:]
    struct.pack_into("<I",result,4,len(result)-8)
    struct.pack_into("<I",result,40,len(result)-44)
    return bytes(result)


def validate_text(text):
    if any(c in "[]<>" or (ord(c) < 32 and c not in "\n\r\t") for c in text):
        raise ValueError("请输入普通日语文本，通过 emotion 选择语气，无需插入标签。")


@dataclass
class Turn:
    steps: int = DEFAULT_STEPS
    seed: int | None = None
    emotion: str = "neutral"
    id: str = field(default_factory=lambda: secrets.token_hex(12))
    stop: threading.Event = field(default_factory=threading.Event)
    pending: deque = field(default_factory=deque)
    changed: asyncio.Event = field(default_factory=asyncio.Event)
    buffer: str = ""
    length: int = 0
    received: int = 0
    final: bool = False
    attached: bool = False
    base_seed: int | None = None

    started: float = field(default_factory=time.monotonic)
    completed: int = 0
    cached: int = 0
    audio_s: float = 0
    synthesis_ms: float = 0
    stages_ms: dict = field(default_factory=dict)
    last_seed: int | None = None

    def record_clip(self, clip, cached, seconds):
        self.completed += 1
        self.audio_s += seconds
        self.last_seed = clip.seed
        if cached:
            self.cached += 1
        else:
            self.synthesis_ms += clip.ms
            for name, ms in clip.stages_ms.items():
                self.stages_ms[name] = self.stages_ms.get(name, 0) + ms

    def metrics(self):
        # Only numerical metadata and fixed labels, never input or generated audio.
        return dict(chars=self.length, total=self.received, final=self.final, done=self.completed,
                    cached=self.cached, steps=self.steps, emotion=self.emotion, seed=self.last_seed,
                    elapsed_s=round(time.monotonic() - self.started, 3), audio_s=round(self.audio_s, 3),
                    synthesis_ms=round(self.synthesis_ms, 2), stages_ms=dict(self.stages_ms))

    def feed(self, text, final):
        if self.stop.is_set() or self.final:
            raise ValueError("这轮文字输入已结束。")
        validate_text(text)
        if self.length + len(text) > MAX_TURN:
            raise ValueError(f"每轮最多 {MAX_TURN} 个字符。")
        ready, rest = split_text(self.buffer + text, final)
        if len(ready) + self.received > MAX_SEGMENTS:
            raise ValueError(f"每轮最多 {MAX_SEGMENTS} 个分句。")
        if final and self.received == 0 and self.seed is None and len(ready) > 1:
            ready = merge_short_pieces(ready)
        count = len(ready) + self.received
        if not count and final:
            raise ValueError("缺少可朗读的文字。")
        self.buffer = rest
        self.received = count
        self.length += len(text)
        self.pending.extend(ready)
        self.final = final
        self.changed.set()

    def cancel(self):
        self.stop.set()
        self.pending.clear()
        self.buffer = ""
        self.changed.set()

    async def pieces(self, timeout=45):
        while not self.stop.is_set():
            if self.pending:
                yield self.pending.popleft()
            elif self.final:
                return
            else:
                self.changed.clear()
                await asyncio.wait_for(self.changed.wait(), timeout)
        raise Interrupted()


def mouth_track(wav):
    """Generate 50 Hz amplitude controls, relative to each clip's speech level."""
    import io
    import wave

    import numpy as np

    with wave.open(io.BytesIO(wav), "rb") as stream:
        width = stream.getframerate() // 50
        pcm = np.frombuffer(stream.readframes(stream.getnframes()), dtype="<i2")
    samples = np.pad(pcm.astype("float32") / 32768, (0, -len(pcm) % width))
    rms = np.sqrt(np.mean(samples.reshape(-1, width) ** 2, axis=1))
    ceiling = max(0.025, float(np.percentile(rms, 95)))
    raw = np.sqrt(np.clip((rms - 0.006) / ceiling, 0, 1))
    value = 0
    result = []
    for amp in raw:
        value += (float(amp) - value) * (0.75 if amp > value else 0.48)
        result.append(round(value, 3))
    return result

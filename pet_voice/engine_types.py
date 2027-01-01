"""Shared voice types and light helpers; importing this module never loads PyTorch/CUDA."""

import os
import io
import struct
import wave
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GREETING = "あさくらつき、また会えたね！"
RUST_STEPS = (24, 40, 60)
CPU_STEPS = (16, 24, 40)
# The CPU engine needs the Windows PyTorch runtime.
VALID_ENGINES = ("rust", "cpu") if os.name == "nt" else ("rust",)
STEPS = (16, 24, 40, 60)
DEFAULT_STEPS = 24

class Interrupted(Exception):
    """The user stopped this turn before its audio was delivered."""


@dataclass(frozen=True)
class Clip:
    wav: bytes
    seconds: float
    sample_rate: int
    seed: int
    ms: float
    stages_ms: dict[str, float]
    peak: float


def canonical_pcm16_wav(pcm: bytes, rate: int = 48000) -> bytes:
    """Wrap raw mono PCM16 samples in a canonical 44-byte RIFF/WAVE header."""
    data_size = len(pcm)
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + data_size,
        b"WAVE",
        b"fmt ",
        16,
        1,
        1,
        rate,
        rate * 2,
        2,
        16,
        b"data",
        data_size,
    )
    return header + pcm


def encode_wave(data, rate):
    import numpy as np

    if not data.size or not np.isfinite(data).all():
        raise ValueError("Empty or non-finite audio from Irodori")
    peak = float(np.max(np.abs(data)))
    if peak < 1e-5:
        raise ValueError("Silent audio from Irodori")
    pcm = np.rint(data * (32767 / max(1, peak))).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as stream:
        stream.setparams((1, 2, rate, 0, "NONE", ""))
        stream.writeframes(pcm.tobytes())
    return buf.getvalue(), peak

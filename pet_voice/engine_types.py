"""Shared voice types and light helpers; importing this module never loads PyTorch/CUDA."""

import io
import wave
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GREETING = "あさくらつき、また会えたね！"
RUST_STEPS = (24, 40, 60)
CPU_STEPS = (16, 24, 40)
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

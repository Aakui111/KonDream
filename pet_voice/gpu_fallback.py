"""Resolve the optional PyTorch runtime inside the isolated worker."""
import os
from pathlib import Path

from .engine_types import ROOT


def runtime_root() -> Path:
    override = os.environ.get("PET_VOICE_GPU_BACKUP_ROOT")
    candidates = [Path(override)] if override else [ROOT, ROOT.parent / f"{ROOT.name}_GPU备用"]
    for folder in candidates:
        if (folder / "Irodori-TTS/.venv/Lib/site-packages").is_dir():
            return folder.resolve()
    raise FileNotFoundError(f"Missing Irodori-TTS runtime in {candidates}")


def gpu_voice_class():
    from .gpu_backup.engine import Voice
    return Voice


def enable_fast_cpu(voice):
    from .gpu_backup.cpu_fast import enable_fast_cpu as optimize
    return optimize(voice)

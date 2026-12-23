"""Load the isolated Python GPU fallback without pulling it into the Rust app tree."""

import importlib
import os
from pathlib import Path

from .engine_types import ROOT


def _backup_package_path():
    backup_root = Path(os.environ.get(
        "PET_VOICE_GPU_BACKUP_ROOT", ROOT.parent / f"{ROOT.name}_GPU备用"
    )).resolve()
    package_path = backup_root / "pet_voice"
    if not package_path.is_dir():
        raise FileNotFoundError(f"GPU backup is not installed at: {package_path}")
    import pet_voice
    resolved = str(package_path)
    known = {str(Path(value).resolve()) for value in pet_voice.__path__}
    if resolved not in known:
        pet_voice.__path__.insert(0, resolved)
    return backup_root


def gpu_voice_class():
    _backup_package_path()
    return importlib.import_module("pet_voice.gpu_backup.engine").Voice


def cpu_optimizer_module():
    _backup_package_path()
    return importlib.import_module("pet_voice.gpu_backup.cpu_fast")


def enable_fast_cpu(voice):
    return cpu_optimizer_module().enable_fast_cpu(voice)

"""Portable BF16-compact safetensors expansion and cleanup helpers."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path

from .engine_types import ROOT

_CHUNK_BYTES = 8 * 1024 * 1024
_DEFAULT_FUBUKI_MODEL = (
    ROOT / "outputs" / "fubuki_rust_lora_3000_merged" / "Irodori-TTS-v5-Small" / "model.safetensors"
)


def xor_weights(base: Path, other: Path, output: Path) -> str:
    """Stream a reversible difference and return the hash of the output."""
    import numpy as np

    if base.stat().st_size != other.stat().st_size:
        raise ValueError(f"Weight sizes differ: {other}")
    digest = hashlib.sha256()
    with base.open("rb") as a, other.open("rb") as b, output.open("wb") as dst:
        while chunk := a.read(_CHUNK_BYTES):
            diff = np.bitwise_xor(np.frombuffer(chunk, "u1"), np.frombuffer(b.read(len(chunk)), "u1"))
            dst.write(diff)
            digest.update(diff)
    return digest.hexdigest()


def restore_delta(base: Path, target: Path) -> None:
    delta = target.with_suffix(".delta")
    if not delta.is_file():
        return
    expected = target.with_suffix(".sha256").read_text(encoding="ascii").strip()
    temp = target.with_suffix(".restore.partial")
    try:
        if xor_weights(base, delta, temp) != expected:
            raise ValueError(f"语音模型还原校验失败，请检查安装包：{target}")
        temp.replace(target)
        delta.unlink()
    finally:
        temp.unlink(missing_ok=True)


def restore_portable_weights():
    from .characters import CHARACTERS, DEFAULT_CHARACTER

    base = CHARACTERS[DEFAULT_CHARACTER].voice_model.with_name("compact.safetensors")
    for spec in CHARACTERS.values():
        if spec.id != DEFAULT_CHARACTER:
            restore_delta(base, spec.voice_model.with_name("compact.safetensors"))


def expand_compact_safetensors(model_path: Path) -> bool:
    """Expand compact.safetensors + header.bin into model_path if missing.

    Returns True when expansion was performed, False when not needed or unavailable.
    """
    if model_path.is_file():
        return False
    compact_path = model_path.parent / "compact.safetensors"
    header_path = model_path.parent / "header.bin"
    if not compact_path.is_file() or not header_path.is_file():
        return False

    launcher = os.environ.get("KONDREAM_LAUNCHER", "").strip()
    if launcher and Path(launcher).is_file():
        try:
            is_default_fubuki = model_path.resolve() == _DEFAULT_FUBUKI_MODEL.resolve()
        except OSError:
            is_default_fubuki = False
        if is_default_fubuki:
            subprocess.run(
                [launcher, "--expand"],
                check=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if model_path.is_file():
                return True

    import numpy as np

    header_bytes = header_path.read_bytes()
    if len(header_bytes) < 8:
        raise ValueError(f"Invalid header.bin: {header_path}")
    orig_hlen = int.from_bytes(header_bytes[:8], "little")
    if len(header_bytes) != 8 + orig_hlen:
        raise ValueError(f"Corrupted header.bin length: {header_path}")
    orig_header = json.loads(header_bytes[8 : 8 + orig_hlen].decode("utf-8"))

    partial_path = model_path.parent / "KonDream.partial"
    try:
        with compact_path.open("rb") as src:
            comp_hlen = int.from_bytes(src.read(8), "little")
            comp_header = json.loads(src.read(comp_hlen).decode("utf-8"))
            comp_data_start = 8 + comp_hlen

            orig_items = sorted(
                ((k, v) for k, v in orig_header.items() if k != "__metadata__"),
                key=lambda kv: kv[1]["data_offsets"][0],
            )
            expected_end = orig_items[-1][1]["data_offsets"][1] if orig_items else 0

            with partial_path.open("wb") as dst:
                dst.write(header_bytes)
                for key, orig_meta in orig_items:
                    if key not in comp_header:
                        raise ValueError(f"Missing tensor in compact.safetensors: {key}")
                    comp_meta = comp_header[key]
                    c_start, c_end = comp_meta["data_offsets"]
                    o_start, o_end = orig_meta["data_offsets"]
                    comp_size = c_end - c_start
                    orig_size = o_end - o_start
                    expand_bf16 = orig_meta["dtype"] == "F32" and comp_meta["dtype"] == "BF16"
                    if expand_bf16 and comp_size * 2 != orig_size:
                        raise ValueError(f"Tensor size mismatch for BF16->F32 expansion: {key}")
                    if not expand_bf16 and comp_size != orig_size:
                        raise ValueError(f"Tensor size mismatch: {key}")

                    src.seek(comp_data_start + c_start)
                    remaining = comp_size
                    while remaining > 0:
                        chunk = src.read(min(remaining, _CHUNK_BYTES))
                        if not chunk:
                            raise EOFError(f"Unexpected EOF reading tensor {key}")
                        if expand_bf16:
                            if len(chunk) % 2 != 0:
                                raise ValueError(f"Unaligned BF16 chunk for {key}")
                            u16 = np.frombuffer(chunk, dtype="<u2")
                            dst.write((u16.astype("<u4") << 16).tobytes())
                        else:
                            dst.write(chunk)
                        remaining -= len(chunk)

                if dst.tell() != len(header_bytes) + expected_end:
                    raise ValueError(
                        f"Expanded size mismatch: got {dst.tell()}, expected {len(header_bytes) + expected_end}"
                    )

        partial_path.replace(model_path)
    except BaseException:
        partial_path.unlink(missing_ok=True)
        raise
    return True


def cleanup_compact_safetensors(model_path: Path, *, session_exit: bool = True) -> None:
    """Remove temporarily expanded model.safetensors only in compact portable mode.

    Pass session_exit=False during character switches so A<->B<->A does not
    repeatedly expand weights to SSD, and session_exit=True on app exit.
    """
    if not session_exit:
        return
    if not (model_path.parent / "compact.safetensors").is_file():
        return
    for target in (model_path, model_path.parent / "KonDream.partial"):
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass

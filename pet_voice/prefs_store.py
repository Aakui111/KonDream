"""Local runtime preference store (full user settings across restarts).

Persists character, engine, sampling steps, chat model, volumes, Live2D display
settings, outfit/zoom, and BGM state in ~/.kondream_prefs.json. Never stores
API keys or user conversation text.
"""

from __future__ import annotations

import json
import logging
import math
import os
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .characters import CHARACTERS, DEFAULT_CHARACTER
from .engine_types import CPU_STEPS, DEFAULT_STEPS, RUST_STEPS

LOG = logging.getLogger(__name__)
STORE_PATH = Path.home() / ".kondream_prefs.json"
VALID_ENGINES = ("rust", "cpu")
VALID_CHAT_MODELS = ("deepseek-flash", "gemini-3.5-flash-lite")
VALID_FPS = (0, 30, 50, 60, 120)
VALID_BGM_MODES = ("single", "list", "shuffle")
ZOOM_MIN = 0.7
ZOOM_MAX = 1.8
_MAX_OUTFITS = 64


@dataclass(frozen=True)
class RuntimePrefs:
    character: str = DEFAULT_CHARACTER
    engine: str = "rust"
    voice_steps: int = DEFAULT_STEPS
    ui_language: str = "zh-CN"
    chat_model: str = "deepseek-flash"
    voice_volume: int = 100
    ui_volume: int = 55
    live2d_fps: int = 60
    live2d_aa: bool = True
    avatar_zoom: float = 1.0
    outfits: dict[str, str] = field(default_factory=dict)
    bgm_mode: str = "single"
    bgm_volume: int = 35
    bgm_enabled: bool = False
    bgm_track: str = ""
    updated_at: float = 0.0


def _valid_int(value: Any, *, lo: int, hi: int, fallback: int) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return fallback
    if not math.isfinite(value):
        return fallback
    iv = int(round(value))
    if iv < lo or iv > hi:
        return fallback
    return iv


def _valid_steps(value: Any, engine: str, fallback: int = DEFAULT_STEPS) -> int:
    allowed = CPU_STEPS if engine == "cpu" else RUST_STEPS
    if not isinstance(value, bool) and isinstance(value, int) and value in allowed:
        return value
    return fallback if fallback in allowed else DEFAULT_STEPS


def _sanitize_outfits(value: Any, fallback: dict[str, str] | None = None) -> dict[str, str]:
    if not isinstance(value, dict):
        return dict(fallback) if fallback else {}
    cleaned: dict[str, str] = {}
    for k, v in value.items():
        if len(cleaned) >= _MAX_OUTFITS:
            break
        if isinstance(k, str) and isinstance(v, str):
            ks, vs = k.strip(), v.strip()
            if ks and vs and len(ks) <= 64 and len(vs) <= 256:
                cleaned[ks] = vs
    return cleaned


def sanitize_prefs(raw: dict[str, Any], base: RuntimePrefs | None = None) -> RuntimePrefs:
    """Validate and coerce raw preference dict onto safe defaults."""
    fb = base or RuntimePrefs()

    character = raw.get("character")
    if not isinstance(character, str) or character not in CHARACTERS:
        character = fb.character

    engine = raw.get("engine")
    if not isinstance(engine, str) or engine not in VALID_ENGINES:
        engine = fb.engine

    voice_steps = _valid_steps(raw.get("voice_steps"), engine, fb.voice_steps)

    chat_model = raw.get("chat_model")
    if not isinstance(chat_model, str) or chat_model not in VALID_CHAT_MODELS:
        chat_model = fb.chat_model

    voice_volume = _valid_int(raw.get("voice_volume"), lo=0, hi=150, fallback=fb.voice_volume)
    ui_volume = _valid_int(raw.get("ui_volume"), lo=0, hi=100, fallback=fb.ui_volume)

    fps_raw = raw.get("live2d_fps")
    if not isinstance(fps_raw, bool) and isinstance(fps_raw, int) and fps_raw in VALID_FPS:
        live2d_fps = fps_raw
    else:
        live2d_fps = fb.live2d_fps

    aa_raw = raw.get("live2d_aa")
    live2d_aa = aa_raw if isinstance(aa_raw, bool) else fb.live2d_aa

    zoom_raw = raw.get("avatar_zoom")
    if not isinstance(zoom_raw, bool) and isinstance(zoom_raw, (int, float)) and math.isfinite(zoom_raw):
        avatar_zoom = round(float(zoom_raw), 2)
        if avatar_zoom < ZOOM_MIN or avatar_zoom > ZOOM_MAX:
            avatar_zoom = fb.avatar_zoom
    else:
        avatar_zoom = fb.avatar_zoom

    outfits = _sanitize_outfits(raw.get("outfits"), fb.outfits) if "outfits" in raw else dict(fb.outfits)

    bgm_mode = raw.get("bgm_mode")
    if not isinstance(bgm_mode, str) or bgm_mode not in VALID_BGM_MODES:
        bgm_mode = fb.bgm_mode

    bgm_volume = _valid_int(raw.get("bgm_volume"), lo=0, hi=100, fallback=fb.bgm_volume)

    bgm_enabled_raw = raw.get("bgm_enabled")
    bgm_enabled = bgm_enabled_raw if isinstance(bgm_enabled_raw, bool) else fb.bgm_enabled

    bgm_track_raw = raw.get("bgm_track")
    if isinstance(bgm_track_raw, str) and len(bgm_track_raw) <= 256:
        bgm_track = bgm_track_raw.strip()
    else:
        bgm_track = fb.bgm_track

    updated_at_raw = raw.get("updated_at")
    updated_at = (
        float(updated_at_raw)
        if not isinstance(updated_at_raw, bool) and isinstance(updated_at_raw, (int, float)) and math.isfinite(updated_at_raw)
        else fb.updated_at
    )

    return RuntimePrefs(
        character=character,
        engine=engine,
        voice_steps=voice_steps,
        ui_language=raw.get("ui_language") if raw.get("ui_language") in ("zh-CN", "en", "ja") else fb.ui_language,
        chat_model=chat_model,
        voice_volume=voice_volume,
        ui_volume=ui_volume,
        live2d_fps=live2d_fps,
        live2d_aa=live2d_aa,
        avatar_zoom=avatar_zoom,
        outfits=outfits,
        bgm_mode=bgm_mode,
        bgm_volume=bgm_volume,
        bgm_enabled=bgm_enabled,
        bgm_track=bgm_track,
        updated_at=updated_at,
    )


def merge_prefs(current: RuntimePrefs, **updates: Any) -> RuntimePrefs:
    """Merge non-None partial updates onto an existing RuntimePrefs instance."""
    patch = {k: v for k, v in updates.items() if v is not None}
    if "outfits" in patch and isinstance(patch["outfits"], dict):
        merged_outfits = dict(current.outfits)
        merged_outfits.update(_sanitize_outfits(patch["outfits"]))
        patch["outfits"] = merged_outfits
    patch["updated_at"] = time.time()
    return sanitize_prefs(patch, base=current)


def load_prefs() -> RuntimePrefs:
    """Read persisted runtime prefs, falling back safely on missing or corrupt data."""
    try:
        raw = json.loads(STORE_PATH.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return RuntimePrefs()
    except (OSError, ValueError):
        return RuntimePrefs()
    return sanitize_prefs(raw)


def save_prefs(*, strict: bool = False, **updates: Any) -> RuntimePrefs:
    """Persist updated runtime preferences atomically."""
    current = load_prefs()
    prefs = merge_prefs(current, **updates)
    payload = json.dumps(asdict(prefs), ensure_ascii=False, indent=2)
    tmp_path = STORE_PATH.with_name(f"{STORE_PATH.name}.{os.getpid()}.tmp")
    try:
        STORE_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp_path.write_text(payload, encoding="utf-8")
        tmp_path.replace(STORE_PATH)
    except OSError as exc:
        LOG.warning("Could not persist runtime prefs to %s: %s", STORE_PATH, exc)
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        if strict:
            raise
    return prefs

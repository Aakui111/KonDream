"""Persistent disk cache for fixed greeting and studio phrases.

Cache entries are keyed by engine revision, character, adapter, model mtime,
steps, emotion, seed, and text so weight updates invalidate stale audio cleanly.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path

from .engine_types import Clip, ROOT

LOG = logging.getLogger(__name__)
CACHE_DIR = ROOT / "outputs" / ".voice_cache"
CACHE_SCHEMA_VERSION = 1
MAX_CACHE_ENTRIES = 128


@dataclass(frozen=True)
class VoiceCacheKey:
    engine_revision: str
    character: str
    adapter: str
    model_mtime_ns: int
    steps: int
    emotion: str
    seed: int | None
    text: str

    def digest(self) -> str:
        payload = {
            "v": CACHE_SCHEMA_VERSION,
            "engine_revision": self.engine_revision,
            "character": self.character,
            "adapter": self.adapter,
            "model_mtime_ns": self.model_mtime_ns,
            "steps": self.steps,
            "emotion": self.emotion,
            "seed": self.seed,
            "text": self.text,
        }
        raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def _has_canonical_wav_header(wav: bytes) -> bool:
    return len(wav) >= 44 and wav[:4] == b"RIFF" and wav[8:12] == b"WAVE"


class DiskVoiceCache:
    """Persistent LRU disk cache for fixed greeting and studio phrases."""

    def __init__(self, cache_dir: Path = CACHE_DIR, max_entries: int = MAX_CACHE_ENTRIES):
        self.cache_dir = Path(cache_dir)
        self.max_entries = max(1, int(max_entries))

    def get(self, key: VoiceCacheKey) -> Clip | None:
        """Return cached Clip if present and valid, touching mtime for LRU."""
        digest = key.digest()
        wav_path = self.cache_dir / f"{digest}.wav"
        meta_path = self.cache_dir / f"{digest}.json"
        if not wav_path.is_file() or not meta_path.is_file():
            return None
        try:
            wav = wav_path.read_bytes()
            if not _has_canonical_wav_header(wav):
                return None
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if not isinstance(meta, dict):
                return None
            seconds = float(meta["seconds"])
            sample_rate = int(meta["sample_rate"])
            seed = int(meta["seed"])
            stages_raw = meta.get("stages_ms") or {}
            stages_ms = dict(stages_raw) if isinstance(stages_raw, dict) else {}
            peak = float(meta.get("peak", 0.0))
        except (OSError, ValueError, KeyError, TypeError):
            return None
        for path in (wav_path, meta_path):
            try:
                os.utime(path, None)
            except OSError:
                pass
        return Clip(wav, seconds, sample_rate, seed, 0.0, stages_ms, peak)

    def put(self, key: VoiceCacheKey, clip: Clip) -> None:
        """Persist Clip atomically under self.cache_dir and enforce LRU limit."""
        if not _has_canonical_wav_header(clip.wav):
            return
        digest = key.digest()
        wav_path = self.cache_dir / f"{digest}.wav"
        meta_path = self.cache_dir / f"{digest}.json"
        pid = os.getpid()
        wav_tmp = self.cache_dir / f"{digest}.{pid}.wav.tmp"
        meta_tmp = self.cache_dir / f"{digest}.{pid}.json.tmp"
        meta_payload = json.dumps(
            {
                "seconds": clip.seconds,
                "sample_rate": clip.sample_rate,
                "seed": clip.seed,
                "stages_ms": clip.stages_ms,
                "peak": clip.peak,
            },
            ensure_ascii=False,
        )
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            wav_tmp.write_bytes(clip.wav)
            meta_tmp.write_text(meta_payload, encoding="utf-8")
            wav_tmp.replace(wav_path)
            meta_tmp.replace(meta_path)
        except OSError as exc:
            LOG.warning("Could not write voice cache entry %s: %s", digest, exc)
            for tmp in (wav_tmp, meta_tmp):
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
            return
        self.prune()

    def prune(self) -> int:
        """Evict least-recently-used entries beyond self.max_entries."""
        if not self.cache_dir.is_dir():
            return 0
        mtimes: dict[str, float] = {}
        try:
            entries = list(self.cache_dir.iterdir())
        except OSError:
            return 0
        for path in entries:
            if not path.is_file() or path.suffix not in (".wav", ".json"):
                continue
            digest = path.stem
            if "." in digest:
                continue
            try:
                mtime = path.stat().st_mtime
            except OSError:
                mtime = 0.0
            prev = mtimes.get(digest)
            if prev is None or mtime > prev:
                mtimes[digest] = mtime
        overflow = len(mtimes) - self.max_entries
        if overflow <= 0:
            return 0
        oldest = sorted(mtimes.items(), key=lambda item: item[1])[:overflow]
        evicted = 0
        for digest, _ in oldest:
            removed_any = False
            for ext in (".wav", ".json"):
                try:
                    (self.cache_dir / f"{digest}{ext}").unlink(missing_ok=True)
                    removed_any = True
                except OSError:
                    pass
            if removed_any:
                evicted += 1
        return evicted

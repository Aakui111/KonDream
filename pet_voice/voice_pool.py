"""Optional LRU pool for warm voice engine instances.

Defaults to max_resident=1 so 8 GB VRAM GPUs never hold two models at once.
Users with 12/16+ GB VRAM can set KONDREAM_MAX_RESIDENT_VOICES=2 for instant
switching between recently used characters.
"""

from __future__ import annotations

import os
from collections import OrderedDict
from typing import Any

MAX_RESIDENT_ENV = "KONDREAM_MAX_RESIDENT_VOICES"
PoolKey = tuple[str, str]


def configured_max_resident(default: int = 1) -> int:
    raw = os.environ.get(MAX_RESIDENT_ENV, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return max(1, min(4, value))


class VoicePool:
    """Scaffold LRU voice pool; callers own closing evicted instances."""

    def __init__(self, max_resident: int | None = None):
        self.max_resident = max(1, int(max_resident)) if max_resident is not None else configured_max_resident()
        self._entries: OrderedDict[PoolKey, Any] = OrderedDict()

    def __len__(self) -> int:
        return len(self._entries)

    def get_warm(self, key: PoolKey) -> Any | None:
        """Return a warm instance and mark it most-recently-used.

        TODO(neon-T3): Wire into Desktop /v1/wake so hitting a warm (engine,
        character) skips release/load when KONDREAM_MAX_RESIDENT_VOICES >= 2.
        """
        voice = self._entries.get(key)
        if voice is not None:
            self._entries.move_to_end(key)
        return voice

    def put_warm(self, key: PoolKey, voice: Any) -> list[Any]:
        """Register an instance and return any evicted instances to close.

        TODO(neon-T3): Ensure callers close evicted instances on the worker
        thread and never leave two CUDA models resident when max_resident == 1.
        """
        self._entries[key] = voice
        self._entries.move_to_end(key)
        evicted: list[Any] = []
        while len(self._entries) > self.max_resident:
            _, old = self._entries.popitem(last=False)
            if old is not None and old is not voice:
                evicted.append(old)
        return evicted

    def pop(self, key: PoolKey) -> Any | None:
        return self._entries.pop(key, None)

    def clear(self) -> list[Any]:
        items = list(self._entries.values())
        self._entries.clear()
        return items

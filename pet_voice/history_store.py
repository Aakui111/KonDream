"""Local persistent chat history storage (never stores API keys)."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

from .characters import CHARACTERS, infer_character_from_id
from .json_store import read_dict

STORE_PATH = Path.home() / ".kondream_history.json"
_LEGACY_PATH = Path.home() / ".yinqi_pet_history.json"
MAX_CONVERSATIONS = 50
MAX_MESSAGES = 200
_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{4,64}$")


def _migrate_legacy() -> None:
    if not STORE_PATH.exists() and _LEGACY_PATH.is_file():
        try:
            _LEGACY_PATH.replace(STORE_PATH)
        except OSError:
            pass


def valid_id(cid: str) -> bool:
    return bool(_ID_RE.match(cid))


def _read_all(*, for_update: bool = False) -> dict[str, dict]:
    _migrate_legacy()
    return read_dict(STORE_PATH, for_update=for_update)


def _write_all(data: dict[str, dict]) -> None:
    if not data:
        try:
            STORE_PATH.unlink(missing_ok=True)
        except OSError:
            pass
        return
    tmp = STORE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(STORE_PATH)


def _make_title(messages: list[dict]) -> str:
    for msg in messages:
        if msg.get("role") == "user" and isinstance(msg.get("text"), str):
            text = " ".join(msg["text"].split())
            if text:
                return text[:20] + ("…" if len(text) > 20 else "")
    return "新对话"


def _infer_character(cid: str, conv: dict | None = None) -> str:
    explicit = conv.get("character") if isinstance(conv, dict) else None
    return infer_character_from_id(cid, explicit if isinstance(explicit, str) else None)


def _start_of(conv: dict) -> int:
    start = conv.get("start")
    return start if isinstance(start, int) and start > 0 else 0


def list_conversations(character: str | None = None) -> list[dict]:
    items = []
    for cid, conv in _read_all().items():
        if not isinstance(conv, dict):
            continue
        msgs = conv.get("messages")
        if not isinstance(msgs, list) or not msgs:
            continue
        conv_char = _infer_character(cid, conv)
        if character and conv_char != character:
            continue
        items.append({
            "id": cid,
            "character": conv_char,
            "title": str(conv.get("title") or _make_title(msgs)),
            "updated_at": float(conv.get("updated_at") or 0),
            "count": len(msgs),
        })
    items.sort(key=lambda x: x["updated_at"], reverse=True)
    return items[:MAX_CONVERSATIONS]


def load_conversation(cid: str) -> dict | None:
    if not valid_id(cid):
        return None
    conv = _read_all().get(cid)
    if not isinstance(conv, dict):
        return None
    msgs = conv.get("messages")
    if not isinstance(msgs, list):
        return None
    return {
        "id": cid,
        "character": _infer_character(cid, conv),
        "title": str(conv.get("title") or _make_title(msgs)),
        "updated_at": float(conv.get("updated_at") or 0),
        "start": _start_of(conv),
        "messages": msgs,
    }


def save_conversation(
    cid: str,
    messages: list[dict],
    title: str | None = None,
    character: str | None = None,
    start: int = 0,
) -> dict:
    """Save the latest messages. start counts the older ones that are no longer kept."""
    if not valid_id(cid):
        raise ValueError("Invalid conversation id")
    start += max(0, len(messages) - MAX_MESSAGES)
    cleaned = []
    for msg in messages[-MAX_MESSAGES:]:
        if not isinstance(msg, dict):
            continue
        role = msg.get("role")
        text = msg.get("text")
        if role not in ("user", "pet") or not isinstance(text, str) or not text.strip():
            continue
        entry = {"role": role, "text": text.strip()}
        speech = msg.get("speech")
        if role == "pet" and isinstance(speech, str) and speech.strip():
            entry["speech"] = speech.strip()
        cleaned.append(entry)
    if not cleaned:
        delete_conversation(cid)
        return {"id": cid, "title": "新对话", "updated_at": time.time(), "count": 0}
    data = _read_all(for_update=True)
    now = time.time()
    old = data.get(cid)
    conv_char = character if character in CHARACTERS else _infer_character(cid, old)
    # Once the first message is dropped, keep the title that was made from it.
    old_title = str(old.get("title") or "") if start and isinstance(old, dict) else ""
    conv_title = (title or "").strip()[:32] or old_title or _make_title(cleaned)
    data[cid] = {
        "character": conv_char,
        "title": conv_title,
        "updated_at": now,
        "start": start,
        "messages": cleaned,
    }
    same_char = [
        (k, v) for k, v in data.items()
        if _infer_character(k, v) == conv_char
    ]
    if len(same_char) > MAX_CONVERSATIONS:
        oldest = sorted(
            same_char,
            key=lambda kv: float(kv[1].get("updated_at") or 0) if isinstance(kv[1], dict) else 0,
        )
        for old_id, _ in oldest[:len(same_char) - MAX_CONVERSATIONS]:
            del data[old_id]
    _write_all(data)
    return {"id": cid, "character": conv_char, "title": conv_title, "updated_at": now, "count": len(cleaned)}


def delete_conversation(cid: str) -> bool:
    if not valid_id(cid):
        return False
    data = _read_all(for_update=True)
    if cid in data:
        del data[cid]
        _write_all(data)
        return True
    return False

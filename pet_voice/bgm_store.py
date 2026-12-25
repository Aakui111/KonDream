"""Local BGM catalog and custom audio store (loopback-only)."""

from __future__ import annotations

import json
import re
import secrets
import time
from pathlib import Path

BUILTIN_DIR = Path(__file__).with_name("web") / "theme" / "bgm"
CUSTOM_DIR = Path.home() / ".kondream_bgm"
MAX_CUSTOM_BGMS = 30
MAX_BGM_BYTES = 25 * 1024 * 1024

BUILTIN_BGMS = (
    ("builtin_fubuki_theme", "白上吹雪专属主题", "fubuki_theme.ogg"),
    ("builtin_house_noon", "吹雪小屋 · 白天", "house_noon.ogg"),
    ("builtin_house_evening", "吹雪小屋 · 傍晚", "house_evening.ogg"),
    ("builtin_house_night", "吹雪小屋 · 夜晚", "house_night.ogg"),
    ("builtin_harmony_garden_noon", "Harmony Garden · 白天", "harmony_garden_noon.ogg"),
    ("builtin_title_default", "标题界面默认（Title）", "title_default.ogg"),
    ("builtin_adv_happy", "轻快日常（ADV Happy）", "adv_happy.ogg"),
    ("builtin_adv_chill", "悠闲放松（ADV Chill）", "adv_chill.ogg"),
)

ALLOWED_MEDIA = {
    ".mp3": "audio/mpeg",
    ".ogg": "audio/ogg",
    ".opus": "audio/ogg",
    ".wav": "audio/wav",
    ".m4a": "audio/mp4",
    ".aac": "audio/aac",
    ".flac": "audio/flac",
    ".webm": "audio/webm",
}

_ID_RE = re.compile(r"^c_[0-9a-f]{8}$")


def _index_path() -> Path:
    return CUSTOM_DIR / "index.json"


def _prefs_path() -> Path:
    return CUSTOM_DIR / "prefs.json"


def _read_prefs() -> dict:
    try:
        data = json.loads(_prefs_path().read_text(encoding="utf-8"))
        if isinstance(data, dict):
            order = [str(x) for x in data.get("order", []) if isinstance(x, str)]
            hidden = [str(x) for x in data.get("hidden", []) if isinstance(x, str)]
            return {"order": order, "hidden": hidden}
    except (OSError, ValueError):
        pass
    return {"order": [], "hidden": []}


def _write_prefs(prefs: dict) -> None:
    CUSTOM_DIR.mkdir(parents=True, exist_ok=True)
    tmp = _prefs_path().with_suffix(".tmp")
    tmp.write_text(json.dumps(prefs, ensure_ascii=False), encoding="utf-8")
    tmp.replace(_prefs_path())


_BUILTIN_IDS = {b[0] for b in BUILTIN_BGMS}


def count_hidden_builtins() -> int:
    hidden = set(_read_prefs()["hidden"])
    return sum(1 for bgm_id in _BUILTIN_IDS if bgm_id in hidden)


def _read_index() -> list[dict]:
    try:
        data = json.loads(_index_path().read_text(encoding="utf-8"))
        if isinstance(data, list):
            return [item for item in data if isinstance(item, dict) and _ID_RE.match(str(item.get("id", "")))]
    except (OSError, ValueError):
        pass
    return []


def _write_index(items: list[dict]) -> None:
    CUSTOM_DIR.mkdir(parents=True, exist_ok=True)
    tmp = _index_path().with_suffix(".tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    tmp.replace(_index_path())


def _looks_like_audio(ext: str, raw: bytes) -> bool:
    if len(raw) < 12:
        return False
    if ext == ".wav":
        return raw[:4] == b"RIFF" and raw[8:12] == b"WAVE"
    if ext in (".ogg", ".opus"):
        return raw[:4] == b"OggS"
    if ext == ".flac":
        return raw[:4] == b"fLaC"
    if ext == ".mp3":
        return raw[:3] == b"ID3" or (raw[0] == 0xFF and (raw[1] & 0xE0) == 0xE0)
    if ext == ".m4a":
        return raw[4:8] == b"ftyp"
    if ext == ".aac":
        return raw[:4] == b"ADIF" or (raw[0] == 0xFF and (raw[1] & 0xF0) == 0xF0)
    if ext == ".webm":
        return raw[:4] == b"\x1a\x45\xdf\xa3"
    return False


def _clean_display_name(filename: str) -> str:
    stem = Path(filename or "").stem
    clean = " ".join(stem.split()).strip(" ._")
    return (clean or "自定义 BGM")[:80]


def list_bgms() -> list[dict]:
    prefs = _read_prefs()
    hidden = set(prefs["hidden"])
    order = prefs["order"]
    items = [
        {
            "id": bgm_id,
            "name": name,
            "source": "builtin",
            "url": f"/theme/bgm/{filename}",
        }
        for bgm_id, name, filename in BUILTIN_BGMS
        if bgm_id not in hidden and (BUILTIN_DIR / filename).is_file()
    ]
    base = CUSTOM_DIR.resolve()
    for entry in _read_index():
        bgm_id = entry["id"]
        ext = str(entry.get("ext", "")).lower()
        if ext not in ALLOWED_MEDIA:
            continue
        file_path = (CUSTOM_DIR / f"{bgm_id}{ext}").resolve()
        if file_path.is_relative_to(base) and file_path.is_file():
            items.append({
                "id": bgm_id,
                "name": str(entry.get("name") or bgm_id),
                "source": "custom",
                "url": f"/bgm/file/{bgm_id}",
                "size": int(entry.get("size") or file_path.stat().st_size),
            })
    if order:
        rank = {bgm_id: idx for idx, bgm_id in enumerate(order)}
        fallback = len(order)
        items.sort(key=lambda item: (rank.get(item["id"], fallback), 0))
    return items


def save_bgm_order(ids: list[str]) -> list[dict]:
    if not isinstance(ids, list) or len(ids) > 100 or not all(isinstance(x, str) for x in ids):
        raise ValueError("排序参数格式不正确。")
    current_items = list_bgms()
    valid_ids = {item["id"] for item in current_items}
    seen: set[str] = set()
    cleaned: list[str] = []
    for bgm_id in ids:
        if bgm_id in valid_ids and bgm_id not in seen:
            cleaned.append(bgm_id)
            seen.add(bgm_id)
    for item in current_items:
        if item["id"] not in seen:
            cleaned.append(item["id"])
            seen.add(item["id"])
    prefs = _read_prefs()
    prefs["order"] = cleaned
    _write_prefs(prefs)
    return list_bgms()


def save_custom_bgm(filename: str, raw: bytes) -> dict:
    if not raw or len(raw) > MAX_BGM_BYTES:
        raise ValueError("音频文件大小需在 1 字节至 25 MB 之间。")
    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_MEDIA:
        raise ValueError("仅支持 MP3、OGG、OPUS、WAV、M4A、AAC、FLAC、WEBM 音频文件。")
    if not _looks_like_audio(ext, raw):
        raise ValueError("文件内容不是有效的音频格式，请检查后重试。")
    items = _read_index()
    if len(items) >= MAX_CUSTOM_BGMS:
        raise OverflowError("自定义 BGM 已达上限（30 首），请先删除不需要的曲目。")
    bgm_id = "c_" + secrets.token_hex(4)
    CUSTOM_DIR.mkdir(parents=True, exist_ok=True)
    target = (CUSTOM_DIR / f"{bgm_id}{ext}").resolve()
    if not target.is_relative_to(CUSTOM_DIR.resolve()):
        raise ValueError("无效的文件路径。")
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_bytes(raw)
    tmp.replace(target)
    name = _clean_display_name(filename)
    entry = {
        "id": bgm_id,
        "name": name,
        "ext": ext,
        "size": len(raw),
        "created_at": time.time(),
    }
    items.append(entry)
    _write_index(items)
    return {
        "id": bgm_id,
        "name": name,
        "source": "custom",
        "url": f"/bgm/file/{bgm_id}",
        "size": len(raw),
    }


def get_custom_bgm(bgm_id: str) -> tuple[Path, str] | None:
    if not _ID_RE.match(bgm_id or ""):
        return None
    entry = next((item for item in _read_index() if item.get("id") == bgm_id), None)
    if not entry:
        return None
    ext = str(entry.get("ext", "")).lower()
    media_type = ALLOWED_MEDIA.get(ext)
    if not media_type:
        return None
    target = (CUSTOM_DIR / f"{bgm_id}{ext}").resolve()
    if not target.is_relative_to(CUSTOM_DIR.resolve()) or not target.is_file():
        return None
    return target, media_type


def delete_custom_bgm(bgm_id: str) -> bool:
    if not _ID_RE.match(bgm_id or ""):
        return False
    items = _read_index()
    target_entry = next((item for item in items if item.get("id") == bgm_id), None)
    if not target_entry:
        return False
    ext = str(target_entry.get("ext", "")).lower()
    if ext in ALLOWED_MEDIA:
        file_path = (CUSTOM_DIR / f"{bgm_id}{ext}").resolve()
        if file_path.is_relative_to(CUSTOM_DIR.resolve()):
            try:
                file_path.unlink(missing_ok=True)
            except OSError:
                pass
    remaining = [item for item in items if item.get("id") != bgm_id]
    _write_index(remaining)
    prefs = _read_prefs()
    if bgm_id in prefs["order"]:
        prefs["order"] = [x for x in prefs["order"] if x != bgm_id]
        _write_prefs(prefs)
    return True


def delete_bgm(bgm_id: str) -> bool:
    if bgm_id in _BUILTIN_IDS:
        prefs = _read_prefs()
        changed = False
        if bgm_id not in prefs["hidden"]:
            prefs["hidden"].append(bgm_id)
            changed = True
        if bgm_id in prefs["order"]:
            prefs["order"] = [x for x in prefs["order"] if x != bgm_id]
            changed = True
        if changed:
            _write_prefs(prefs)
        return changed
    return delete_custom_bgm(bgm_id)


def list_hidden_builtins() -> list[dict]:
    hidden = set(_read_prefs()["hidden"])
    return [
        {
            "id": bgm_id,
            "name": name,
            "source": "builtin",
            "url": f"/theme/bgm/{filename}",
        }
        for bgm_id, name, filename in BUILTIN_BGMS
        if bgm_id in hidden and (BUILTIN_DIR / filename).is_file()
    ]


def add_builtin_bgm(bgm_id: str) -> list[dict]:
    if bgm_id not in _BUILTIN_IDS:
        raise KeyError("未找到该内置曲目。")
    prefs = _read_prefs()
    changed = False
    if bgm_id in prefs["hidden"]:
        prefs["hidden"] = [x for x in prefs["hidden"] if x != bgm_id]
        changed = True
    if prefs["order"] and bgm_id not in prefs["order"]:
        prefs["order"].append(bgm_id)
        changed = True
    if changed:
        _write_prefs(prefs)
    return list_bgms()


def restore_builtin_bgms() -> list[dict]:
    prefs = _read_prefs()
    if prefs["hidden"]:
        prefs["hidden"] = []
        _write_prefs(prefs)
    return list_bgms()

"""Shared version parsing for the desktop build and the updater."""
import re


def version(tag):
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", tag)
    if not match:
        raise ValueError("无法识别版本号")
    return tuple(map(int, match.groups()))


def installed(root):
    html = (root / "pet_voice/web/chat.html").read_text(encoding="utf8")
    tags = re.findall(r'id="appVersion"[^>]*>(v[0-9.]+)<', html)
    if len(tags) != 1:
        raise ValueError("缺少唯一的界面版本号")
    version(tags[0])
    return tags[0]

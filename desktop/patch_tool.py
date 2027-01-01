"""Incremental patch and snapshot manager for KonDream-Lite.

Commands:
  python desktop/patch_tool.py snapshot --version v0.0.1 [--note "..."]
  python desktop/patch_tool.py status [--base v0.0.1]
  python desktop/patch_tool.py build --to v0.0.2 [--from v0.0.1] [--note "..."]
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))

from pet_voice.versioning import installed

DEFAULT_TARGET = ROOT / "KonDream-Lite"
PATCH_DIR = ROOT / "patches"
MANIFEST_DIR = PATCH_DIR / "manifests"
ARCHIVE_DIR = PATCH_DIR / "archives"
LATEST_FILE = PATCH_DIR / "latest.json"

EXCLUDE_DIRS = {"__pycache__", ".voice_cache", ".cache", ".git"}
EXCLUDE_SUFFIXES = {".pyc", ".pyo", ".log", ".partial", ".part"}
EXCLUDE_REL_PATHS = {
    "check.txt",
    "KonDream.error.txt",
    ".patch_version",
    "清理残余补丁.cmd",
}

APPLY_PATCH_PY = r'''"""Apply a KonDream-Lite incremental patch zip safely with SHA-256 verification."""

from __future__ import annotations

import ctypes
import re
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

PATCH_ROOT = Path(__file__).resolve().parent


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def is_kondream_running() -> bool:
    try:
        out = subprocess.check_output(
            ["tasklist", "/FI", "IMAGENAME eq KonDream.exe", "/NH"],
            text=True,
            errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return "kondream.exe" in out.lower()
    except Exception:
        return False


def find_target_dir(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit).resolve()
    candidates = [
        PATCH_ROOT,
        PATCH_ROOT.parent,
        PATCH_ROOT.parent / "KonDream-Lite",
    ]
    for cand in candidates:
        if (cand / "KonDream.exe").is_file() and (cand / "app").is_dir():
            return cand.resolve()
    raise FileNotFoundError("未找到 KonDream-Lite 目录。请将本补丁解压到 KonDream-Lite 文件夹内再运行，或手动传入目录路径。")


def cleanup_self() -> None:
    payload_dir = PATCH_ROOT / "payload"
    if payload_dir.is_dir():
        shutil.rmtree(payload_dir, ignore_errors=True)
    for name in ("patch.json", "README.txt", "清理残余补丁.cmd", "apply_patch.py"):
        fp = PATCH_ROOT / name
        if fp.is_file():
            try:
                fp.unlink()
            except OSError:
                pass
    print("已自动清理补丁临时文件。")


def main() -> int:
    target = find_target_dir(sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else None)
    manifest_path = PATCH_ROOT / "patch.json"
    if not manifest_path.is_file():
        print("ERROR: 缺少 patch.json")
        return 1

    if is_kondream_running():
        print("ERROR: 检测到 KonDream.exe 正在运行，请先关闭软件再应用补丁。")
        return 1

    meta = json.loads(manifest_path.read_text(encoding="utf-8"))
    page = (target / "app/pet_voice/web/chat.html").read_text(encoding="utf8")
    tags = re.findall(r'id="appVersion"[^>]*>(v[0-9.]+)<', page)
    if len(tags) != 1 or tags[0] not in meta["supported_from_versions"]:
        raise ValueError("当前安装版本不适用此补丁，未改动任何文件。")
    print(f"目标目录: {target}")
    print(f"应用补丁: {meta['from_version']} -> {meta['to_version']}")
    if meta.get("note"):
        print(f"更新说明: {meta['note']}")

    payload_dir = PATCH_ROOT / "payload"

    for rel, info in meta.get("added", {}).items():
        src = payload_dir / rel
        if not src.is_file():
            raise FileNotFoundError(f"补丁缺少文件: {rel}")
        if sha256_file(src) != info["sha256"]:
            raise ValueError(f"补丁文件校验失败: {rel}")

    for rel, info in meta.get("modified", {}).items():
        src = payload_dir / rel
        if not src.is_file():
            raise FileNotFoundError(f"补丁缺少文件: {rel}")
        if sha256_file(src) != info["sha256"]:
            raise ValueError(f"补丁文件校验失败: {rel}")

    # Copy added and modified files
    count = 0
    for section in ("added", "modified"):
        for rel, info in meta.get(section, {}).items():
            src = payload_dir / rel
            dst = target / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            if sha256_file(dst) != info["sha256"]:
                raise ValueError(f"写入后校验失败: {rel}")
            count += 1
            print(f"  [{'ADD' if section == 'added' else 'UPD'}] {rel}")

    # Delete removed files
    deleted = 0
    for rel in meta.get("deleted", []):
        dst = target / rel
        if dst.is_file():
            dst.unlink()
            deleted += 1
            print(f"  [DEL] {rel}")

    print(f"完成！已更新 {count} 个文件，删除 {deleted} 个文件。当前版本：{meta['to_version']}")
    if "--no-self-delete" not in sys.argv:
        cleanup_self()
    return 0


if __name__ == "__main__":
    try:
        code = main()
    except Exception as exc:
        print(f"ERROR: {exc}")
        code = 1
    if "--no-pause" not in sys.argv:
        try:
            input("按回车键退出...")
        except EOFError:
            pass
    raise SystemExit(code)
'''

APPLY_PATCH_CMD = """@echo off
chcp 65001 >nul
setlocal
set "PATCH_DIR=%~dp0"
set "PATCH_DIR_TRIM=%PATCH_DIR:~0,-1%"
if exist "%PATCH_DIR%runtime\\python.exe" (
    "%PATCH_DIR%runtime\\python.exe" -E -s -B -X utf8 "%PATCH_DIR%apply_patch.py" "%PATCH_DIR%." %*
) else if exist "%PATCH_DIR%..\\runtime\\python.exe" (
    "%PATCH_DIR%..\\runtime\\python.exe" -E -s -B -X utf8 "%PATCH_DIR%apply_patch.py" "%PATCH_DIR%.." %*
) else if exist "%PATCH_DIR%..\\KonDream-Lite\\runtime\\python.exe" (
    "%PATCH_DIR%..\\KonDream-Lite\\runtime\\python.exe" -E -s -B -X utf8 "%PATCH_DIR%apply_patch.py" "%PATCH_DIR%..\\KonDream-Lite" %*
) else (
    python "%PATCH_DIR%apply_patch.py" %*
)
set "RC=%ERRORLEVEL%"
if "%RC%"=="0" (
    start "" /b cmd /c "ping -n 2 127.0.0.1 >nul & del /f /q "%~f0" >nul 2>nul & rd /q "%PATCH_DIR_TRIM%" >nul 2>nul"
)
exit /b %RC%
"""


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def should_exclude(rel_posix: str, path: Path) -> bool:
    if path.name == "model.safetensors" and path.parts[:2] == ("app", "outputs"):
        return True
    if rel_posix in EXCLUDE_REL_PATHS:
        return True
    if any(part in EXCLUDE_DIRS for part in path.parts):
        return True
    if path.suffix.lower() in EXCLUDE_SUFFIXES:
        return True
    top = path.parts[0] if path.parts else ""
    if top in {"更新补丁", "payload"} or top.startswith("KonDream-Lite-patch-"):
        return True
    if len(path.parts) == 1 and top in {"apply_patch.py", "应用补丁.cmd", "patch.json", "README.txt"}:
        return True
    return False


def scan_dir(base: Path) -> dict[str, dict[str, object]]:
    files: dict[str, dict[str, object]] = {}
    for item in sorted(base.rglob("*")):
        if not item.is_file():
            continue
        rel_posix = item.relative_to(base).as_posix()
        if should_exclude(rel_posix, item.relative_to(base)):
            continue
        st = item.stat()
        files[rel_posix] = {
            "size": st.st_size,
            "sha256": sha256_file(item),
        }
    return files


def archive_source(version: str) -> Path:
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    out = ARCHIVE_DIR / f"{version}-source.zip"
    include_roots = [
        ROOT / "desktop",
        ROOT / "pet_voice",
        ROOT / "tools",
    ]
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for root_dir in include_roots:
            if not root_dir.is_dir():
                continue
            for item in sorted(root_dir.rglob("*")):
                if not item.is_file():
                    continue
                rel = item.relative_to(ROOT)
                if any(part in EXCLUDE_DIRS for part in rel.parts):
                    continue
                if "rust_runtime" in rel.parts:
                    continue
                if item.suffix.lower() in EXCLUDE_SUFFIXES or item.suffix.lower() == ".o":
                    continue
                zf.write(item, rel.as_posix())
        # Also include top-level markdown/cmd docs
        for top in sorted(ROOT.glob("*")):
            if top.is_file() and top.suffix.lower() in {".md", ".cmd"}:
                zf.write(top, top.name)
    return out


def validate_build(target: Path, version: str):
    page = installed(target / "app")
    marker = target / ".patch_version"
    if not marker.is_file() or json.loads(marker.read_text(encoding="utf-8")).get("version") != version or page != version:
        raise ValueError(f"界面、.patch_version 和目标版本必须一致：{version}")


def save_snapshot(version: str, target: Path, note: str) -> Path:
    validate_build(target, version)
    MANIFEST_DIR.mkdir(parents=True, exist_ok=True)
    files = scan_dir(target)
    total_bytes = sum(int(v["size"]) for v in files.values())
    now = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    src_zip = archive_source(version)
    manifest = {
        "version": version,
        "created_at": now,
        "note": note,
        "target_dir": str(target),
        "total_files": len(files),
        "total_bytes": total_bytes,
        "source_archive": str(src_zip.relative_to(ROOT).as_posix()),
        "files": files,
    }
    manifest_path = MANIFEST_DIR / f"{version}.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    LATEST_FILE.write_text(
        json.dumps(
            {
                "version": version,
                "created_at": now,
                "note": note,
                "manifest": str(manifest_path.relative_to(ROOT).as_posix()),
                "source_archive": str(src_zip.relative_to(ROOT).as_posix()),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return manifest_path


def load_manifest(version: str | None) -> dict:
    if version is None:
        if not LATEST_FILE.is_file():
            raise FileNotFoundError("尚未建立基准存档，请先运行 snapshot。")
        version = json.loads(LATEST_FILE.read_text(encoding="utf-8"))["version"]
    path = MANIFEST_DIR / f"{version}.json"
    if not path.is_file():
        raise FileNotFoundError(f"找不到存档清单: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def compute_diff(base_files: dict, cur_files: dict):
    added = {k: cur_files[k] for k in sorted(cur_files) if k not in base_files}
    modified = {
        k: cur_files[k]
        for k in sorted(cur_files)
        if k in base_files and cur_files[k]["sha256"] != base_files[k]["sha256"]
    }
    deleted = sorted(k for k in base_files if k not in cur_files)
    return added, modified, deleted


def cmd_snapshot(args) -> int:
    target = Path(args.target).resolve()
    if not target.is_dir():
        raise FileNotFoundError(f"目标目录不存在: {target}")
    path = save_snapshot(args.version, target, args.note)
    meta = json.loads(path.read_text(encoding="utf-8"))
    print(f"SNAPSHOT OK: {args.version}")
    print(f"  manifest: {path}")
    print(f"  source:   {ROOT / meta['source_archive']}")
    print(f"  files:    {meta['total_files']} ({meta['total_bytes'] / (1024**3):.2f} GiB)")
    return 0


def cmd_status(args) -> int:
    target = Path(args.target).resolve()
    base = load_manifest(args.base)
    cur_files = scan_dir(target)
    added, modified, deleted = compute_diff(base["files"], cur_files)
    print(f"Base: {base['version']} ({base['created_at']})")
    print(f"Added: {len(added)}, Modified: {len(modified)}, Deleted: {len(deleted)}")
    for k in added:
        print(f"  [ADD] {k}")
    for k in modified:
        print(f"  [UPD] {k}")
    for k in deleted:
        print(f"  [DEL] {k}")
    return 0


def cmd_build(args) -> int:
    target = Path(args.target).resolve()
    raw_from = args.from_version
    if raw_from and "," in raw_from:
        from_versions = [v.strip() for v in raw_from.split(",") if v.strip()]
    else:
        from_versions = [raw_from] if raw_from else [None]

    bases = [load_manifest(v) for v in from_versions]
    base_names = [b["version"] for b in bases]
    to_ver = args.to_version
    marker = target / ".patch_version"
    validate_build(target, to_ver)
    cur_files = scan_dir(target)

    if len(bases) == 1:
        from_ver = base_names[0]
        added, modified, deleted = compute_diff(bases[0]["files"], cur_files)
    else:
        from_ver = args.from_label or (base_names[0] + "+")
        all_base_keys: set[str] = set()
        for b in bases:
            all_base_keys.update(b["files"].keys())
        added = {k: cur_files[k] for k in sorted(cur_files) if k not in all_base_keys}
        modified = {}
        for k in sorted(cur_files):
            if k in added:
                continue
            cur_sha = cur_files[k]["sha256"]
            if any((k not in b["files"]) or (b["files"][k]["sha256"] != cur_sha) for b in bases):
                modified[k] = cur_files[k]
        deleted = sorted(k for k in all_base_keys if k not in cur_files)

    if not added and not modified and not deleted:
        print(f"无改动（与 {from_ver} 完全一致），未生成补丁。")
        return 0

    # Snapshots exclude installation metadata. Older online updaters only
    # copy the payload, so explicitly include the new build's version marker.
    modified[".patch_version"] = {"size": marker.stat().st_size, "sha256": sha256_file(marker)}

    now = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    patch_name = f"KonDream-Lite-patch-{from_ver}-to-{to_ver}.zip"
    patch_path = PATCH_DIR / patch_name
    patch_meta = {
        "from_version": from_ver,
        "supported_from_versions": base_names,
        "to_version": to_ver,
        "created_at": now,
        "note": args.note,
        "added": added,
        "modified": modified,
        "deleted": deleted,
    }

    readme_lines = [
        f"KonDream-Lite 更新补丁 ({from_ver} -> {to_ver})",
        "=" * 48,
        f"生成时间：{now}",
        f"支持源版本：{', '.join(base_names)}",
        "",
        "【更新内容】",
        args.note.strip() if args.note and args.note.strip() else "（未填写更新说明）",
        "",
        "【安装方法】",
        "1. 先完全关闭正在运行的 KonDream.exe。",
        "2. 将本补丁压缩包解压到 KonDream-Lite 文件夹内（或 KonDream-Lite 下的子文件夹）。",
        "3. 双击运行「应用补丁.cmd」，等待自动完成 SHA-256 校验、文件更新与补丁自清理。",
        "4. 重新双击 KonDream.exe 即可使用新版本。",
        "（说明：安装成功后补丁文件会自动删除；若解压在独立子文件夹内且目录为空，该子文件夹也会一并删除。）",
        "",
        f"【文件变更明细】新增 {len(added)} / 修改 {len(modified)} / 删除 {len(deleted)}",
    ]
    for k in added:
        readme_lines.append(f"  [新增] {k}")
    for k in modified:
        readme_lines.append(f"  [修改] {k}")
    for k in deleted:
        readme_lines.append(f"  [删除] {k}")
    readme_text = "\r\n".join(readme_lines) + "\r\n"

    with zipfile.ZipFile(patch_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        zf.writestr("README.txt", readme_text)
        zf.writestr("patch.json", json.dumps(patch_meta, ensure_ascii=False, indent=2))
        zf.writestr("apply_patch.py", APPLY_PATCH_PY)
        zf.writestr("应用补丁.cmd", APPLY_PATCH_CMD.replace("\n", "\r\n"))
        cleanup_cmd = ROOT / "desktop" / "清理残余补丁.cmd"
        if cleanup_cmd.is_file():
            zf.write(cleanup_cmd, "清理残余补丁.cmd")
        for section in (added, modified):
            for rel in section:
                zf.write(target / rel, f"payload/{rel}")

    patch_sha = sha256_file(patch_path)
    sha_path = PATCH_DIR / f"KonDream-Lite-patch-{from_ver}-to-{to_ver}.sha256.txt"
    sha_path.write_text(f"{patch_sha}  {patch_name}\n", encoding="utf-8")

    # Auto-archive the new version on patch generation
    manifest_path = save_snapshot(to_ver, target, args.note or f"Patch from {from_ver} to {to_ver}")
    size_mb = patch_path.stat().st_size / (1024 * 1024)
    print(f"PATCH OK: {patch_path} ({size_mb:.2f} MB)")
    print(f"  Added: {len(added)}, Modified: {len(modified)}, Deleted: {len(deleted)}")
    print(f"  SHA256: {patch_sha}")
    print(f"  Archived: {manifest_path}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_snap = sub.add_parser("snapshot", help="Archive current KonDream-Lite and source code")
    p_snap.add_argument("--version", required=True)
    p_snap.add_argument("--target", default=str(DEFAULT_TARGET))
    p_snap.add_argument("--note", default="")
    p_snap.set_defaults(func=cmd_snapshot)

    p_stat = sub.add_parser("status", help="Show changes since a saved snapshot")
    p_stat.add_argument("--base", default=None)
    p_stat.add_argument("--target", default=str(DEFAULT_TARGET))
    p_stat.set_defaults(func=cmd_status)

    p_build = sub.add_parser("build", help="Generate incremental patch zip and archive new version")
    p_build.add_argument("--from", dest="from_version", default=None)
    p_build.add_argument("--from-label", dest="from_label", default=None)
    p_build.add_argument("--to", dest="to_version", required=True)
    p_build.add_argument("--target", default=str(DEFAULT_TARGET))
    p_build.add_argument("--note", default="")
    p_build.set_defaults(func=cmd_build)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())

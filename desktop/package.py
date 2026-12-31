"""Stage a local Windows portable build from registered characters and merged models."""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))

from desktop.compact_weights import export_compact
from pet_voice.characters import CHARACTERS, DEFAULT_CHARACTER
from pet_voice.compact_model import xor_weights
from pet_voice.gpu_fallback import runtime_root
from pet_voice.versioning import installed, version


def copy(src, dst):
    dst.parent.mkdir(exist_ok=True, parents=True)
    shutil.copy2(src, dst)


def tree(src, dst, skip=()):
    if not src.is_dir():
        raise FileNotFoundError(src)
    excluded = set(skip) | {"__pycache__", ".git", ".cache", ".voice_cache", ".env", "direct_url.json"}
    for folder, dirs, files in os.walk(src):
        dirs[:] = [name for name in dirs if name not in excluded]
        for name in files:
            if name in excluded or name.endswith((".pyc", ".log", ".part", ".partial", ".whl")):
                continue
            path = Path(folder) / name
            copy(path, dst / path.relative_to(src))


def character_files(spec, root=ROOT):
    """Return only the selected speaker's runtime inputs, never its training set."""
    files = (spec.voice_config, spec.voice_reference, spec.voice_latent)
    for path in (*files, spec.voice_model):
        path.resolve().relative_to(root.resolve())
        if not path.is_file():
            raise FileNotFoundError(f"{spec.id}: {path}")
    tokenizer = spec.voice_model.parent / "tokenizer"
    if not tokenizer.is_dir():
        raise FileNotFoundError(tokenizer)
    return files


def stage_character(spec, out, root=ROOT):
    for path in character_files(spec, root):
        copy(path, out / path.relative_to(root))
    model_dir = spec.voice_model.parent
    dest = out / model_dir.relative_to(root)
    tree(model_dir / "tokenizer", dest / "tokenizer")
    export_compact(spec.voice_model, dest)
    print(f"{spec.id}: {dest.name}, {spec.voice_reference.name}, {spec.voice_latent.name}", flush=True)


def build_launcher(app):
    # The updater reads the same staged HTML, including when applying old patches.
    tag = installed(app / "app")
    numbers = (*version(tag), 0)
    if any(n > 65535 for n in numbers):
        raise ValueError(f"Invalid Windows version: {tag}")
    desktop = ROOT / "desktop"
    with tempfile.TemporaryDirectory() as temp:
        header = Path(temp) / "kondream_version.h"
        header.write_text(
            "#define KONDREAM_VERSION " + ",".join(map(str, numbers)) + "\n"
            '#define KONDREAM_VERSION_TEXT "' + ".".join(map(str, numbers)) + '"\n',
            encoding="ascii",
        )
        obj = Path(temp) / "launcher.o"
        subprocess.run(["windres", "-I", temp, "launcher.rc", "-o", obj], cwd=desktop, check=True)
        # MinGW's linker cannot reliably write directly to a Unicode project path.
        launcher = Path(temp) / "KonDream.exe"
        subprocess.run(["gcc", "-O2", "-municode", "-mwindows", "launcher.c", obj,
                        "-lshell32", "-o", launcher], cwd=desktop, check=True)
        copy(launcher, app / launcher.name)
    (app / ".patch_version").write_text(json.dumps({"version": tag}, indent=2), encoding="utf8")


def pack_weight_deltas(out):
    base = out / CHARACTERS[DEFAULT_CHARACTER].voice_model.relative_to(ROOT).with_name("compact.safetensors")
    for spec in CHARACTERS.values():
        if spec.id == DEFAULT_CHARACTER:
            continue
        target = out / spec.voice_model.relative_to(ROOT).with_name("compact.safetensors")
        if base.stat().st_size != target.stat().st_size:
            continue
        with target.open("rb") as source:
            digest = hashlib.file_digest(source, "sha256").hexdigest()
        xor_weights(base, target, target.with_suffix(".delta"))
        target.with_suffix(".sha256").write_text(digest, encoding="ascii")
        target.unlink()


def build(app, *, deltas=False):
    backup = runtime_root()
    py = Path(sys.base_prefix)
    out, rt = app / "app", app / "runtime"
    desktop = ROOT / "desktop"
    deps = ROOT / ".petdev/desktop-deps"
    service = ROOT / ".petservice/Lib/site-packages"
    if not any((folder / "webview").is_dir() for folder in (service, deps)):
        raise RuntimeError("Install pywebview into .petdev/desktop-deps or .petservice before building")
    if app.exists() and any(app.iterdir()):
        raise FileExistsError(f"Choose an empty staging directory with --target: {app}")
    for spec in CHARACTERS.values():
        character_files(spec)
        music = spec.theme_music(ROOT / "pet_voice/web/theme/bgm")
        print(f"{spec.id} BGM: {music.name if music else 'fallback'}", flush=True)
    app.mkdir(parents=True, exist_ok=True)
    for name in ("python.exe", "python312.dll", "python3.dll", "vcruntime140.dll",
                 "vcruntime140_1.dll", "LICENSE.txt"):
        copy(py / name, rt / name)
    tree(py / "DLLs", rt / "DLLs")
    tree(py / "Lib", rt / "Lib", ("site-packages", "test", "tests", "idlelib", "ensurepip", "turtledemo"))
    site = Path("Lib/site-packages")
    if not (service / "webview").is_dir():
        tree(deps, rt / site, ("bin", "tests"))
    tree(service, rt / site, ("pip", "tests"))
    for path in (ROOT / "pet_voice").glob("*.py"):
        if not path.name.startswith("test_"):
            copy(path, out / "pet_voice" / path.name)
    for name in ("web", "rust_runtime", "gpu_backup"):
        tree(ROOT / "pet_voice" / name, out / "pet_voice" / name)
    build_launcher(app)
    tree(ROOT / "live2d", out / "live2d", ("sound",))
    tree(ROOT / "models/DACVAE", out / "models/DACVAE")
    tree(ROOT / "models/Irodori-TTS-v5-Small", out / "models/Irodori-TTS-v5-Small", ("model.safetensors",))
    for spec in CHARACTERS.values():
        stage_character(spec, out)
    if deltas:
        pack_weight_deltas(out)
    tree(backup / "Irodori-TTS/irodori_tts", out / "Irodori-TTS/irodori_tts")
    copy(backup / "Irodori-TTS/LICENSE", out / "Irodori-TTS/LICENSE")
    tree(backup / ".petcpu", out / ".petcpu", ("include", "test", "tests", "bin"))
    packages = Path("Irodori-TTS/.venv") / site
    skip = ("torch", "torchgen", "torchaudio", "functorch", "torchcodec", "torchao", "wandb", "gradio",
            "gradio_client", "tests", "test", "pyarrow", "pyarrow.libs", "datasets", "pip", "pandas", "pandas.libs")
    tree(backup / packages, out / packages, skip + tuple(p.name for p in (backup / packages).glob("*+cu128.dist-info")))
    copy(ROOT / "tools/start_voice_tui.py", out / "tools/start_voice_tui.py")
    for name in ("desktop_window.py", "portable_monitor.py", "KonDream.ico"):
        copy(desktop / name, out / name)
    for name in ("LICENSE", "README.md", "README.en.md", "README.ja.md"):
        copy(ROOT / name, app / name)
    print(app)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", type=Path, default=ROOT / "dist/KonDream-Lite")
    parser.add_argument("--deltas", action="store_true", help="Store secondary voices as first-launch deltas")
    args = parser.parse_args()
    build(args.target.resolve(), deltas=args.deltas)

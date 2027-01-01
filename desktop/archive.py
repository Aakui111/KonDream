"""Build and verify a versioned ZIP64 portable archive in a staging directory."""
import argparse
import sys
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))
from desktop.patch_tool import should_exclude, validate_build
from pet_voice.versioning import installed


def archive(app):
    tag = installed(app / "app")
    validate_build(app, tag)
    target = app.parent / f"KonDream-Lite-{tag}.zip"
    if target.exists():
        raise FileExistsError(target)
    tmp = target.with_suffix(".zip.partial")
    with ZipFile(tmp, "x", allowZip64=True, compression=ZIP_DEFLATED, compresslevel=2) as z:
        for path in sorted(app.rglob("*")):
            rel = path.relative_to(app)
            if not path.is_file() or path.suffix == ".o" or path.name == ".env":
                continue
            if rel.as_posix() != ".patch_version" and should_exclude(rel.as_posix(), rel):
                continue
            if any(key in rel.as_posix() for key in (".yinqi_pet_", ".kondream_", "live2d联动")):
                raise ValueError(f"Unexpected private file: {rel}")
            mode = ZIP_STORED if path.suffix.lower() in (".png", ".jpg", ".ogg", ".mp3") else ZIP_DEFLATED
            z.write(path, Path("KonDream-Lite") / rel, compress_type=mode)
    with ZipFile(tmp) as z:
        bad = z.testzip()
        if bad or "KonDream-Lite/KonDream.exe" not in z.namelist():
            raise ValueError(f"Archive verification failed: {bad}")
        print("ZIP verified", len(z.infolist()), tmp.stat().st_size)
    tmp.rename(target)
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", type=Path, default=ROOT / "dist/KonDream-Lite")
    print(archive(parser.parse_args().target.resolve()))

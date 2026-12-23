"""Download the pinned official Irodori v5 Small base and DACVAE codec."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import argparse
import hashlib
import os
import random
import time

ROOT = Path(__file__).resolve().parents[1]
MODEL_DIR = ROOT / "models"
MIRRORS = ("https://hf-mirror.com", "https://huggingface.co")
ASSETS = {
    "Irodori-TTS-v5-Small": (
        "Aratako/Irodori-TTS-v5-Small",
        "4d96f8a7c51ae62c70b89ee34b735e521eb074c6",
        {
            "model.safetensors": (
                4_747_968_826,
                "2f586748437a555f8d319b4c9b80c17563a50542715a6565ac351022c35ba718",
            ),
            "tokenizer/tokenizer.json": (
                6_721_090,
                "a0a17ae3525d66367cce393ce261cdea40e1f905",
            ),
            "tokenizer/tokenizer_config.json": (
                928,
                "1a1dc5b9c642c4e2dfdb7d466a5ba3de05265907",
            ),
            "README.md": (
                24_257,
                "ec3de82023816c7c3152d1e77d12197e973b301f",
            ),
        },
    ),
    "DACVAE": (
        "Aratako/Semantic-DACVAE-Japanese-32dim",
        "47376ee24834d7a05a48ebabfe3cde29b3c5e214",
        {
            "weights.pth": (
                429_620_065,
                "db120339c5ee7eca1912cdf29bc612b947a0808e69c3cebfb4936b45a762c1d5",
            ),
            "README.md": (
                5_128,
                "d97a7ea23c0653bc8d323e53d7d22b90bd1ee29b",
            ),
        },
    ),
}
CHUNK_SIZE = 64 * 1024 * 1024
WORKERS = 4


def _digest(path: Path, expected_digest: str) -> str:
    size = path.stat().st_size
    # Hugging Face uses SHA-256 for LFS files and Git blob SHA-1 for small files.
    hash_obj = (
        hashlib.sha256()
        if len(expected_digest) == 64
        else hashlib.sha1(f"blob {size}\0".encode())
    )
    with path.open("rb") as source:
        for block in iter(lambda: source.read(8 * 1024 * 1024), b""):
            hash_obj.update(block)
    return hash_obj.hexdigest()


def _verified(path: Path, size: int, expected_digest: str) -> bool:
    return (
        path.is_file()
        and path.stat().st_size == size
        and _digest(path, expected_digest) == expected_digest
    )


def _fetch_range(
    *, url_path: str, filename: str, folder: str, index: int,
    start: int, size: int, parts: Path,
) -> None:
    target = parts / f"{index:04d}.part"
    if target.is_file() and target.stat().st_size == size:
        return
    pending = target.with_suffix(".partial")
    pending.unlink(missing_ok=True)
    headers = {
        "Range": f"bytes={start}-{start + size - 1}",
        "Accept-Encoding": "identity",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Irodori-Setup/1.0",
    }
    last_error: Exception | None = None
    for attempt in range(10):
        origin = MIRRORS[0] if attempt % 4 != 3 else MIRRORS[1]
        try:
            request_url = f"{origin}/{url_path}?download=true"
            with urlopen(Request(request_url, headers=headers), timeout=70) as response:
                content_range = response.headers.get("Content-Range", "")
                expected_range = f"bytes {start}-{start + size - 1}/"
                if response.status != 206 or not content_range.startswith(expected_range):
                    raise ValueError(
                        f"Unexpected range for {folder}/{filename} {index}: "
                        f"HTTP {response.status}, Content-Range={content_range!r}"
                    )
                pending.parent.mkdir(parents=True, exist_ok=True)
                with pending.open("wb") as output:
                    while block := response.read(1024 * 1024):
                        output.write(block)
            received = pending.stat().st_size
            if received != size:
                raise IOError(f"Expected {size} bytes; received {received}")
            os.replace(pending, target)
            return
        except HTTPError as exc:
            last_error = exc
            if exc.code not in {408, 425, 429, 500, 502, 503, 504}:
                raise
        except Exception as exc:
            last_error = exc
        pending.unlink(missing_ok=True)
        delay = min(2 ** (attempt % 5) + random.random(), 15)
        print(
            f"Retry {folder}/{filename} range {index + 1} via {origin} "
            f"({type(last_error).__name__}); waiting {delay:.0f}s",
            flush=True,
        )
        time.sleep(delay)
    raise RuntimeError(f"Failed to fetch {folder}/{filename} range {index}: {last_error}")


def download(folder: str, filename: str, size: int, checksum: str, *, check: bool) -> None:
    repo_id, revision, _ = ASSETS[folder]
    destination = MODEL_DIR / folder / filename
    if _verified(destination, size, checksum):
        print(f"Verified existing {folder}/{filename}", flush=True)
        return
    if check:
        raise FileNotFoundError(f"Missing or checksum mismatch: {destination}")
    if destination.exists():
        raise ValueError(f"Refusing to overwrite an invalid file: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    url_path = f"{repo_id}/resolve/{revision}/{filename}"
    parts = (
        MODEL_DIR / ".downloads" / folder
        / f"{filename.replace('/', '__')}.chunks-{CHUNK_SIZE}"
    )
    parts.mkdir(parents=True, exist_ok=True)
    total = (size + CHUNK_SIZE - 1) // CHUNK_SIZE
    with ThreadPoolExecutor(max_workers=min(WORKERS, total)) as pool:
        pending = [
            pool.submit(
                _fetch_range,
                url_path=url_path,
                filename=filename,
                folder=folder,
                index=index,
                start=index * CHUNK_SIZE,
                size=min(CHUNK_SIZE, size - index * CHUNK_SIZE),
                parts=parts,
            )
            for index in range(total)
        ]
        finished = 0
        for job in as_completed(pending):
            job.result()
            finished += 1
            if finished % 2 == 0 or finished == total:
                print(f"{folder}/{filename}: {finished}/{total} ranges ready", flush=True)
    assembled = destination.with_name(destination.name + ".download")
    with assembled.open("wb") as output:
        for index in range(total):
            with (parts / f"{index:04d}.part").open("rb") as source:
                for block in iter(lambda: source.read(8 * 1024 * 1024), b""):
                    output.write(block)
    if not _verified(assembled, size, checksum):
        raise ValueError(f"Checksum failed for {assembled}; downloaded ranges were preserved.")
    os.replace(assembled, destination)
    print(f"VERIFIED {folder}/{filename} ({size / 1e9:.3f} GB)", flush=True)
    for index in range(total):
        (parts / f"{index:04d}.part").unlink()
    parts.rmdir()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Verify pinned assets without downloading.")
    args = parser.parse_args()
    jobs = [
        (folder, filename, size, checksum)
        for folder, (_, _, files) in ASSETS.items()
        for filename, (size, checksum) in files.items()
    ]
    for folder, filename, size, checksum in sorted(jobs, key=lambda item: item[2]):
        download(folder, filename, size, checksum, check=args.check)


if __name__ == "__main__":
    main()

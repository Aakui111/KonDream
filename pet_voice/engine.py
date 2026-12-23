"""Persistent Rust/CUDA engine adapter used by the Windows desktop service."""

from __future__ import annotations

import json
import os
import queue
import socket
import struct
import subprocess
import threading
import time
import urllib.error
import urllib.request
import wave
from pathlib import Path
from threading import Event
from urllib.parse import urlsplit

from .engine_types import Clip, DEFAULT_STEPS, GREETING, ROOT, Interrupted, STEPS

RUNTIME = ROOT / "pet_voice" / "rust_runtime"
BINARY = RUNTIME / "bin" / "irodori.exe"
REFERENCE = ROOT / "outputs" / "fubuki_round6_rust_bf16_merged_fixed" / "reference_003_reconstructed.wav"
RUST_BUILD = "irodori-0.1.0-both-win64-exe-sha256-e859260f8957"
STARTUP_TIMEOUT = 180


class Voice:
    """Keep one native Rust service alive; the Python desktop remains UI/orchestration only."""

    compact = False
    cuda = True
    accelerator = True

    def __init__(self):
        for path in (BINARY, REFERENCE,
                     ROOT / "outputs/fubuki_rust_lora_3000_merged/Irodori-TTS-v5-Small/model.safetensors",
                     ROOT / "models/DACVAE/weights.pth"):
            if not path.is_file():
                raise FileNotFoundError(f"Rust voice runtime asset is missing: {path}")
        self._process: subprocess.Popen | None = None
        self._port: int | None = None
        self._base: str | None = None
        self._log = None
        self.info = {
            "engine": "Rust RSVK",
            "engine_revision": RUST_BUILD,
            "backend": "cuda",
            "precision": "bf16",
            "codec_math": "fp32",
            "adapter": "fubuki_rust_lora_3000 (merged)",
            "reference": str(REFERENCE.relative_to(ROOT)),
            "default_steps": DEFAULT_STEPS,
        }

    @staticmethod
    def _free_port() -> int:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            return sock.getsockname()[1]

    def _urlopen(self, path: str, payload=None, *, timeout=5):
        if not self._base:
            raise RuntimeError("Rust TTS server is not running")
        data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            self._base + path,
            data=data,
            headers={"Content-Type": "application/json; charset=utf-8"} if data is not None else {},
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read(), dict(response.headers)

    def _log_tail(self) -> str:
        path = ROOT / "outputs" / "rust_tts_server.log"
        try:
            return "\n".join(path.read_text(encoding="utf-8", errors="replace").splitlines()[-24:])
        except OSError:
            return "(Rust server log is unavailable)"

    def _ensure_started(self):
        if self._process and self._process.poll() is None:
            return
        self._process = None
        if not BINARY.is_file():
            raise FileNotFoundError(f"Rust engine executable is missing: {BINARY}")
        port = self._free_port()
        self._port = port
        self._base = f"http://127.0.0.1:{port}"
        log_path = ROOT / "outputs" / "rust_tts_server.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        self._log = log_path.open("ab", buffering=0)
        env = os.environ.copy()
        env["PATH"] = str(BINARY.parent) + os.pathsep + env.get("PATH", "")
        env["HF_HUB_OFFLINE"] = "1"
        env["TRANSFORMERS_OFFLINE"] = "1"
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        args = [
            str(BINARY), "--config", str(RUNTIME / "config.yaml"),
            "--backend", "cuda", "--dtype", "bf16", "--decoder-math", "fp32",
            "serve", "--bind", f"127.0.0.1:{port}",
        ]
        try:
            self._process = subprocess.Popen(
                args, cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                stdout=self._log, stderr=subprocess.STDOUT,
                creationflags=flags, close_fds=True,
            )
        except OSError:
            self._log.close()
            self._log = None
            raise

        deadline = time.monotonic() + STARTUP_TIMEOUT
        last_error = None
        while time.monotonic() < deadline:
            if self._process.poll() is not None:
                code = self._process.returncode
                self._process = None
                self._close_log()
                raise RuntimeError(
                    f"Rust TTS exited during model load (exit={code}). Log: {log_path}\n{self._log_tail()}"
                )
            try:
                raw, _ = self._urlopen("/healthz", timeout=2)
                status = json.loads(raw)
                if status.get("status") == "ok" and status.get("backend") == "cuda":
                    self.info.update({
                        "status": "ready",
                        "device": status.get("device"),
                        "setup_ms": status.get("setup_ms"),
                        "sample_rate": status.get("sample_rate", 48000),
                        "rust_server_pid": self._process.pid,
                        "rust_server_port": self._port,
                        "runtime_log": str(log_path.relative_to(ROOT)),
                    })
                    return
            except Exception as exc:  # startup remains bounded and reports the process log
                last_error = exc
            time.sleep(0.25)
        self._stop_process(force=True)
        raise TimeoutError(
            f"Rust TTS did not become ready within {STARTUP_TIMEOUT}s; "
            f"last error={last_error!r}\n{self._log_tail()}"
        )

    def _close_log(self):
        if self._log:
            self._log.close()
            self._log = None

    def _stop_process(self, *, force=False):
        process = self._process
        if process and process.poll() is None:
            if not force:
                try:
                    self._urlopen("/control", {"command": "exit"}, timeout=2)
                except Exception:
                    pass
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    force = True
            if force and process.poll() is None:
                process.kill()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
        self._process = None
        self._base = None
        self._port = None
        self.info["status"] = "stopped"
        self._close_log()

    def warmup(self, steps=DEFAULT_STEPS):
        start = time.perf_counter()
        self._ensure_started()
        clip = self.synthesize(GREETING, steps=steps, seed=3000)[0]
        self.info["warmup_s"] = round(time.perf_counter() - start, 3)
        self.info["warmup_audio_s"] = round(clip.seconds, 3)

    def synthesize(self, text, steps=DEFAULT_STEPS, seed=None, cancel: Event | None = None,
                   candidates=1, progress=None):
        if steps not in STEPS:
            raise ValueError(f"steps must be one of {STEPS}")
        if candidates != 1:
            raise ValueError("Rust desktop runtime supports one candidate")
        if cancel is not None and cancel.is_set():
            raise Interrupted()
        self._ensure_started()
        payload = {
            "text": text,
            "num_steps": steps,
            "reference_audio": str(REFERENCE),
            "response_format": "wav",
        }
        if seed is not None:
            payload["seed"] = seed
        if progress:
            progress(0, steps)
        result = queue.Queue(maxsize=1)
        request_started = time.perf_counter()

        def request_audio():
            try:
                result.put((True, self._urlopen("/v1/irodori/synthesize", payload, timeout=900)))
            except BaseException as exc:
                result.put((False, exc))

        threading.Thread(target=request_audio, name="rust-tts-request", daemon=True).start()
        while True:
            if cancel is not None and cancel.wait(0.025):
                self._stop_process(force=True)
                raise Interrupted()
            try:
                ok, value = result.get(timeout=0.025)
                break
            except queue.Empty:
                if not self._process or self._process.poll() is not None:
                    self._process = None
                    self._base = None
                    self._close_log()
                    raise RuntimeError(f"Rust TTS exited unexpectedly.\n{self._log_tail()}")
        if not ok:
            if isinstance(value, urllib.error.HTTPError):
                detail = value.read(2048).decode("utf-8", errors="replace")
                raise RuntimeError(f"Rust TTS HTTP {value.code}: {detail}") from value
            raise RuntimeError(f"Rust TTS request failed: {value}") from value
        wav_bytes, headers = value
        if cancel is not None and cancel.is_set():
            raise Interrupted()
        with wave.open(__import__("io").BytesIO(wav_bytes), "rb") as stream:
            if (stream.getframerate(), stream.getnchannels(), stream.getsampwidth()) != (48000, 1, 2):
                raise ValueError("Rust TTS must return 48 kHz mono PCM16 WAV")
            pcm = stream.readframes(stream.getnframes())
            seconds = len(pcm) / (2 * stream.getframerate())
        if not pcm or len(wav_bytes) < 44:
            raise ValueError("Rust TTS returned an empty WAV")
        peak = max((abs(sample[0]) for sample in struct.iter_unpack("<h", pcm)), default=0) / 32768.0
        if peak < 1e-5:
            raise ValueError("Rust TTS returned silent audio")
        try:
            stats = json.loads(headers.get("X-TTS-Stats", "{}"))
        except (TypeError, json.JSONDecodeError):
            stats = {}
        elapsed_ms = round((time.perf_counter() - request_started) * 1000, 2)
        # The server-side engine time excludes HTTP framing and is kept in stage stats.
        engine_ms = float(stats.get("total_ms", 0) or 0)
        stages = {}
        for key in ("sample_ms", "decode_ms", "predict_duration_ms"):
            if stats.get(key) is not None:
                stages[key.removesuffix("_ms")] = round(float(stats[key]), 2)
        if progress:
            progress(steps, steps)
        actual_seed = int(stats.get("seed", seed if seed is not None else 0))
        return [Clip(wav_bytes, seconds, 48000, actual_seed,
                     elapsed_ms or engine_ms, stages, round(peak, 5))]

    def trim(self):
        try:
            raw, _ = self._urlopen("/stats", timeout=3)
            stats = json.loads(raw)
            return {
                "rust_cuda_pool_reserved_mib": round(stats.get("cuda", {}).get("pool_reserved", 0) / 2**20),
                "rust_cuda_pool_used_mib": round(stats.get("cuda", {}).get("pool_used", 0) / 2**20),
            }
        except Exception:
            return {}

    def close(self):
        self._stop_process()


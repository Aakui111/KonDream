"""Persistent Rust GPU engine adapter used by the desktop service."""

from __future__ import annotations

import json
import logging
import os
import queue
import re
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import wave
from pathlib import Path
from threading import Event
from urllib.parse import urlsplit

from .characters import CHARACTERS, get_character
from .compact_model import cleanup_compact_safetensors, expand_compact_safetensors
from .engine_types import Clip, DEFAULT_STEPS, ROOT, Interrupted, STEPS, canonical_pcm16_wav

LOG = logging.getLogger(__name__)
RUNTIME = ROOT / "pet_voice" / "rust_runtime"


def _binary_path() -> Path:
    return RUNTIME / "bin" / ("irodori.exe" if os.name == "nt" else "irodori")


def _rust_build() -> str:
    if os.name == "nt":
        return "irodori-0.2.0-both-win64-exe-sha256-69055d83f720"
    return "irodori-0.2.0-vulkan-linux-x86_64-sha256-1182e8871aab"


def _configured_backend() -> str:
    default = "cuda" if os.name == "nt" else "vulkan"
    return os.environ.get("IRODORI_BACKEND", default).strip().lower() or default


def _configured_decoder_math() -> str:
    default = "fp16_acc32" if os.name == "nt" else "auto"
    return os.environ.get("IRODORI_DECODER_MATH", default).strip() or default


VULKAN_AMPLE_MIB = 6000


def _configured_device(backend: str) -> str | None:
    if "IRODORI_DEVICE" in os.environ:
        raw = os.environ["IRODORI_DEVICE"].strip()
        if not raw or raw.lower() == "auto":
            return None
        return raw
    return None


def _engine_env(binary: Path) -> dict[str, str]:
    """Let the engine find the libraries that ship next to it."""
    env = os.environ.copy()
    env["PATH"] = str(binary.parent) + os.pathsep + env.get("PATH", "")
    if os.name != "nt":
        existing_ld = env.get("LD_LIBRARY_PATH", "")
        env["LD_LIBRARY_PATH"] = (
            f"{binary.parent}{os.pathsep}{existing_ld}" if existing_ld else str(binary.parent)
        )
    return env


def _pick_vulkan_device(binary: Path) -> str | None:
    """Choose a GPU for Linux: the first with ample memory, otherwise the largest.

    The engine itself always defaults to device 0, which may be a small laptop GPU.
    """
    try:
        result = subprocess.run(
            [str(binary), "--backend", "vulkan", "devices"],
            capture_output=True, encoding="utf-8", timeout=15, check=True,
            env=_engine_env(binary),
        )
        devices = json.loads(result.stdout)["vulkan"]
        sizes = {}
        for index, description in enumerate(devices):
            memory = re.search(r"(\d+) MiB", description)
            if memory and "llvmpipe" not in description:
                sizes[index] = int(memory.group(1))
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        LOG.warning("Could not list Vulkan devices; using the engine default", exc_info=True)
        return None
    if not sizes:
        return None
    ample = [index for index, mib in sizes.items() if mib >= VULKAN_AMPLE_MIB]
    return str(ample[0] if ample else max(sizes, key=sizes.get))


def _configured_budget_mib() -> str | None:
    raw = os.environ.get("IRODORI_BUDGET_MIB", "").strip()
    return raw or None


BINARY = _binary_path()
REFERENCE = CHARACTERS["fubuki"].voice_reference
MIO_REFERENCE = CHARACTERS["mio"].voice_reference
VOICE_PROFILES = {
    char_id: {
        "config": spec.voice_config,
        "model": spec.voice_model,
        "reference": spec.voice_reference,
        "adapter": spec.voice_adapter,
    }
    for char_id, spec in CHARACTERS.items()
}
RUST_BUILD = _rust_build()
DECODER_MATH = _configured_decoder_math()
STARTUP_TIMEOUT = 180
PORT_PROBE_INITIAL_DELAY_S = 0.18
PORT_PROBE_INTERVAL_S = 0.04
PORT_PROBE_TIMEOUT_S = 0.08
GRACEFUL_STOP_TIMEOUT_S = 0.35
GRACEFUL_CANCEL_S = 2.5
_PREFETCH_CHUNK_BYTES = 4 * 1024 * 1024
_PREFETCH_HEAD_BYTES = 64 * 1024 * 1024
_PREFETCH_TAIL_BYTES = 16 * 1024 * 1024
_PREFETCH_DEDUP_S = 30.0
_PREFETCH_LOCK = threading.Lock()
_PREFETCH_INFLIGHT: set[str] = set()
_PREFETCH_LAST: dict[str, float] = {}
_PROCESS_JOB_LOCK = threading.Lock()
_PROCESS_JOB_HANDLE = None
_PRCTL_LOCK = threading.Lock()
_LIBC_PRCTL = None
_PR_SET_PDEATHSIG = 1


def _ensure_process_job_handle():
    global _PROCESS_JOB_HANDLE
    if _PROCESS_JOB_HANDLE is not None:
        return _PROCESS_JOB_HANDLE
    import ctypes
    from ctypes import wintypes

    class _IO_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("ReadOperationCount", ctypes.c_uint64),
            ("WriteOperationCount", ctypes.c_uint64),
            ("OtherOperationCount", ctypes.c_uint64),
            ("ReadTransferCount", ctypes.c_uint64),
            ("WriteTransferCount", ctypes.c_uint64),
            ("OtherTransferCount", ctypes.c_uint64),
        ]

    class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
            ("IoInfo", _IO_COUNTERS),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    kernel32 = ctypes.windll.kernel32
    kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel32.CreateJobObjectW.restype = ctypes.c_void_p
    kernel32.SetInformationJobObject.argtypes = [
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    kernel32.SetInformationJobObject.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel32.CloseHandle.restype = wintypes.BOOL

    handle = kernel32.CreateJobObjectW(None, None)
    if not handle:
        raise OSError("CreateJobObjectW returned NULL")
    info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
    info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    ok = kernel32.SetInformationJobObject(handle, 9, ctypes.byref(info), ctypes.sizeof(info))
    if not ok:
        kernel32.CloseHandle(handle)
        raise OSError("SetInformationJobObject failed")
    _PROCESS_JOB_HANDLE = handle
    return handle


def _assign_to_kill_on_close_job(proc: subprocess.Popen) -> bool:
    """Bind child process to a global Windows kill-on-close Job Object."""
    if os.name != "nt":
        return False
    try:
        import ctypes

        with _PROCESS_JOB_LOCK:
            job = _ensure_process_job_handle()
            kernel32 = ctypes.windll.kernel32
            kernel32.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
            kernel32.AssignProcessToJobObject.restype = ctypes.c_int
            ok = kernel32.AssignProcessToJobObject(job, ctypes.c_void_p(int(proc._handle)))
            if not ok:
                LOG.warning("AssignProcessToJobObject failed for pid=%s", proc.pid)
                return False
            return True
    except Exception as exc:
        LOG.warning("Could not bind child pid=%s to kill-on-close Job Object: %s", getattr(proc, "pid", None), exc)
        return False


def _get_libc_prctl():
    """Load libc.prctl in the parent before fork() to avoid dynamic-loader locks in child."""
    global _LIBC_PRCTL
    if _LIBC_PRCTL is not None:
        return _LIBC_PRCTL
    with _PRCTL_LOCK:
        if _LIBC_PRCTL is None:
            import ctypes

            libc = ctypes.CDLL("libc.so.6", use_errno=True)
            prctl = libc.prctl
            prctl.argtypes = [
                ctypes.c_int,
                ctypes.c_ulong,
                ctypes.c_ulong,
                ctypes.c_ulong,
                ctypes.c_ulong,
            ]
            prctl.restype = ctypes.c_int
            _LIBC_PRCTL = prctl
    return _LIBC_PRCTL


def _make_pdeathsig_preexec():
    """Build a Linux preexec_fn that kills the child if the parent thread/process exits.

    On Linux, PR_SET_PDEATHSIG fires when the calling OS thread terminates, not only
    when the entire process exits. Callers (e.g. Voice._ensure_started) must run on
    a thread that outlives the child process, such as Desktop.worker.
    """
    if os.name == "nt" or not sys.platform.startswith("linux"):
        return None
    prctl = _get_libc_prctl()
    parent_pid = os.getpid()
    parent_tid = threading.get_native_id()
    parent_proc_dir = f"/proc/{parent_pid}"
    parent_task_dir = f"/proc/{parent_pid}/task/{parent_tid}"
    pdeathsig = _PR_SET_PDEATHSIG
    sigkill = int(signal.SIGKILL)

    def _preexec() -> None:
        if prctl(pdeathsig, sigkill, 0, 0, 0) != 0:
            os._exit(1)
        if os.getppid() != parent_pid or (
            os.path.isdir(parent_proc_dir) and not os.path.exists(parent_task_dir)
        ):
            os._exit(1)

    return _preexec


def _is_port_listening(port: int, timeout: float = PORT_PROBE_TIMEOUT_S) -> bool:
    """Lightweight loopback TCP check to avoid Winsock SYN backoff before listen()."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout):
            return True
    except OSError:
        return False


def _read_stream_capped(path: Path, max_bytes: int | None = None, *, offset: int = 0) -> None:
    try:
        with path.open("rb") as fh:
            if offset > 0:
                fh.seek(offset)
            remaining = max_bytes
            while True:
                to_read = _PREFETCH_CHUNK_BYTES if remaining is None else min(_PREFETCH_CHUNK_BYTES, remaining)
                if to_read <= 0:
                    break
                chunk = fh.read(to_read)
                if not chunk:
                    break
                if remaining is not None:
                    remaining -= len(chunk)
    except OSError:
        pass


def prefetch_character_assets(character: str) -> bool:
    """Warm OS page cache for a character's model and reference audio in background."""
    if character not in VOICE_PROFILES:
        return False
    now = time.monotonic()
    with _PREFETCH_LOCK:
        if character in _PREFETCH_INFLIGHT:
            return True
        last = _PREFETCH_LAST.get(character)
        if last is not None and (now - last) < _PREFETCH_DEDUP_S:
            return True
        _PREFETCH_INFLIGHT.add(character)

    profile = VOICE_PROFILES[character]

    def _run() -> None:
        try:
            ref_path = profile["reference"]
            if ref_path.is_file():
                _read_stream_capped(ref_path)
            model_path = profile["model"]
            target = model_path if model_path.is_file() else model_path.parent / "compact.safetensors"
            if target.is_file():
                try:
                    size = target.stat().st_size
                except OSError:
                    size = 0
                if size > 0:
                    _read_stream_capped(target, _PREFETCH_HEAD_BYTES, offset=0)
                    if size > _PREFETCH_HEAD_BYTES:
                        tail_offset = max(_PREFETCH_HEAD_BYTES, size - _PREFETCH_TAIL_BYTES)
                        _read_stream_capped(target, _PREFETCH_TAIL_BYTES, offset=tail_offset)
        finally:
            with _PREFETCH_LOCK:
                _PREFETCH_INFLIGHT.discard(character)
                _PREFETCH_LAST[character] = time.monotonic()

    threading.Thread(target=_run, name=f"prefetch-{character}", daemon=True).start()
    return True


class Voice:
    """Keep one native Rust service alive; the Python desktop remains UI/orchestration only."""

    compact = False
    cuda = True
    accelerator = True

    def __init__(self, character: str = "fubuki"):
        if character not in VOICE_PROFILES:
            raise ValueError(f"Unsupported voice character: {character!r}")
        profile = VOICE_PROFILES[character]
        expand_compact_safetensors(profile["model"])
        binary = _binary_path()
        for path in (binary, profile["config"], profile["reference"], profile["model"],
                     ROOT / "models/DACVAE/weights.pth"):
            if not path.is_file():
                raise FileNotFoundError(f"Rust voice runtime asset is missing: {path}")
        self.character = character
        self._binary = binary
        self._backend = _configured_backend()
        self._decoder_math = _configured_decoder_math()
        self._device = _configured_device(self._backend)
        if self._device is None and self._backend == "vulkan" and os.name != "nt":
            self._device = _pick_vulkan_device(binary)
        self._budget_mib = _configured_budget_mib()
        self.cuda = self._backend == "cuda"
        self.accelerator = True
        self._config = profile["config"]
        self._model = profile["model"]
        self._reference = profile["reference"]
        spec = get_character(character)
        self._warmup_greeting = spec.warmup_greeting
        self._warmup_phrase = spec.warmup_phrase
        self.warmup_clip = None
        self._process: subprocess.Popen | None = None
        self._port: int | None = None
        self._base: str | None = None
        self._log = None
        self.info = {
            "engine": "Rust RSVK",
            "engine_revision": _rust_build(),
            "backend": self._backend,
            "precision": "bf16",
            "codec_math": self._decoder_math,
            "character": character,
            "adapter": profile["adapter"],
            "reference": str(self._reference.relative_to(ROOT)),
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
        """Start the Rust server if needed.

        On Linux, PR_SET_PDEATHSIG ties the child process to the calling OS thread,
        so call this from a long-lived worker thread (such as Desktop.worker).
        """
        if self._process and self._process.poll() is None:
            return
        self._process = None
        # The expanded weights may have been cleaned up since this Voice was created.
        if getattr(self, "_model", None) is not None:
            expand_compact_safetensors(self._model)
        binary = getattr(self, "_binary", None) or _binary_path()
        if not binary.is_file():
            raise FileNotFoundError(f"Rust engine executable is missing: {binary}")
        backend = getattr(self, "_backend", None) or _configured_backend()
        decoder_math = getattr(self, "_decoder_math", None) or _configured_decoder_math()
        device = self._device if hasattr(self, "_device") else _configured_device(backend)
        budget_mib = self._budget_mib if hasattr(self, "_budget_mib") else _configured_budget_mib()
        preexec_fn = _make_pdeathsig_preexec()
        port = self._free_port()
        self._port = port
        self._base = f"http://127.0.0.1:{port}"
        log_path = ROOT / "outputs" / "rust_tts_server.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        self._log = log_path.open("ab", buffering=0)
        env = _engine_env(binary)
        env["HF_HUB_OFFLINE"] = "1"
        env["TRANSFORMERS_OFFLINE"] = "1"
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        args = [
            str(binary), "--config", str(self._config),
            "--backend", backend, "--dtype", "bf16", "--decoder-math", decoder_math,
        ]
        if device is not None:
            args.extend(["--device", device])
        if budget_mib is not None:
            args.extend(["--budget-mib", budget_mib])
        args.extend(["serve", "--bind", f"127.0.0.1:{port}"])
        try:
            self._process = subprocess.Popen(
                args, cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                stdout=self._log, stderr=subprocess.STDOUT,
                creationflags=flags, close_fds=True, preexec_fn=preexec_fn,
            )
            _assign_to_kill_on_close_job(self._process)
        except OSError:
            self._log.close()
            self._log = None
            raise

        deadline = time.monotonic() + STARTUP_TIMEOUT
        last_error = None
        time.sleep(PORT_PROBE_INITIAL_DELAY_S)
        # Phase 1: fast loopback TCP probe avoids Winsock SYN backoff before listen().
        while time.monotonic() < deadline:
            if self._process.poll() is not None:
                code = self._process.returncode
                self._process = None
                self._close_log()
                raise RuntimeError(
                    f"Rust TTS exited during model load (exit={code}). Log: {log_path}\n{self._log_tail()}"
                )
            if _is_port_listening(port, timeout=PORT_PROBE_TIMEOUT_S):
                break
            time.sleep(PORT_PROBE_INTERVAL_S)
        # Phase 2: wait for HTTP /healthz once the socket is listening.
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
                reported_backend = status.get("backend")
                backend_ok = (
                    reported_backend == backend
                    or (backend == "auto" and reported_backend in ("cuda", "vulkan"))
                )
                if status.get("status") == "ok" and backend_ok:
                    actual_backend = reported_backend or backend
                    self.cuda = actual_backend == "cuda"
                    update = {
                        "status": "ready",
                        "backend": actual_backend,
                        "device": status.get("device"),
                        "setup_ms": status.get("setup_ms"),
                        "sample_rate": status.get("sample_rate", 48000),
                        "rust_server_pid": self._process.pid,
                        "rust_server_port": self._port,
                        "runtime_log": str(log_path.relative_to(ROOT)),
                    }
                    if "codec_math" in status:
                        update["codec_math"] = status["codec_math"]
                    self.info.update(update)
                    return
            except Exception as exc:  # startup remains bounded and reports the process log
                last_error = exc
            time.sleep(0.08)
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
                    self._urlopen("/control", {"command": "exit"}, timeout=GRACEFUL_STOP_TIMEOUT_S)
                except Exception:
                    pass
                try:
                    process.wait(timeout=GRACEFUL_STOP_TIMEOUT_S)
                except subprocess.TimeoutExpired:
                    force = True
            if force and process.poll() is None:
                process.kill()
                try:
                    process.wait(timeout=3)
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
        phrase = self._warmup_phrase
        clip = self.synthesize(phrase, steps=steps, seed=3000)[0]
        self.warmup_clip = (phrase, steps, clip)
        self.info["warmup_s"] = round(time.perf_counter() - start, 3)
        self.info["warmup_audio_s"] = round(clip.seconds, 3)

    def _post_synthesize_interruptible(self, payload: dict, cancel: Event | None):
        done = threading.Event()
        outcome: list[tuple[bool, object]] = []

        def request_audio():
            try:
                outcome.append((True, self._urlopen("/v1/irodori/synthesize", payload, timeout=900)))
            except BaseException as exc:
                outcome.append((False, exc))
            finally:
                done.set()

        threading.Thread(target=request_audio, name="rust-tts-request", daemon=True).start()
        cancel_deadline: float | None = None
        while True:
            if done.wait(0.025):
                if cancel is not None and cancel.is_set():
                    raise Interrupted()
                return outcome[0]
            if not self._process or self._process.poll() is not None:
                self._process = None
                self._base = None
                self._close_log()
                if cancel is not None and cancel.is_set():
                    raise Interrupted()
                raise RuntimeError(f"Rust TTS exited unexpectedly.\n{self._log_tail()}")
            if cancel is not None and cancel.is_set():
                if cancel_deadline is None:
                    cancel_deadline = time.perf_counter() + GRACEFUL_CANCEL_S
                elif time.perf_counter() >= cancel_deadline:
                    self._stop_process(force=True)
                    raise Interrupted()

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
            "reference_audio": str(self._reference),
            "response_format": "wav",
        }
        if seed is not None:
            payload["seed"] = seed
        if progress:
            progress(0, steps)
        request_started = time.perf_counter()
        ok, value = self._post_synthesize_interruptible(payload, cancel)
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
        wav_bytes = canonical_pcm16_wav(pcm, 48000)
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
            if "cuda" in stats:
                cuda_stats = stats.get("cuda") or {}
                return {
                    "rust_cuda_pool_reserved_mib": round(cuda_stats.get("pool_reserved", 0) / 2**20),
                    "rust_cuda_pool_used_mib": round(cuda_stats.get("pool_used", 0) / 2**20),
                }
            mem = stats.get("memory")
            if mem is None and isinstance(stats.get("info"), dict):
                mem = stats["info"].get("memory")
            if isinstance(mem, dict):
                return {
                    "rust_vulkan_pool_reserved_mib": round(mem.get("reserved", 0) / 2**20),
                    "rust_vulkan_pool_used_mib": round(mem.get("active", 0) / 2**20),
                }
            if getattr(self, "_backend", "cuda") == "cuda":
                return {
                    "rust_cuda_pool_reserved_mib": 0,
                    "rust_cuda_pool_used_mib": 0,
                }
            return {}
        except Exception:
            return {}

    def close(self):
        self._stop_process()
        cleanup_compact_safetensors(self._model, session_exit=False)


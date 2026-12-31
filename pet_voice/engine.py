"""Persistent Rust/CUDA engine adapter used by the Windows desktop service."""

from __future__ import annotations

import json
import logging
import os
import queue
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
from .runtime_paths import (
    RuntimeSession,
    build_child_environment,
    configured_decoder_math,
    create_runtime_session,
    runtime_revision,
    select_runtime_binary,
)

LOG = logging.getLogger(__name__)
RUNTIME = ROOT / "pet_voice" / "rust_runtime"
BINARY = select_runtime_binary()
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
DECODER_MATH = configured_decoder_math()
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
_DEFAULT_LINUX_TILE = "1024"
_MAX_TILE = 65536
_PRCTL_LOCK = threading.Lock()
_LIBC_PRCTL = None
_PR_SET_PDEATHSIG = 1
_SPAWN_LOCK = threading.Lock()
_SPAWN_QUEUE: queue.SimpleQueue | None = None
_SPAWN_THREAD: threading.Thread | None = None


class RuntimeBinaryMissingError(FileNotFoundError):
    """The selected platform runtime executable does not exist."""


class RuntimeDynamicLibraryError(RuntimeError):
    """The runtime exited because a required shared library could not load."""


class RuntimeCudaInitializationError(RuntimeError):
    """The runtime exited while initializing the requested CUDA backend."""


class RuntimeAPIIncompatibleError(RuntimeError):
    """The local process does not expose the expected Irodori HTTP contract."""


class RuntimeStartupError(RuntimeError):
    """The runtime process exited before reporting a diagnosable ready state."""


def _startup_failure_message(
    log_text: str, log_path: Path, returncode: int | None
) -> tuple[type[RuntimeError], str]:
    lower = log_text.lower()
    suffix = f"exit={returncode}; log={log_path}"
    if any(token in lower for token in (
        "cannot open shared object file",
        "error while loading shared libraries",
        "unable to dynamically load",
        "could not load shared library",
        "libcublas.so",
        "libcublaslt.so",
        "libnvrtc.so",
        "libvulkan.so",
    )):
        return (
            RuntimeDynamicLibraryError,
            f"Irodori runtime could not load a required dynamic library ({suffix})",
        )
    if any(token in lower for token in (
        "cuda driver unavailable",
        "cuda_error",
        "cuda unavailable",
        "no cuda-capable device",
        "no cuda device",
        "failed to initialize cuda",
        "cuda initialization failed",
    )):
        return RuntimeCudaInitializationError, f"Irodori CUDA initialization failed ({suffix})"
    detail = "\n".join(log_text.splitlines()[-24:]) or "(runtime log is empty)"
    return RuntimeStartupError, f"Irodori exited during startup ({suffix})\n{detail}"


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


def _configured_tile(*, system: str | None = None) -> str | None:
    """Return the --tile value to pass, or None to omit it.

    Linux defaults to 1024 to avoid CUDA OOM on 4 GB GPUs when other apps use
    VRAM (upstream Irodori defaults to 4096). Other platforms keep engine
    defaults unless IRODORI_TILE is explicitly set.
    """
    plat = sys.platform if system is None else system
    default = _DEFAULT_LINUX_TILE if plat.startswith("linux") else None
    text = os.environ.get("IRODORI_TILE", "").strip()
    if not text:
        return default
    if text.isascii() and text.isdigit():
        # Bound the conversion even for inputs longer than Python's int digit limit.
        digits = text.lstrip("0") or "0"
        if len(digits) <= len(str(_MAX_TILE)) and int(digits) <= _MAX_TILE:
            return digits
    LOG.warning(
        "Invalid IRODORI_TILE; expected a decimal integer from 0 to %d; using platform default",
        _MAX_TILE,
    )
    return default


def _get_libc_prctl():
    """Load libc.prctl in the parent process before fork() (avoids child dlopen locks)."""
    global _LIBC_PRCTL
    if _LIBC_PRCTL is not None:
        return _LIBC_PRCTL
    with _PRCTL_LOCK:
        if _LIBC_PRCTL is None:
            import ctypes

            libc = ctypes.CDLL("libc.so.6", use_errno=True)
            prctl = libc.prctl
            prctl.argtypes = [
                ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong,
                ctypes.c_ulong, ctypes.c_ulong,
            ]
            prctl.restype = ctypes.c_int
            _LIBC_PRCTL = prctl
    return _LIBC_PRCTL


def _make_pdeathsig_preexec(*, prctl, parent_pid: int, parent_tid: int):
    """Build a child preexec that ties PR_SET_PDEATHSIG to a long-lived parent thread."""
    sigkill = int(signal.SIGKILL)
    parent_task_dir = f"/proc/{parent_pid}/task/{parent_tid}"

    def _preexec() -> None:
        if (
            prctl(_PR_SET_PDEATHSIG, sigkill, 0, 0, 0) != 0
            or os.getppid() != parent_pid
            or not os.path.exists(parent_task_dir)
        ):
            os._exit(1)

    return _preexec


def _spawn_worker_loop(jobs: queue.SimpleQueue) -> None:
    """Run engine Popen calls for the lifetime of this process on one dedicated thread."""
    while True:
        fn, args, kwargs, done, box = jobs.get()
        try:
            box.append(fn(*args, **kwargs))
        except BaseException as exc:
            box.append(exc)
        finally:
            done.set()
            del fn, args, kwargs, done, box


def _ensure_spawn_thread() -> queue.SimpleQueue:
    global _SPAWN_QUEUE, _SPAWN_THREAD
    with _SPAWN_LOCK:
        if _SPAWN_THREAD is None or not _SPAWN_THREAD.is_alive():
            jobs: queue.SimpleQueue = queue.SimpleQueue()
            thread = threading.Thread(
                target=_spawn_worker_loop,
                args=(jobs,),
                name="irodori-pdeathsig-spawn",
                daemon=True,
            )
            thread.start()
            _SPAWN_QUEUE = jobs
            _SPAWN_THREAD = thread
        return _SPAWN_QUEUE


def _spawn_on_persistent_thread(fn, *args, **kwargs):
    jobs = _ensure_spawn_thread()
    done = threading.Event()
    box: list = []
    jobs.put((fn, args, kwargs, done, box))
    # As with a direct Popen, don't abandon a launch that could still create a child.
    done.wait()
    result = box[0]
    if isinstance(result, BaseException):
        raise result
    return result


def _popen_on_spawn_thread(args, popen_kwargs):
    prctl = _get_libc_prctl()
    kwargs = dict(popen_kwargs)
    kwargs["preexec_fn"] = _make_pdeathsig_preexec(
        prctl=prctl,
        parent_pid=os.getpid(),
        parent_tid=threading.get_native_id(),
    )
    return subprocess.Popen(args, **kwargs)


def _popen_engine_process(args, *, system: str | None = None, **popen_kwargs):
    """Launch Irodori with Linux PR_SET_PDEATHSIG(SIGKILL) via a long-lived spawn thread.

    Linux pdeathsig fires when the *thread* that called fork() exits, not only when
    the whole process exits. Routing fork through a persistent spawn thread keeps
    children alive when a short-lived caller thread finishes, while still having the
    kernel kill them immediately if the Python server is killed (including SIGKILL).
    """
    plat = sys.platform if system is None else system
    if not plat.startswith("linux"):
        return subprocess.Popen(args, **popen_kwargs)
    return _spawn_on_persistent_thread(_popen_on_spawn_thread, args, popen_kwargs)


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
        override = os.environ.get("KONDREAM_IRODORI_BIN", "").strip()
        self._binary = select_runtime_binary() if override else BINARY
        if not self._binary.is_file():
            raise RuntimeBinaryMissingError(
                f"Rust voice runtime executable is missing: {self._binary}"
            )
        expand_compact_safetensors(profile["model"])
        for path in (profile["config"], profile["reference"], profile["model"],
                     ROOT / "models/DACVAE/weights.pth"):
            if not path.is_file():
                raise FileNotFoundError(f"Rust voice runtime asset is missing: {path}")
        self._decoder_math = DECODER_MATH
        self._session: RuntimeSession | None = None
        self.character = character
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
            "engine_revision": runtime_revision(
                self._binary, backend="cuda-requested", dtype="bf16-requested",
                codec_math=self._decoder_math,
            ),
            "backend": "unreported",
            "backend_requested": "cuda",
            "precision": "unreported",
            "dtype_requested": "bf16",
            "codec_math": "unreported",
            "decoder_math_requested": self._decoder_math,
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
        session = getattr(self, "_session", None)
        path = session.log if session is not None else ROOT / ".cache" / "irodori" / "startup.log"
        try:
            return "\n".join(path.read_text(encoding="utf-8", errors="replace").splitlines()[-24:])
        except OSError:
            return "(Rust server log is unavailable)"

    def _ensure_started(self):
        if self._process and self._process.poll() is None:
            if getattr(self, "info", {}).get("status") == "stopping":
                raise RuntimeStartupError(
                    f"Previous Irodori child pid={self._process.pid} is still running after "
                    "stop timeout; refusing to reuse it"
                )
            return
        self._process = None
        binary = getattr(self, "_binary", BINARY)
        if not binary.is_file():
            raise RuntimeBinaryMissingError(f"Rust engine executable is missing: {binary}")
        tile = _configured_tile()
        self.info["tile_requested"] = tile
        port = self._free_port()
        self._port = port
        self._base = f"http://127.0.0.1:{port}"
        self._session = create_runtime_session(root=ROOT)
        log_path = self._session.log
        self._log = log_path.open("ab", buffering=0)
        env = build_child_environment(
            binary, decoder_math=getattr(self, "_decoder_math", DECODER_MATH),
            session=self._session,
        )
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        args = [
            str(binary), "--config", str(self._config),
            "--backend", "cuda", "--dtype", "bf16", "--decoder-math",
            getattr(self, "_decoder_math", DECODER_MATH),
        ]
        if tile is not None:
            args.extend(["--tile", tile])
        args.extend(["serve", "--bind", f"127.0.0.1:{port}"])
        try:
            self._process = _popen_engine_process(
                args, cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                stdout=self._log, stderr=subprocess.STDOUT,
                creationflags=flags, close_fds=True,
            )
            _assign_to_kill_on_close_job(self._process)
        except BaseException as exc:
            self._close_log()
            self._base = None
            self._port = None
            if not isinstance(exc, OSError):
                raise
            if not binary.is_file():
                raise RuntimeBinaryMissingError(
                    f"Rust engine executable disappeared before launch: {binary}"
                ) from exc
            if isinstance(exc, FileNotFoundError):
                raise RuntimeDynamicLibraryError(
                    f"Irodori executable exists but its Linux loader or a shared library is missing: "
                    f"binary={binary}; error={exc}"
                ) from exc
            raise RuntimeStartupError(
                f"Could not launch Irodori runtime: binary={binary}; error={exc}"
            ) from exc

        deadline = time.monotonic() + STARTUP_TIMEOUT
        last_error = None
        time.sleep(PORT_PROBE_INITIAL_DELAY_S)
        # Phase 1: fast loopback TCP probe avoids Winsock SYN backoff before listen().
        while time.monotonic() < deadline:
            if self._process.poll() is not None:
                code = self._process.returncode
                log_tail = self._log_tail()
                self._process = None
                self._close_log()
                error_type, message = _startup_failure_message(log_tail, log_path, code)
                raise error_type(message)
            if _is_port_listening(port, timeout=PORT_PROBE_TIMEOUT_S):
                break
            time.sleep(PORT_PROBE_INTERVAL_S)
        # Phase 2: wait for HTTP /healthz once the socket is listening.
        while time.monotonic() < deadline:
            if self._process.poll() is not None:
                code = self._process.returncode
                log_tail = self._log_tail()
                self._process = None
                self._close_log()
                error_type, message = _startup_failure_message(log_tail, log_path, code)
                raise error_type(message)
            try:
                raw, _ = self._urlopen("/healthz", timeout=2)
                try:
                    status = json.loads(raw)
                except (TypeError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                    raise RuntimeAPIIncompatibleError(
                        f"Irodori /healthz returned invalid JSON; log={log_path}"
                    ) from exc
                if not isinstance(status, dict):
                    raise RuntimeAPIIncompatibleError(
                        f"Irodori /healthz response must be a JSON object; log={log_path}"
                    )
                actual_backend = status.get("backend")
                actual_dtype = status.get("dtype")
                actual_codec_math = status.get("codec_math")
                if status.get("status") != "ok" or actual_backend != "cuda":
                    raise RuntimeAPIIncompatibleError(
                        "Irodori /healthz contract mismatch: expected status=ok and backend=cuda, "
                        f"got status={status.get('status')!r}, backend={actual_backend!r}; log={log_path}"
                    )
                if (
                    not isinstance(actual_dtype, str)
                    or not actual_dtype
                    or not isinstance(actual_codec_math, str)
                    or not actual_codec_math
                ):
                    raise RuntimeAPIIncompatibleError(
                        "Irodori /healthz is missing actual dtype or codec_math; "
                        f"log={log_path}"
                    )
                if status.get("sample_rate") != 48000:
                    raise RuntimeAPIIncompatibleError(
                        f"Irodori /healthz sample_rate must be 48000, got {status.get('sample_rate')!r}; "
                        f"log={log_path}"
                    )
                self.info.update({
                    "status": "ready",
                    "backend": actual_backend,
                    "precision": actual_dtype,
                    "codec_math": actual_codec_math,
                    "device": status.get("device"),
                    "setup_ms": status.get("setup_ms"),
                    "sample_rate": status["sample_rate"],
                    "rust_server_pid": self._process.pid,
                    "rust_server_port": self._port,
                    "runtime_log": str(log_path.relative_to(ROOT)),
                })
                self.info["engine_revision"] = runtime_revision(
                    binary, backend=actual_backend, dtype=actual_dtype,
                    codec_math=actual_codec_math,
                )
                return
            except RuntimeAPIIncompatibleError:
                self._stop_process(force=True)
                raise
            except urllib.error.HTTPError as exc:
                if exc.code in (404, 405):
                    self._stop_process(force=True)
                    raise RuntimeAPIIncompatibleError(
                        f"Irodori runtime does not implement GET /healthz (HTTP {exc.code}); "
                        f"log={log_path}"
                    ) from exc
                last_error = exc
            except Exception as exc:  # startup remains bounded and reports the process log
                last_error = exc
            time.sleep(0.08)
        log_tail = self._log_tail()
        error_type, failure = _startup_failure_message(
            log_tail, log_path, self._process.returncode if self._process else None
        )
        self._stop_process(force=True)
        if error_type is not RuntimeStartupError:
            raise error_type(
                f"{failure}; startup timeout={STARTUP_TIMEOUT}s; "
                f"last error={last_error!r}\n{log_tail}"
            )
        raise TimeoutError(
            f"Rust TTS did not become ready within {STARTUP_TIMEOUT}s; "
            f"last error={last_error!r}\n{log_tail}"
        )

    def _close_log(self):
        if self._log:
            self._log.close()
            self._log = None

    def _stop_process(self, *, force=False) -> bool:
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
                try:
                    process.kill()
                except OSError:
                    # The child may have exited between poll() and kill().
                    pass
                try:
                    process.wait(timeout=3)
                except (subprocess.TimeoutExpired, OSError):
                    pass
        if process and process.poll() is None:
            LOG.error("Irodori child pid=%s is still running after stop timeout", process.pid)
            self.info["status"] = "stopping"
            return False
        self._process = None
        self._base = None
        self._port = None
        self.info["status"] = "stopped"
        self._close_log()
        return True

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
                if value.code in (404, 405):
                    raise RuntimeAPIIncompatibleError(
                        "Irodori runtime does not implement POST /v1/irodori/synthesize "
                        f"(HTTP {value.code}): {detail}"
                    ) from value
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
            return {
                "rust_cuda_pool_reserved_mib": round(stats.get("cuda", {}).get("pool_reserved", 0) / 2**20),
                "rust_cuda_pool_used_mib": round(stats.get("cuda", {}).get("pool_used", 0) / 2**20),
            }
        except Exception:
            return {}

    def close(self):
        stopped = self._stop_process()
        if stopped is not False:
            cleanup_compact_safetensors(self._model, session_exit=False)


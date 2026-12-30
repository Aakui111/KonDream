"""Single isolated worker; the native Rust process owns the production TTS engine."""

import multiprocessing
import os
import traceback
from pathlib import Path

from .engine import Voice as RustVoice
from .engine_types import DEFAULT_STEPS, Interrupted


def _serve(pipe, cancelled, cpu, threads, eager, legacy, gpu_backup, character="fubuki"):
    try:
        if gpu_backup or cpu:
            import sys
            from .engine_types import ROOT
            backup = Path(os.environ.setdefault("PET_VOICE_GPU_BACKUP_ROOT",
                                                str(ROOT.parent / (ROOT.name + "_GPU备用"))))
            packages = backup / "Irodori-TTS/.venv/Lib/site-packages"
            if not packages.is_dir():
                raise FileNotFoundError(packages)
            sys.path.insert(0, str(packages))
            from .gpu_fallback import gpu_voice_class
            voice_type = gpu_voice_class()
        else:
            voice_type = RustVoice

        if cpu:
            os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
            from .gpu_fallback import enable_fast_cpu
            voice = voice_type(backend="cpu", precision="fp32", threads=threads,
                               compact=not legacy)
            enable_fast_cpu(voice)
            voice.info["threads"] = threads
        elif gpu_backup:
            voice = voice_type(graphs=not eager, compact=not legacy)
        else:
            voice = voice_type(character=character)

        voice.info["default_steps"] = DEFAULT_STEPS
        voice.info["worker_pid"] = os.getpid()
        pipe.send(("ok", voice.info))
    except Exception as error:
        traceback.print_exc()
        pipe.send(("error", str(error)))
        return

    def report(done, total):
        pipe.send(("progress", (done, total)))

    with pipe:
        while True:
            try:
                op, args = pipe.recv()
            except EOFError:
                break
            if op == "close":
                break
            try:
                if op == "warm":
                    steps = voice.info["default_steps"]
                    voice.warmup(steps=steps)
                    value = voice.info
                elif op == "trim":
                    value = voice.trim() or {}
                    if hasattr(voice, "torch") and getattr(voice, "cuda", False):
                        value["reserved_mib"] = round(voice.torch.cuda.memory_reserved() / 2**20)
                elif op == "speak":
                    value = voice.synthesize(*args, cancel=cancelled, progress=report)
                else:
                    raise ValueError(f"Unknown synthesis operation: {op}")
                pipe.send(("ok", value))
            except Interrupted:
                pipe.send(("stopped", None))
            except Exception as error:
                traceback.print_exc()
                pipe.send(("error", str(error)))
    if hasattr(voice, "close"):
        try:
            voice.close()
        except Exception:
            traceback.print_exc()


class VoiceWorker:
    """All engine calls run sequentially on one private process."""

    def __init__(self, *, cpu=False, threads=4, eager=False,
                 legacy=False, gpu_backup=False, character="fubuki"):
        self.gpu_backup = gpu_backup or cpu
        self.character = character
        ctx = multiprocessing.get_context("spawn")
        self.cuda = not cpu
        self.accelerator = not cpu
        self.compact = self.gpu_backup and not legacy
        self.pipe, child = ctx.Pipe()
        self.stop = ctx.Event()
        self.process = ctx.Process(
            target=_serve, daemon=True,
            args=(child, self.stop, cpu, threads, eager, legacy, gpu_backup, character),
        )
        self.process.start()
        child.close()
        try:
            self.info = self._receive()
        except Exception:
            self.close()
            raise

    def _receive(self, cancel=None, progress=None):
        try:
            while True:
                if cancel is not None:
                    if cancel.is_set():
                        self.stop.set()
                    if not self.pipe.poll(0.02):
                        if not self.process.is_alive():
                            raise EOFError
                        continue
                kind, value = self.pipe.recv()
                if kind == "progress":
                    if progress:
                        progress(*value)
                elif kind == "stopped":
                    raise Interrupted()
                elif kind == "ok":
                    return value
                else:
                    raise RuntimeError(value)
        except (EOFError, OSError) as exc:
            raise RuntimeError("语音进程已退出，请释放模型后重新加载。") from exc

    def warmup(self):
        self.pipe.send(("warm", ()))
        self.info = self._receive()

    def synthesize(self, text, steps, seed, cancel=None, progress=None):
        self.stop.clear()
        if cancel is not None and cancel.is_set():
            raise Interrupted()
        self.pipe.send(("speak", (text, steps, seed)))
        return self._receive(cancel, progress)

    def trim(self):
        self.pipe.send(("trim", ()))
        return self._receive()

    def close(self):
        try:
            if self.process.is_alive():
                self.pipe.send(("close", ()))
        except (OSError, EOFError):
            pass
        try:
            self.pipe.close()
        except OSError:
            pass
        if self.process.is_alive():
            self.process.join(timeout=8)
        if self.process.is_alive():
            self.process.terminate()
            self.process.join(timeout=5)
        if self.process.is_alive():
            self.process.kill()
            self.process.join(timeout=5)
        if self.process.exitcode is not None:
            self.process.close()


def create_engine_instance(
    *,
    cpu: bool = False,
    threads: int = 4,
    eager: bool = False,
    legacy: bool = False,
    gpu_backup: bool = False,
    character: str = "fubuki",
):
    """Create the appropriate engine handle for the requested runtime mode.

    Rust mode talks directly to RustVoice (skipping an extra Windows spawn
    Python process), while CPU/GPU-backup stay isolated in VoiceWorker.
    """
    if not cpu and not gpu_backup:
        return RustVoice(character=character)
    return VoiceWorker(
        cpu=cpu,
        threads=threads,
        eager=eager,
        legacy=legacy,
        gpu_backup=gpu_backup,
        character=character,
    )

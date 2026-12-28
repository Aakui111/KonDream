"""Loopback-only TTS API. The event loop owns turns; one worker owns CUDA."""

import argparse
import asyncio
import base64
import json
import logging
import os
import secrets
import subprocess
import sys
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from urllib.parse import unquote

import uvicorn
from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.staticfiles import StaticFiles

from .bgm_store import (
    MAX_BGM_BYTES, add_builtin_bgm, count_hidden_builtins, delete_bgm,
    get_custom_bgm, list_bgms, list_hidden_builtins, restore_builtin_bgms,
    save_bgm_order, save_custom_bgm,
)
from .chat import router as chat_router
from .engine import Voice as RustVoice
from .engine_types import CPU_STEPS, DEFAULT_STEPS, ROOT, RUST_STEPS, STEPS, Interrupted
from .socket_api import voice_socket
from .turns import (
    EMOTIONS, MAX_SEGMENTS, MAX_TURN, Turn, edge_silence, join_pause,
    mouth_track, polish_pcm, speech_rms, validate_text, wrap_wav,
)

LOG = logging.getLogger("uvicorn.error")
STATIC = Path(__file__).with_name("web")
AVATAR = ROOT / "live2d"
OUTFITS = {"00006_001": "默认", "00006_002": "浓香金桂",
           "00006_003": "梦幻之露", "00006_004": "1UP运动风情"}
CANNED = ("おはよう！", "おかえり！", "ありがとう！")
Emotion = Literal["neutral", "happy", "gentle", "playful", "surprised"]


class Delta(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    text: str = Field(default="", max_length=MAX_TURN)
    final: bool = True


class Input(Delta):
    engine: Literal["rust", "cpu"] | None = None
    steps: int | None = None
    seed: int | None = Field(default=None, ge=0, le=2147483000)
    emotion: Emotion = "neutral"

    @field_validator("steps")
    @classmethod
    def check_steps(cls, value):
        if value is not None and value not in STEPS:
            raise ValueError(f"steps must be one of {STEPS}")
        return value

    @model_validator(mode="after")
    def check_engine_steps(self):
        if self.steps is not None:
            if self.engine == "cpu" and self.steps not in CPU_STEPS:
                raise ValueError(f"cpu steps must be one of {CPU_STEPS}")
            if self.engine == "rust" and self.steps not in RUST_STEPS:
                raise ValueError(f"rust steps must be one of {RUST_STEPS}")
        return self


class Desktop:
    def __init__(self, factory):
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="voice")
        self.factory = factory
        self.engine = "rust"
        self.switch_lock = asyncio.Lock()
        self.cache = {}
        self.default_steps = DEFAULT_STEPS
        self.cache_steps = DEFAULT_STEPS
        self.active = None
        self.phase = "loading"
        self.info = {}
        self.error = None
        self.progress = None
        self.expiry = None
        self.recent = deque(maxlen=5)
        self.trim_handle = None
        self.release_task = None
        self.voice = None

    def _trim(self):
        if self.voice and hasattr(self.voice, "trim"):
            self.info.update(self.voice.trim() or {})

    def _trim_idle(self):
        self.trim_handle = None
        if not self.active and self.phase == "ready":
            self.worker.submit(self._trim)

    def _release(self):
        if hasattr(self.voice, "close"):
            self.voice.close()
        self.voice = None
        self.cache.clear()

    async def release(self):
        if self.phase == "idle":
            return
        if self.active or self.phase not in ("ready", "error"):
            raise HTTPException(409, "请等加载或合成结束后再释放模型。")
        self.phase = "releasing"
        if self.trim_handle:
            self.trim_handle.cancel()
            self.trim_handle = None
        await asyncio.get_running_loop().run_in_executor(self.worker, self._release)
        self.info = {}
        self.error = None
        self.phase = "idle"

    def _load(self):
        start = time.perf_counter()
        self.voice = self.factory()
        self.phase = "warming"
        self.voice.warmup()
        self.default_steps = self.voice.info.get("default_steps", DEFAULT_STEPS)
        self.cache_steps = self.default_steps
        for i, text in enumerate(CANNED):
            self.cache[text] = self.voice.synthesize(text, self.cache_steps, 3000 + i)[0]
        self.info = {**self.voice.info, "startup_s": round(time.perf_counter() - start, 2)}
        self._trim()

    async def boot(self):
        try:
            await asyncio.get_running_loop().run_in_executor(self.worker, self._load)
            self.phase = "ready"
            LOG.info("Voice ready %s", self.info)
        except Exception as exc:
            self.phase = "error"
            self.error = str(exc)
            LOG.exception("Could not initialize voice")

    def begin(self, data, *, single=False):
        if data.engine and data.engine != self.engine:
            raise HTTPException(409, "推理引擎已被切换，请重新选择。")
        if self.phase != "ready":
            raise HTTPException(503, "语音引擎尚未就绪，请查看 /health。")
        steps = self.default_steps if data.steps is None else data.steps
        turn = Turn(steps, data.seed, data.emotion)
        try:
            if single:
                validate_text(data.text)
                if not data.final or not any(c.isalnum() for c in data.text) or len(data.text) > 80:
                    raise ValueError("单次请求需要 1～80 字的完整台词。长文本请使用 /v1/turns。")
                turn.length, turn.received = len(data.text), 1
                turn.final = turn.attached = True
            else:
                turn.feed(data.text, data.final)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if self.active:
            self.finish(self.active)
        self.active = turn
        if not single:
            # A browser can close between POST and opening the response stream.
            self.expiry = asyncio.get_running_loop().call_later(45, self._expire, turn)
        return turn

    def _expire(self, turn):
        if self.active is turn and not turn.attached:
            self.finish(turn)

    def find(self, uid):
        if not self.active or self.active.id != uid:
            raise HTTPException(404, "该轮已结束或被替换。")
        return self.active

    def finish(self, turn, result="interrupted"):
        turn.cancel()
        if self.active is turn:
            self.recent.appendleft(dict(turn.metrics(), result=result, ended_at=time.time()))
            if self.expiry:
                self.expiry.cancel()
                self.expiry = None
            self.active = None
            if getattr(self.voice, "accelerator", getattr(self.voice, "cuda", False)):
                if self.trim_handle:
                    self.trim_handle.cancel()
                self.trim_handle = asyncio.get_running_loop().call_later(8, self._trim_idle)

    def _generate(self, turn, text, index):
        if turn.stop.is_set():
            raise Interrupted()

        def progress(done, total):
            self.progress = (turn.id, index, done, total)

        if turn.seed is None:
            if turn.base_seed is None:
                turn.base_seed = secrets.randbelow(2**31 - MAX_SEGMENTS)
            seed = turn.base_seed
        else:
            seed = turn.seed + index
        marked = EMOTIONS[turn.emotion] + text
        try:
            return self.voice.synthesize(
                marked, steps=turn.steps, seed=seed, cancel=turn.stop, progress=progress
            )[0]
        finally:
            self.progress = None

    async def clip(self, turn, text, index):
        cached = (
            turn.seed is None and turn.steps == self.cache_steps
            and turn.emotion == "neutral" and text in self.cache
        )
        if cached:
            clip = self.cache[text]
        else:
            clip = await asyncio.get_running_loop().run_in_executor(
                self.worker, self._generate, turn, text, index
            )
        if turn.stop.is_set():
            raise Interrupted()
        return clip, cached

    async def events(self, turn):
        index = 0
        previous, trailing = "", 0
        target_rms = None
        result = "interrupted"
        try:
            async for text in turn.pieces():
                clip, cached = await self.clip(turn, text, index)
                pcm = clip.wav[44:]
                if index == 0:
                    target_rms = speech_rms(pcm, clip.sample_rate) or None
                polished = polish_pcm(pcm, clip.sample_rate, target_rms=target_rms if index else None)
                wav = wrap_wav(clip.wav, polished)
                if index:
                    wav = join_pause(previous, trailing, wav, clip.sample_rate)
                previous = text
                trailing = edge_silence(polished, clip.sample_rate, tail=True)
                seconds = (len(wav)-44)/(2*clip.sample_rate)
                turn.record_clip(clip, cached, seconds)
                yield encode_event(
                    "audio", index=index, text=text, emotion=turn.emotion, steps=turn.steps,
                    sample_rate=clip.sample_rate, seconds=seconds, seed=clip.seed,
                    synthesis_ms=0 if cached else clip.ms, cached=cached,
                    mouth_hz=50, mouth=mouth_track(wav),
                    wav_base64=base64.b64encode(wav).decode("ascii"),
                )
                index += 1
            result = "done"
            yield encode_event("done", count=index)
        except Interrupted:
            yield encode_event("interrupted")
        except TimeoutError:
            result = "timeout"
            yield encode_event("error", message="等待下一段文字超时。")
        except Exception:
            result = "error"
            LOG.exception("Synthesis failed")
            yield encode_event("error", message="合成失败，请查看服务窗口。")
        finally:
            self.finish(turn, result)


def encode_event(kind, **data):
    return (json.dumps({"type": kind, **data}, ensure_ascii=False) + "\n").encode()


def make_app(factory=RustVoice, *, open_url=None, chat_only=False, factories=None, initial="rust"):
    @asynccontextmanager
    async def lifespan(app):
        desk = app.state.desk = Desktop(factory)
        desk.engine = initial
        desk.phase = "loading"
        desk.loading = asyncio.create_task(desk.boot())

        async def open_player():
            import webbrowser

            await asyncio.sleep(0.75)
            await asyncio.to_thread(webbrowser.open, open_url)

        browser = asyncio.create_task(open_player()) if open_url else None
        try:
            yield
        finally:
            if browser:
                browser.cancel()
            if desk.active:
                desk.finish(desk.active)
            if desk.loading:
                await desk.loading
            if desk.release_task and not desk.release_task.done():
                await desk.release_task
            if desk.trim_handle:
                desk.trim_handle.cancel()
            await asyncio.get_running_loop().run_in_executor(desk.worker, desk._release)
            desk.worker.shutdown(wait=True, cancel_futures=True)

    app = FastAPI(title="桌宠语音", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.include_router(chat_router)
    app.mount("/live2d", StaticFiles(directory=STATIC / "live2d"), name="live2d")
    app.mount("/theme", StaticFiles(directory=STATIC / "theme"), name="theme")
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        origin = request.headers.get("origin")
        if origin and origin != "http://" + request.headers.get("host", ""):
            return JSONResponse({"detail": "仅允许本机同源访问。"}, status_code=403)
        if request.method == "POST":
            length = request.headers.get("content-length", "")
            if request.url.path == "/bgm/upload":
                if not length.isdecimal() or int(length) <= 0 or int(length) > MAX_BGM_BYTES:
                    return JSONResponse({"detail": "音频文件最大为 25 MB，请提供有效 Content-Length。"}, status_code=413)
                ctype = request.headers.get("content-type", "").split(";")[0].strip().lower()
                if not (ctype == "application/octet-stream" or ctype.startswith("audio/")):
                    return JSONResponse({"detail": "请使用 audio/* 或 application/octet-stream 上传音频。"}, status_code=415)
            else:
                if not length.isdecimal() or len(length) > 5 or int(length) > 16384:
                    return JSONResponse({"detail": "请求体最大为 16 KiB，请提供 Content-Length。"}, status_code=413)
                if request.headers.get("content-type", "").split(";")[0] != "application/json":
                    return JSONResponse({"detail": "需要 application/json。"}, status_code=415)
        response = await call_next(request)
        assets = request.url.path.startswith(("/avatar/", "/live2d/", "/theme/"))
        response.headers["Cache-Control"] = "private, no-cache" if assets else "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        wasm = "script-src 'self' 'wasm-unsafe-eval'; " if request.url.path == "/" else ""
        response.headers["Content-Security-Policy"] = wasm + (
            "default-src 'self'; media-src 'self' blob:; object-src 'none'; "
            "base-uri 'none'; frame-ancestors 'none'"
        )
        return response

    @app.get("/avatar/服装配置索引.json")
    async def outfits():
        files = sorted((AVATAR / "models").glob("*/*.model3.json"), key=lambda p: p.name)
        return [{"服装": OUTFITS.get(p.name.split(".")[0], p.name.split(".")[0]),
                 "模型配置": p.relative_to(AVATAR).as_posix()} for p in files]

    @app.get("/avatar/{asset:path}")
    async def avatar(asset: str):
        path = (AVATAR / asset).resolve()
        if (not path.is_relative_to(AVATAR.resolve()) or not path.is_file()
                or not path.name.endswith((".model3.json", ".moc3", ".png", ".physics3.json",
                                           ".motion3.json", ".exp3.json"))):
            raise HTTPException(404)
        return FileResponse(path)

    @app.get("/")
    async def home():
        return FileResponse(STATIC / "chat.html")

    @app.get("/chat.js")
    async def chat_script():
        return FileResponse(STATIC / "chat.js", media_type="text/javascript")

    @app.get("/chat.css")
    async def chat_css():
        return FileResponse(STATIC / "chat.css", media_type="text/css")

    @app.post("/v1/open-tui")
    async def open_tui(request: Request):
        client_host = request.client.host if request.client else None
        if client_host not in (None, "127.0.0.1", "::1", "localhost"):
            raise HTTPException(403, "仅允许本机请求打开监控 TUI。")
        port = request.url.port or 8876
        portable = ROOT / "portable_monitor.py"
        dev_tui = ROOT / "tools" / "start_voice_tui.py"
        flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
        if portable.is_file():
            cmd = [sys.executable, "-E", "-s", "-B", "-X", "utf8", "-u", str(portable)]
            env = None
        elif dev_tui.is_file():
            cmd = [sys.executable, "-X", "utf8", "-u", str(dev_tui)]
            env = dict(
                os.environ,
                PYTHONUTF8="1",
                PYTHONPATH=str(ROOT),
                PET_VOICE_SERVICE_URL=f"http://127.0.0.1:{port}",
            )
        else:
            raise HTTPException(404, "未找到 TUI 监控启动脚本。")
        try:
            subprocess.Popen(cmd, cwd=ROOT, env=env, creationflags=flags)
        except OSError as exc:
            raise HTTPException(500, f"无法启动监控 TUI：{exc}") from None
        return {"ok": True}

    @app.post("/v1/wake")
    async def wake(engine: Literal["rust", "cpu"] | None = None):
        desk = app.state.desk
        async with desk.switch_lock:
            if desk.release_task and not desk.release_task.done():
                await asyncio.shield(desk.release_task)
            if engine and engine != desk.engine:
                if not factories or engine not in factories:
                    raise HTTPException(409, "此入口不支持切换，请使用主聊天入口。")
                desk.release_task = asyncio.create_task(desk.release())
                await asyncio.shield(desk.release_task)
                desk.factory = factories[engine]
                desk.engine = engine
            if desk.phase == "idle":
                desk.phase = "loading"
                desk.loading = asyncio.create_task(desk.boot())
            return {"status": desk.phase, "engine": desk.engine}

    @app.post("/v1/release")
    async def release():
        desk = app.state.desk
        if desk.release_task is None or desk.release_task.done():
            desk.release_task = asyncio.create_task(desk.release())
        await asyncio.shield(desk.release_task)
        return {"status": desk.phase}

    @app.get("/studio")
    async def studio():
        return FileResponse(STATIC / "index.html")

    @app.get("/compare")
    async def compare():
        return FileResponse(STATIC / "compare.html")

    @app.get("/compare.css")
    async def compare_css():
        return FileResponse(STATIC / "compare.css", media_type="text/css")

    @app.get("/compare.js")
    async def compare_js():
        return FileResponse(STATIC / "compare.js", media_type="text/javascript")

    @app.get("/samples/{group}/{name}")
    async def sample(group: str, name: str):
        import re
        if group not in ("cpu", "cpu_fast") or not re.fullmatch(
            r"test_(name|short|long)_(8|12|24)_20_(300)?[012]\.wav", name
        ):
            raise HTTPException(404)
        path = ROOT / "outputs/voice_bench" / group / name
        if not path.is_file():
            raise HTTPException(404)
        return FileResponse(path, media_type="audio/wav")

    @app.get("/icon.svg")
    async def icon():
        return FileResponse(STATIC / "icon.svg", media_type="image/svg+xml")

    @app.get("/app.js")
    async def script():
        return FileResponse(STATIC / "app.js", media_type="text/javascript")

    @app.get("/steps.js")
    async def steps_script():
        return FileResponse(STATIC / "steps.js", media_type="text/javascript")

    @app.get("/ui_sfx.js")
    async def ui_sfx_script():
        return FileResponse(STATIC / "ui_sfx.js", media_type="text/javascript")

    @app.get("/bgm.js")
    async def bgm_script():
        return FileResponse(STATIC / "bgm.js", media_type="text/javascript")

    def _bgm_payload(items=None):
        return {
            "items": list_bgms() if items is None else items,
            "removed_builtins": list_hidden_builtins(),
            "hidden_builtins": count_hidden_builtins(),
        }

    @app.get("/bgm/list")
    async def bgm_list():
        return _bgm_payload()

    @app.put("/bgm/order")
    async def bgm_order(request: Request):
        try:
            body = await request.json()
        except ValueError:
            raise HTTPException(400, "无效的 JSON 请求。") from None
        ids = body.get("ids") if isinstance(body, dict) else None
        if not isinstance(ids, list) or len(ids) > 100 or not all(isinstance(x, str) for x in ids):
            raise HTTPException(422, "排序参数格式不正确。")
        try:
            items = save_bgm_order(ids)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return _bgm_payload(items)

    @app.post("/bgm/add")
    async def bgm_add(request: Request):
        try:
            body = await request.json()
        except ValueError:
            raise HTTPException(400, "无效的 JSON 请求。") from None
        bgm_id = body.get("id") if isinstance(body, dict) else None
        if not isinstance(bgm_id, str) or not bgm_id.strip():
            raise HTTPException(422, "请指定有效的曲目 ID。")
        try:
            items = add_builtin_bgm(bgm_id.strip())
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        return _bgm_payload(items)

    @app.post("/bgm/restore")
    async def bgm_restore():
        items = restore_builtin_bgms()
        return _bgm_payload(items)

    @app.post("/bgm/upload")
    async def bgm_upload(request: Request):
        raw_name = unquote(request.headers.get("x-bgm-name", ""))
        raw = await request.body()
        if not raw or len(raw) > MAX_BGM_BYTES:
            raise HTTPException(413, "音频文件大小需在 1 字节至 25 MB 之间。")
        try:
            return save_custom_bgm(raw_name, raw)
        except OverflowError as exc:
            raise HTTPException(409, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get("/bgm/file/{bgm_id}")
    async def bgm_file(bgm_id: str):
        found = get_custom_bgm(bgm_id)
        if not found:
            raise HTTPException(404)
        path, media_type = found
        return FileResponse(path, media_type=media_type)

    @app.delete("/bgm/{bgm_id}")
    async def bgm_delete(bgm_id: str):
        return {"deleted": delete_bgm(bgm_id)}

    @app.get("/style.css")
    async def css():
        return FileResponse(STATIC / "style.css", media_type="text/css")

    @app.get("/health")
    async def health(monitor: bool = False):
        desk = app.state.desk
        progress = desk.progress
        if progress and desk.active and progress[0] == desk.active.id:
            progress = dict(index=progress[1], step=progress[2], steps=progress[3])
        else:
            progress = None
        state = dict(
            service="pet-voice-v1", status=desk.phase, error=desk.error, runtime=desk.info, engine=desk.engine,
            default_steps=desk.default_steps, cache_steps=desk.cache_steps, cached_phrases=list(desk.cache),
            progress=progress, active=desk.active is not None,
        )

        if monitor:
            state.update(current=desk.active.metrics() if desk.active else None, recent=list(desk.recent))
        return state

    @app.websocket("/v1/voice")
    async def voice(websocket: WebSocket):
        await voice_socket(websocket, app.state.desk, Input, Delta)

    @app.post("/local/shutdown")
    async def shutdown(request: Request):
        if request.headers.get("origin") or request.headers.get("x-pet-voice") != "stop":
            raise HTTPException(403, "请使用本机停止脚本。")
        desk = app.state.desk
        if desk.active:
            desk.finish(desk.active)
        app.state.server.should_exit = True
        return {"stopping": True}

    @app.post("/v1/turns")
    async def begin(data: Input):
        turn = app.state.desk.begin(data)
        return dict(id=turn.id, stream=f"/v1/turns/{turn.id}/stream")

    @app.post("/v1/turns/{uid}/text")
    async def append(uid: str, delta: Delta):
        turn = app.state.desk.find(uid)
        try:
            turn.feed(delta.text, delta.final)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return dict(accepted=turn.received, final=turn.final)

    @app.get("/v1/turns/{uid}/stream")
    async def stream(uid: str):
        desk = app.state.desk
        turn = desk.find(uid)
        if turn.attached:
            raise HTTPException(409, "此轮已有播放客户端。")
        turn.attached = True
        return StreamingResponse(desk.events(turn), media_type="application/x-ndjson")

    @app.delete("/v1/turns/{uid}")
    async def interrupt(uid: str):
        desk = app.state.desk
        if desk.active and desk.active.id == uid:
            desk.finish(desk.active)
        return Response(status_code=204)

    @app.post("/v1/speech")
    async def speech(data: Input, request: Request):
        desk = app.state.desk
        turn = desk.begin(data, single=True)
        task = asyncio.create_task(desk.clip(turn, data.text.strip(), 0))
        result = "interrupted"
        try:
            while not task.done():
                await asyncio.wait({task}, timeout=0.08)
                if not task.done() and await request.is_disconnected():
                    turn.cancel()
            clip, cached = await task
            turn.record_clip(clip, cached, clip.seconds)
            result = "done"
            headers = {
                "X-Seed": str(clip.seed), "X-Duration-Seconds": str(clip.seconds),
                "X-Synthesis-Ms": str(0 if cached else clip.ms), "X-Cached": str(int(cached)),
            }
            return Response(clip.wav, media_type="audio/wav", headers=headers)
        except Interrupted as exc:
            raise HTTPException(409, "本轮已被打断。") from exc
        except Exception:
            result = "error"
            raise
        finally:
            desk.finish(turn, result)
            if not task.done():
                task.cancel()

    return app


def main():
    import http.client
    import importlib.util
    import webbrowser

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", default=8876, type=int)
    parser.add_argument("--chat", action="store_true", help="Start with text chat only")
    parser.add_argument("--eager", action="store_true", help="Do not capture CUDA graphs")
    parser.add_argument("--cpu-fast", action="store_true", help="CPU-only oneDNN INT8 inference")
    parser.add_argument("--threads", type=int, choices=range(1, 21), help="CPU inference threads")
    parser.add_argument("--legacy", action="store_true", help="Use the previous full model path (GPU backup only)")
    parser.add_argument("--gpu-backup", action="store_true", help="Use the isolated Python/CUDA backup engine")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--open", action=argparse.BooleanOptionalAction, default=False,
                      help="Open the local player on startup")
    mode.add_argument("--stop", action="store_true", help="Stop this local voice service")
    args = parser.parse_args()
    url = f"http://127.0.0.1:{args.port}/"
    if not args.chat:
        url += "studio"
    conn = http.client.HTTPConnection("127.0.0.1", args.port, timeout=3)
    try:
        conn.request("GET", "/health")
        response = conn.getresponse()
        if response.status != 200 or json.loads(response.read(16384)).get("service") != "pet-voice-v1":
            raise SystemExit(f"Port {args.port} is occupied by another service")
        if args.stop:
            conn.request("POST", "/local/shutdown", body=b"{}",
                         headers={"Content-Type": "application/json", "X-Pet-Voice": "stop"})
            if conn.getresponse().status != 200:
                raise SystemExit("Shutdown failed")
        elif args.open:
            webbrowser.open(url)
        else:
            print(f"Voice service is already running at {url}")
        return
    except ConnectionRefusedError:
        if args.stop:
            print("Voice service is already stopped")
            return
    finally:
        conn.close()

    sys.path.insert(0, str(ROOT / ".petdeps"))
    if importlib.util.find_spec("websockets") is None:
        raise SystemExit("Missing .petdeps/websockets. See PET_VOICE.md for the install command.")
    from .worker import VoiceWorker
    import os

    def create_voice(cpu=False):
        return VoiceWorker(cpu=cpu,
                           threads=args.threads or min(20, os.cpu_count() or 4),
                           eager=args.eager, legacy=args.legacy,
                           gpu_backup=args.gpu_backup)

    initial = "cpu" if args.cpu_fast else "rust"
    factories = {"rust": create_voice, "cpu": lambda: create_voice(True)}
    app = make_app(factories[initial], open_url=url if args.open else None, chat_only=args.chat,
                   factories=None if args.gpu_backup else factories, initial=initial)
    config = uvicorn.Config(
        app, host="127.0.0.1", port=args.port, ws="websockets-sansio",
        ws_max_size=16384, ws_per_message_deflate=False, access_log=False,
        proxy_headers=False, timeout_graceful_shutdown=2,
    )
    app.state.server = uvicorn.Server(config)
    app.state.server.run()


if __name__ == "__main__":
    main()


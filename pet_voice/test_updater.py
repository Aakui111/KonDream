import asyncio
import hashlib
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi import FastAPI

from . import updater as u


def archive(files):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        for name, content in files.items():
            z.writestr(name, content)
    return data.getvalue()


def release(parts):
    return {"tag_name": "v9.0.0", "assets": [
        {"name": name, "size": len(data), "digest": "sha256:" + hashlib.sha256(data).hexdigest()}
        for name, data in parts.items()
    ]}


def fake_fetch(parts):
    def fetch(url, timeout):
        data = json.dumps(release(parts)).encode() if url == u.API else parts[url.rsplit("/", 1)[1]]
        response = io.BytesIO(data)
        response.geturl = lambda: url
        return response
    return fetch


HTML = "app/pet_voice/web/chat.html"
NEW = b'<span id="appVersion">v9.0.0</span>'
FILES = {HTML: NEW, "KonDream.exe": b"stub", "runtime/python.exe": b"stub", "app/pet_voice/server.py": b""}


class UpdateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)

    def test_stable_only(self):
        self.assertGreater(u.version("v1.10.0"), u.version("v1.9.2"))
        for tag in ("v1.0.1", "v1.1.0"):
            self.assertEqual(u.choose({"tag_name": tag}, "v1.1.0", True), [])
        self.assertEqual(u.choose({"tag_name":"v9.0.0-beta", "prerelease":True}, "v1.1.0", True), [])

    def test_split_full_and_no_overwrite(self):
        blob = archive({"KonDream-Lite/" + k: v for k, v in FILES.items()})
        parts = {"KonDream-Lite-v9.0.0.zip.001": blob[:40], "KonDream-Lite-v9.0.0.zip.002": blob[40:]}
        job = u.Updates()
        job.home = None
        with patch.object(u, "fetch", fake_fetch(parts)), patch.object(Path, "home", return_value=self.base):
            job.check()
            job.install()
            self.assertEqual(u.installed(job.folder / "app"), "v9.0.0")
            with self.assertRaises(ValueError):
                job.install()
            job.check()
            self.assertEqual(job.state["status"], "installed")

    def test_incremental_keeps_old(self):
        job = u.Updates()
        home = job.home = self.base / "old"
        for name, content in FILES.items():
            f = home / name
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(content.replace(b"v9.0.0", job.current.encode()))
        (home / "obsolete").touch()
        meta = {"from_version":job.current, "to_version":"v9.0.0", "added":{}, "deleted":["obsolete"],
                "modified":{HTML:{"sha256":hashlib.sha256(NEW).hexdigest()}}}
        parts = {f"KonDream-Lite-patch-{job.current}-to-v9.0.0.zip":
                 archive({"patch.json":json.dumps(meta), "payload/" + HTML: NEW})}
        with patch.object(u, "fetch", fake_fetch(parts)):
            job.check()
            job.install()
        self.assertEqual(u.installed(home / "app"), job.current)
        self.assertTrue((home / "obsolete").exists())
        self.assertFalse((job.folder / "obsolete").exists())
        self.assertEqual(u.installed(job.folder / "app"), "v9.0.0")

    def test_bad_digest_and_unsafe_paths(self):
        parts = {"KonDream-Lite-v9.0.0.zip": b"test"}
        job = u.Updates()
        job.home = None
        with patch.object(u, "fetch", fake_fetch(parts)), patch.object(Path, "home", return_value=self.base):
            job.check()
            parts["KonDream-Lite-v9.0.0.zip"] = b"oops"
            with self.assertRaises(ValueError):
                job.install()
        self.assertFalse(list((self.base / "KonDream").iterdir()))
        for name in ("../outside", "app/../../outside", "C:/bad", "/root", "a:b", "app\\bad"):
            with self.assertRaises(ValueError):
                u.safe_path(self.base, name)


class RouteTests(unittest.IsolatedAsyncioTestCase):
    async def test_one_startup_check_retry_and_origin(self):
        app = FastAPI()
        app.include_router(u.update_router())
        headers = {"origin":"http://127.0.0.1", "x-kondream-update":"1"}
        with patch.object(u, "fetch", side_effect=TimeoutError()) as fetch:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=headers["origin"]) as c:
                async def wait():
                    for _ in range(100):
                        if (await c.get("/v1/update")).json()["status"] == "error":
                            return
                        await asyncio.sleep(.01)
                    self.fail("update did not finish")
                await wait()
                await wait()
                self.assertEqual(fetch.call_count, 1)
                self.assertEqual((await c.post("/v1/update/install")).status_code, 403)
                await c.post("/v1/update/check", headers=headers)
                await wait()
                self.assertEqual(fetch.call_count, 2)

import struct
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx

from . import bgm_store
from .server import make_app


def _make_wav_bytes() -> bytes:
    sample_rate = 8000
    num_samples = 800
    data_size = num_samples * 2
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + data_size,
        b"WAVE",
        b"fmt ",
        16,
        1,
        1,
        sample_rate,
        sample_rate * 2,
        2,
        16,
        b"data",
        data_size,
    )
    return header + (b"\x00" * data_size)


def setUpModule():
    """Keep app shutdown in tests from deleting the real expanded model."""
    from unittest.mock import patch
    from . import server

    cleanup = patch.object(server, "cleanup_compact_safetensors")
    cleanup.start()
    unittest.addModuleCleanup(cleanup.stop)


class BgmTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(bgm_store, "CUSTOM_DIR", root / "bgm"))

    async def test_theme_urls_follow_character_registry(self):
        from dataclasses import replace
        from . import server
        root = Path(self.enterContext(TemporaryDirectory()))
        music = root / "theme/bgm"
        music.mkdir(parents=True)
        (root / "live2d").mkdir()
        (music / "guest_theme.mp3").touch()
        guest = replace(server.CHARACTERS["sora"], id="guest")
        with patch.dict(server.CHARACTERS, guest=guest), patch.object(server, "STATIC", root):
            transport = httpx.ASGITransport(app=make_app())
            async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
                data = (await client.get("/bgm/list")).json()
                self.assertEqual(set(data["theme_urls"]), set(server.CHARACTERS))
                self.assertEqual(data["theme_urls"]["guest"], "/theme/bgm/guest_theme.mp3")
                self.assertIsNone(data["theme_urls"]["sora"])
                (music / "sora_theme.ogg").touch()
                data = (await client.get("/bgm/list")).json()
                self.assertEqual(data["sora_theme_url"], "/theme/bgm/sora_theme.ogg")
                self.assertEqual(data["theme_urls"]["sora"], data["sora_theme_url"])

    async def test_bgm_routes_and_limits(self):
        transport = httpx.ASGITransport(app=make_app())
        wav = _make_wav_bytes()
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
            # 8 clean built-in tracks are listed with Fubuki theme first.
            listing = await client.get("/bgm/list")
            self.assertEqual(listing.status_code, 200)
            builtins = [i for i in listing.json()["items"] if i["source"] == "builtin"]
            self.assertEqual(len(builtins), 8)
            self.assertEqual(builtins[0]["id"], "builtin_fubuki_theme")

            # Reject bad content-type and invalid audio bytes.
            bad_type = await client.post(
                "/bgm/upload",
                content=wav,
                headers={"Content-Type": "text/plain", "X-BGM-Name": "test.wav"},
            )
            self.assertEqual(bad_type.status_code, 415)

            bad_audio = await client.post(
                "/bgm/upload",
                content=b"not an audio file at all",
                headers={"Content-Type": "application/octet-stream", "X-BGM-Name": "fake.wav"},
            )
            self.assertEqual(bad_audio.status_code, 422)

            # Reject oversized upload by Content-Length.
            too_big = await client.post(
                "/bgm/upload",
                content=b"x",
                headers={
                    "Content-Type": "application/octet-stream",
                    "Content-Length": str(bgm_store.MAX_BGM_BYTES + 1),
                    "X-BGM-Name": "huge.wav",
                },
            )
            self.assertEqual(too_big.status_code, 413)

            # Non-BGM POST still enforces 16 KiB JSON-only limit.
            non_bgm = await client.post(
                "/chat/memory/confirm",
                content=b"a" * 20000,
                headers={"Content-Type": "application/json"},
            )
            self.assertEqual(non_bgm.status_code, 413)

            # Valid upload, fetch, and delete.
            uploaded = await client.post(
                "/bgm/upload",
                content=wav,
                headers={"Content-Type": "application/octet-stream", "X-BGM-Name": "my%20theme.wav"},
            )
            self.assertEqual(uploaded.status_code, 200)
            item = uploaded.json()
            self.assertEqual(item["name"], "my theme")
            self.assertEqual(item["source"], "custom")

            fetched = await client.get(item["url"])
            self.assertEqual(fetched.status_code, 200)
            self.assertEqual(fetched.content, wav)

            # Traversal / invalid ID returns 404.
            self.assertEqual((await client.get("/bgm/file/not_a_valid_id")).status_code, 404)

            # Serve /bgm.js explicitly.
            js = await client.get("/bgm.js")
            self.assertEqual(js.status_code, 200)

            deleted = await client.delete(f"/bgm/{item['id']}")
            self.assertEqual(deleted.status_code, 200)
            self.assertTrue(deleted.json()["deleted"])
            self.assertEqual((await client.get(item["url"])).status_code, 404)

    async def test_bgm_order_and_builtin_hide_restore(self):
        transport = httpx.ASGITransport(app=make_app())
        wav = _make_wav_bytes()
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
            uploaded = await client.post(
                "/bgm/upload",
                content=wav,
                headers={"Content-Type": "application/octet-stream", "X-BGM-Name": "custom_top.wav"},
            )
            self.assertEqual(uploaded.status_code, 200)
            cid = uploaded.json()["id"]

            # Put custom track first, ahead of built-ins.
            bad_order = await client.put("/bgm/order", json={"ids": "oops"})
            self.assertEqual(bad_order.status_code, 422)
            reordered = await client.put(
                "/bgm/order",
                json={"ids": [cid, "builtin_house_night", "builtin_fubuki_theme"]},
            )
            self.assertEqual(reordered.status_code, 200)
            ids = [i["id"] for i in reordered.json()["items"]]
            self.assertEqual(ids[:3], [cid, "builtin_house_night", "builtin_fubuki_theme"])

            # Removing a built-in hides it into removed_builtins; single add or restore brings it back.
            hide = await client.delete("/bgm/builtin_house_noon")
            self.assertEqual(hide.status_code, 200)
            self.assertTrue(hide.json()["deleted"])
            hide2 = await client.delete("/bgm/builtin_house_evening")
            self.assertTrue(hide2.json()["deleted"])
            after_hide = await client.get("/bgm/list")
            self.assertEqual(after_hide.json()["hidden_builtins"], 2)
            removed_ids = [i["id"] for i in after_hide.json()["removed_builtins"]]
            self.assertEqual(removed_ids, ["builtin_house_noon", "builtin_house_evening"])
            self.assertNotIn("builtin_house_noon", [i["id"] for i in after_hide.json()["items"]])

            bad_add = await client.post("/bgm/add", json={"id": "unknown_id"})
            self.assertEqual(bad_add.status_code, 404)
            added = await client.post("/bgm/add", json={"id": "builtin_house_noon"})
            self.assertEqual(added.status_code, 200)
            self.assertIn("builtin_house_noon", [i["id"] for i in added.json()["items"]])
            self.assertEqual(added.json()["hidden_builtins"], 1)

            restored = await client.post("/bgm/restore", json={})
            self.assertEqual(restored.status_code, 200)
            self.assertEqual(restored.json()["hidden_builtins"], 0)
            self.assertEqual(restored.json()["removed_builtins"], [])
            self.assertIn("builtin_house_evening", [i["id"] for i in restored.json()["items"]])

            # Deleting the custom track cleans it from both index and order.
            self.assertTrue((await client.delete(f"/bgm/{cid}")).json()["deleted"])
            final_ids = [i["id"] for i in (await client.get("/bgm/list")).json()["items"]]
            self.assertNotIn(cid, final_ids)

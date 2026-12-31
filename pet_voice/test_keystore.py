import asyncio
import subprocess
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi import HTTPException

from . import chat, keystore


class SecretToolTests(unittest.TestCase):
    def setUp(self):
        self.saved = {}
        self.calls = []
        for p in (patch.object(keystore, "_use_secret_tool", return_value=True),
                  patch.object(keystore.subprocess, "run", side_effect=self.fake_run)):
            p.start()
            self.addCleanup(p.stop)

    def fake_run(self, args, *, input=None, **_):
        self.calls.append(args)
        action, provider = args[1], args[-1]
        if action == "store":
            self.saved[provider] = input
            return subprocess.CompletedProcess(args, 0, "", "")
        found = provider in self.saved
        out = self.saved.get(provider, "") if action == "lookup" else ""
        if action == "clear":
            self.saved.pop(provider, None)
        return subprocess.CompletedProcess(args, 0 if found else 1, out, "")

    def test_round_trip_keeps_key_off_the_command_line(self):
        keystore.save_key("gemini", "secret-123")
        self.assertEqual(keystore.load_key("gemini"), "secret-123")
        self.assertFalse(keystore.has_key("deepseek"))
        keystore.delete_key("gemini")
        self.assertFalse(keystore.has_key("gemini"))
        self.assertFalse(any("secret-123" in part for call in self.calls for part in call))

    def test_deleting_a_missing_key_is_fine(self):
        keystore.delete_key("gemini")

    def test_delete_reports_unavailable_keyring(self):
        failed = subprocess.CompletedProcess([], 1, "", "secret-tool: Could not connect")
        with patch.object(keystore.subprocess, "run", return_value=failed):
            with self.assertRaises(OSError):
                keystore.delete_key("gemini")

    def test_missing_secret_tool(self):
        with patch.object(keystore.subprocess, "run", side_effect=FileNotFoundError):
            self.assertEqual(keystore.load_key("gemini"), "")
            with self.assertRaisesRegex(OSError, "libsecret"):
                keystore.save_key("gemini", "x")


class FileStoreTests(unittest.TestCase):
    def test_parallel_saves_keep_both_keys(self):
        """The Windows key file is shared, and requests now save from worker threads."""
        read = keystore._read_store

        def slow_read():
            data = read()
            time.sleep(0.05)
            return data

        with TemporaryDirectory() as tmp, \
                patch.object(keystore, "STORE_PATH", Path(tmp) / "keys.json"), \
                patch.object(keystore, "_LEGACY_PATH", Path(tmp) / "legacy.json"), \
                patch.object(keystore, "_use_secret_tool", return_value=False), \
                patch.object(keystore, "_protect", side_effect=lambda raw: raw), \
                patch.object(keystore, "_unprotect", side_effect=lambda raw: raw), \
                patch.object(keystore, "_read_store", side_effect=slow_read):
            with ThreadPoolExecutor(2) as pool:
                list(pool.map(keystore.save_key, ("gemini", "deepseek"), ("g", "d")))
            self.assertEqual((keystore.load_key("gemini"), keystore.load_key("deepseek")), ("g", "d"))
            keystore.delete_key("gemini")
            self.assertEqual((keystore.load_key("gemini"), keystore.load_key("deepseek")), ("", "d"))


class KeyRouteTests(unittest.IsolatedAsyncioTestCase):
    async def test_slow_keyring_does_not_block_other_requests(self):
        release = threading.Event()
        self.addCleanup(release.set)
        with patch.object(chat, "has_key", side_effect=lambda _: release.wait(5)):
            request = asyncio.create_task(chat.config())
            await asyncio.sleep(0.05)
            self.assertFalse(request.done())
            release.set()
            self.assertTrue((await request)["saved"]["gemini"])

    async def test_delete_failure_is_reported(self):
        with patch.object(chat, "delete_key", side_effect=OSError):
            with self.assertRaises(HTTPException) as caught:
                await chat.remove_key("gemini")
        self.assertEqual(caught.exception.status_code, 500)


if __name__ == "__main__":
    unittest.main()

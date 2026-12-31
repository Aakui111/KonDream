import subprocess
import unittest
from unittest.mock import patch

from . import keystore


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

    def test_missing_secret_tool(self):
        with patch.object(keystore.subprocess, "run", side_effect=FileNotFoundError):
            self.assertEqual(keystore.load_key("gemini"), "")
            with self.assertRaisesRegex(OSError, "libsecret"):
                keystore.save_key("gemini", "x")


if __name__ == "__main__":
    unittest.main()

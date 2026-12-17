"""GitHub Copilot CLI adapter tests. Run: python -m unittest discover -s tests"""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
sys.path.insert(0, SRC)

from lightthink import hook, hooks_install  # noqa: E402
from lightthink.agents import copilot  # noqa: E402


class CopilotAdapterTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = os.path.join(self._tmp.name, "copilot-home")
        self._env = mock.patch.dict(os.environ, {"COPILOT_HOME": self.home,
                                                 "HOME": self._tmp.name,
                                                 "USERPROFILE": self._tmp.name})
        self._env.start()
        self.hooks = os.path.join(self.home, "hooks")
        self.path = os.path.join(self.hooks, "lightthink.json")

    def tearDown(self):
        self._env.stop()
        self._tmp.cleanup()

    def load(self):
        with open(self.path, encoding="utf-8") as f:
            return json.load(f)

    def test_copilot_home_honoured(self):
        self.assertEqual(copilot.config_path(), self.path)
        copilot.install(python="py")
        self.assertTrue(os.path.isfile(self.path))

    def test_default_path_without_copilot_home(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            del os.environ["COPILOT_HOME"]
            self.assertEqual(copilot.config_path(),
                             os.path.join(self._tmp.name, ".copilot", "hooks", "lightthink.json"))

    def test_install_writes_all_events(self):
        path, backup = copilot.install(python="py")
        self.assertEqual(path, self.path)
        self.assertIsNone(backup)
        data = self.load()
        self.assertEqual(data["version"], 1)
        self.assertEqual(set(data["hooks"]), set(copilot.EVENTS))
        for event, mode in copilot.EVENTS.items():
            (entry,) = data["hooks"][event]
            self.assertEqual(entry["type"], "command")
            self.assertEqual(entry["timeoutSec"], 10)
            self.assertIn(hooks_install.MARKER, entry["bash"])
            self.assertIn("'%s@copilot'" % mode, entry["bash"])
            self.assertEqual(entry["powershell"], "& " + entry["bash"])
        self.assertEqual(copilot.installed_events(), set(copilot.EVENTS))

    def test_install_idempotent(self):
        copilot.install(python="py")
        first = self.load()
        _, backup = copilot.install(python="py")
        self.assertIsNone(backup)  # nothing changed, nothing backed up
        self.assertEqual(self.load(), first)
        _, backup = copilot.install(python="other")  # a change is backed up
        self.assertIsNotNone(backup)
        self.assertEqual(len(self.load()["hooks"]["agentStop"]), 1)

    def test_uninstall_removes_only_our_file(self):
        os.makedirs(self.hooks)
        other = os.path.join(self.hooks, "mine.json")
        with open(other, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "hooks": {"agentStop": [{"type": "command", "bash": "echo hi"}]}}, f)
        copilot.install(python="py")
        path, backup = copilot.uninstall()
        self.assertFalse(os.path.exists(self.path))
        self.assertTrue(os.path.isfile(backup))
        self.assertFalse(backup.endswith(".json"))
        self.assertTrue(os.path.isfile(other))
        self.assertEqual(copilot.installed_events(), set())
        self.assertEqual(copilot.uninstall(), (self.path, None))

    def test_refuses_foreign_file(self):
        os.makedirs(self.hooks)
        foreign = {"version": 1, "hooks": {"agentStop": [{"type": "command", "bash": "echo hi"}]}}
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(foreign, f)
        with self.assertRaises(ValueError):
            copilot.install(python="py")
        self.assertEqual(self.load(), foreign)
        self.assertEqual(copilot.uninstall(), (self.path, None))
        self.assertTrue(os.path.isfile(self.path))
        self.assertEqual(copilot.installed_events(), set())

    def test_refuses_mixed_and_invalid_files(self):
        os.makedirs(self.hooks)
        mixed = copilot.build("py")
        mixed["hooks"]["agentStop"].append({"type": "command", "bash": "echo hi"})
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(mixed, f)
        with self.assertRaises(ValueError):
            copilot.install(python="py")
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{not json")
        with self.assertRaises(ValueError):
            copilot.install(python="py")
        self.assertEqual(copilot.uninstall(), (self.path, None))

    def test_detect(self):
        with mock.patch("shutil.which", return_value=None):
            self.assertFalse(copilot.detect())
            os.makedirs(self.home)
            self.assertTrue(copilot.detect())

    def test_session_key_and_mode(self):
        self.assertEqual(hook.session_key({"sessionId": "x"}, "copilot"), "copilot:x")
        self.assertEqual(hook.split_mode("think@copilot"), ("think", "copilot"))


if __name__ == "__main__":
    unittest.main()

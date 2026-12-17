"""Tests for the Antigravity hook adapter. Only temp dirs are touched: config_path is
patched, and setUp checks it points inside the temp dir before anything is written."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from lightthink import hooks_install  # noqa: E402
from lightthink.agents import antigravity as ag  # noqa: E402


class AntigravityAdapterTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="lightthink-ag-")
        self.path = os.path.join(self.tmp, "config", "hooks.json")
        patcher = mock.patch.object(ag, "config_path", lambda: self.path)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(shutil.rmtree, self.tmp, True)
        real = os.path.realpath(ag.config_path())
        self.assertTrue(real.startswith(os.path.realpath(self.tmp)), real)

    def read(self):
        with open(self.path, encoding="utf-8") as f:
            return json.load(f)

    def write(self, data):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(data, f)

    def test_install_missing_file(self):
        path, backup = ag.install(python=sys.executable)
        self.assertEqual(path, self.path)
        self.assertIsNone(backup)
        data = self.read()
        self.assertEqual(list(data), ["lightthink"])
        group = data["lightthink"]
        self.assertIs(group["enabled"], True)
        self.assertEqual(set(k for k in group if k != "enabled"), set(ag.EVENTS))
        for event, mode in ag.EVENTS.items():
            (entry,) = group[event]
            if event in ag.MATCHER_EVENTS:
                self.assertEqual(entry["matcher"], "")
                (h,) = entry["hooks"]
            else:
                self.assertNotIn("hooks", entry)  # flat entry: the CLI rejects nesting here
                h = entry
            self.assertEqual(h["type"], "command")
            self.assertEqual(h["timeout"], 10)
            self.assertIn(hooks_install.MARKER, h["command"])
            self.assertIn("%s@antigravity" % mode, h["command"])
            if os.name == "nt":
                self.assertTrue(h["command"].startswith("call \""))
        self.assertEqual(ag.installed_events(), set(ag.EVENTS))

    def test_preserves_other_named_hooks(self):
        other = {"my-linter-hook": {"PostToolUse": [{"matcher": "run_command", "hooks": [
            {"type": "command", "command": "node lint.js", "timeout": 5}]}], "enabled": False}}
        self.write(other)
        _, backup = ag.install(python=sys.executable)
        self.assertTrue(backup and os.path.exists(backup))
        data = self.read()
        self.assertEqual(data["my-linter-hook"], other["my-linter-hook"])
        self.assertIn("lightthink", data)

    def test_idempotent(self):
        ag.install(python=sys.executable)
        first = self.read()
        ag.install(python=sys.executable)
        self.assertEqual(self.read(), first)
        self.assertEqual(len(self.read()["lightthink"]["Stop"]), 1)

    def test_uninstall_only_ours(self):
        other = {"keep-me": {"Stop": [{"hooks": [{"type": "command", "command": "echo hi"}]}]}}
        self.write(other)
        ag.install(python=sys.executable)
        path, backup = ag.uninstall()
        self.assertIsNotNone(backup)
        self.assertEqual(self.read(), other)
        self.assertEqual(ag.installed_events(), set())
        # second uninstall: nothing to do, nothing written
        self.assertEqual(ag.uninstall(), (path, None))

    def test_uninstall_missing_file_writes_nothing(self):
        self.assertEqual(ag.uninstall(), (self.path, None))
        self.assertFalse(os.path.exists(self.path))

    def test_installed_events(self):
        self.assertEqual(ag.installed_events(), set())
        self.write({"lightthink": {"Stop": [{"hooks": [{"command": "python lightthink/hook.py x"}]}],
                                   "PostToolUse": [{"hooks": [{"command": "echo not ours"}]}],
                                   "enabled": True},
                    "other": {"PreInvocation": [{"hooks": [{"command": "lightthink/hook.py"}]}]}})
        self.assertEqual(ag.installed_events(), {"Stop"})

    def test_non_object_file_rejected(self):
        self.write([1, 2])
        with self.assertRaises(ValueError):
            ag.install(python=sys.executable)
        self.assertEqual(ag.installed_events(), set())


if __name__ == "__main__":
    unittest.main()

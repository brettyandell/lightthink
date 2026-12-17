"""OpenAI Codex hook adapter tests. Everything runs in temp dirs via CODEX_HOME/HOME overrides."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
sys.path.insert(0, SRC)

from lightthink import hook, hooks_install  # noqa: E402
from lightthink.agents import codex  # noqa: E402

FOREIGN = {"type": "command", "command": "notify-send hi", "timeout": 5}


class CodexAdapterTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name
        self.codex_home = os.path.join(self.root, "codexhome")
        self.fake_home = os.path.join(self.root, "home")
        os.makedirs(self.fake_home)
        env = {"CODEX_HOME": self.codex_home, "HOME": self.fake_home, "USERPROFILE": self.fake_home}
        self._env = mock.patch.dict(os.environ, env)
        self._env.start()
        self.path = os.path.join(self.codex_home, "hooks.json")

    def tearDown(self):
        self._env.stop()
        self._tmp.cleanup()

    def read(self):
        with open(self.path, encoding="utf-8") as f:
            return json.load(f)

    def write(self, data):
        os.makedirs(self.codex_home, exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(data, f)

    def ours(self, data, event):
        return [h for g in data["hooks"].get(event, []) for h in g["hooks"]
                if hooks_install.MARKER in h["command"].replace("\\", "/")]

    def test_contract(self):
        self.assertEqual(codex.NAME, "codex")
        self.assertEqual(codex.LABEL, "OpenAI Codex")
        self.assertEqual(set(codex.EVENTS.values()), {"think", "tick", "done", "notify", "end"})
        self.assertIn("/hooks", codex.NOTE)

    def test_codex_home_honoured(self):
        self.assertEqual(codex.config_path(), self.path)
        with mock.patch.dict(os.environ, {"CODEX_HOME": ""}):
            self.assertEqual(codex.config_path(), os.path.join(self.fake_home, ".codex", "hooks.json"))

    def test_detect(self):
        with mock.patch("shutil.which", return_value=None):
            self.assertFalse(codex.detect())
            os.makedirs(self.codex_home)
            self.assertTrue(codex.detect())
        os.rmdir(self.codex_home)
        with mock.patch("shutil.which", return_value="/usr/bin/codex"):
            self.assertTrue(codex.detect())

    def test_install_missing_file(self):
        path, backup = codex.install(python=sys.executable)
        self.assertEqual(path, self.path)
        self.assertIsNone(backup)
        data = self.read()
        for event, mode in codex.EVENTS.items():
            hooks = self.ours(data, event)
            self.assertEqual(len(hooks), 1, event)
            self.assertEqual(hooks[0]["type"], "command")
            self.assertIn("'%s@codex'" % mode, hooks[0]["command"])
            self.assertEqual(hooks[0]["timeout"], 3 if event in ("SessionEnd", "Interrupt") else 10)
        self.assertEqual(codex.installed_events(), set(codex.EVENTS))

    def test_install_empty_file(self):
        os.makedirs(self.codex_home)
        open(self.path, "w").close()
        path, backup = codex.install(python=sys.executable)
        self.assertIsNotNone(backup)
        self.assertEqual(codex.installed_events(), set(codex.EVENTS))

    def test_reinstall_idempotent(self):
        codex.install(python=sys.executable)
        first = self.read()
        _, backup = codex.install(python=sys.executable)
        self.assertIsNone(backup)  # nothing changed: no write, no backup
        self.assertEqual(self.read(), first)
        for event in codex.EVENTS:
            self.assertEqual(len(self.ours(self.read(), event)), 1)

    def test_keeps_foreign_hooks_and_keys(self):
        self.write({"version": 1, "other": {"a": [1]}, "hooks": {
            "Stop": [{"matcher": "x", "hooks": [FOREIGN]}],
            "PreToolUse": [{"hooks": [FOREIGN]}],
        }})
        codex.install(python=sys.executable)
        data = self.read()
        self.assertEqual(data["version"], 1)
        self.assertEqual(data["other"], {"a": [1]})
        self.assertEqual(data["hooks"]["PreToolUse"], [{"hooks": [FOREIGN]}])
        self.assertIn({"matcher": "x", "hooks": [FOREIGN]}, data["hooks"]["Stop"])
        self.assertEqual(len(self.ours(data, "Stop")), 1)

    def test_uninstall_removes_only_ours(self):
        original = {"version": 1, "hooks": {"Stop": [{"matcher": "x", "hooks": [FOREIGN]}]}}
        self.write(original)
        codex.install(python=sys.executable)
        path, backup = codex.uninstall()
        self.assertIsNotNone(backup)
        self.assertEqual(self.read(), original)
        self.assertEqual(codex.installed_events(), set())
        self.assertEqual(codex.uninstall(), (path, None))

    def test_uninstall_missing_file(self):
        self.assertEqual(codex.uninstall(), (self.path, None))
        self.assertFalse(os.path.exists(self.path))

    def test_refuses_non_object_hooks(self):
        self.write({"hooks": []})
        with self.assertRaises(ValueError):
            codex.install(python=sys.executable)
        with self.assertRaises(ValueError):
            codex.uninstall()
        self.assertEqual(self.read(), {"hooks": []})
        self.assertEqual(codex.installed_events(), set())

    def test_session_key(self):
        self.assertEqual(hook.session_key({"session_id": "x"}, "codex"), "codex:x")
        self.assertEqual(hook.split_mode("think@codex"), ("think", "codex"))


if __name__ == "__main__":
    unittest.main()

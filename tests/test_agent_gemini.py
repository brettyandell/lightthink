"""Gemini CLI adapter: runs against a temporary home folder, never the real one."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
sys.path.insert(0, SRC)

from lightthink import hooks_install  # noqa: E402
from lightthink.agents import gemini  # noqa: E402


class GeminiAdapterTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = self.tmp.name
        env = {"HOME": self.home, "USERPROFILE": self.home}
        self.env = mock.patch.dict(os.environ, env)
        self.env.start()
        self.gdir = os.path.join(self.home, ".gemini")
        self.path = os.path.join(self.gdir, "settings.json")

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def write(self, data):
        os.makedirs(self.gdir, exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as f:
            if isinstance(data, str):
                f.write(data)
            else:
                json.dump(data, f)

    def read(self):
        with open(self.path, encoding="utf-8") as f:
            return json.load(f)

    def ours(self, settings):
        found = []
        for groups in settings.get("hooks", {}).values():
            for g in groups:
                found += [h for h in g.get("hooks", []) if hooks_install.MARKER in h.get("command", "")]
        return found

    def test_contract(self):
        self.assertEqual(gemini.NAME, "gemini")
        self.assertEqual(gemini.LABEL, "Gemini CLI")
        self.assertIn("Antigravity CLI", gemini.NOTE)
        self.assertEqual(gemini.config_path(), self.path)

    def test_install_missing_file(self):
        path, backup = gemini.install(python=sys.executable)
        self.assertEqual(path, self.path)
        self.assertIsNone(backup)
        s = self.read()
        self.assertEqual(set(s["hooks"]), set(gemini.EVENTS))
        for event, mode in gemini.EVENTS.items():
            (group,) = s["hooks"][event]
            self.assertEqual(group["matcher"], "*")
            (h,) = group["hooks"]
            self.assertEqual(h["name"], "lightthink-%s" % mode)
            self.assertEqual(h["type"], "command")
            self.assertEqual(h["timeout"], 10000)  # milliseconds
            self.assertIn("'%s@gemini'" % mode, h["command"])
        self.assertEqual(gemini.installed_events(), set(gemini.EVENTS))

    def test_install_empty_file(self):
        self.write("")
        path, backup = gemini.install(python=sys.executable)
        self.assertTrue(backup and os.path.isfile(backup))
        self.assertEqual(len(self.ours(self.read())), 5)

    def test_preserves_other_keys_and_foreign_hooks(self):
        foreign = {"type": "command", "command": "echo hi", "timeout": 500}
        self.write({
            "theme": "Dracula",
            "mcpServers": {"x": {"command": "y"}},
            "hooks": {
                "BeforeAgent": [{"matcher": "*", "hooks": [foreign]}],
                "BeforeTool": [{"matcher": "run_shell", "hooks": [foreign]}],
            },
        })
        cfg = os.path.join(self.gdir, "config")
        os.makedirs(cfg)
        with open(os.path.join(cfg, "mcp_config.json"), "w") as f:
            f.write("{}")
        gemini.install(python=sys.executable)
        s = self.read()
        self.assertEqual(s["theme"], "Dracula")
        self.assertEqual(s["mcpServers"], {"x": {"command": "y"}})
        self.assertEqual(s["hooks"]["BeforeTool"], [{"matcher": "run_shell", "hooks": [foreign]}])
        self.assertEqual(s["hooks"]["BeforeAgent"][0], {"matcher": "*", "hooks": [foreign]})
        self.assertEqual(len(s["hooks"]["BeforeAgent"]), 2)
        self.assertEqual(os.listdir(cfg), ["mcp_config.json"])

        gemini.uninstall()
        s = self.read()
        self.assertEqual(self.ours(s), [])
        self.assertEqual(s["theme"], "Dracula")
        self.assertEqual(s["hooks"], {
            "BeforeAgent": [{"matcher": "*", "hooks": [foreign]}],
            "BeforeTool": [{"matcher": "run_shell", "hooks": [foreign]}],
        })
        self.assertEqual(gemini.installed_events(), set())

    def test_idempotent(self):
        self.write({"general": {"vimMode": True}})
        gemini.install(python=sys.executable)
        first = self.read()
        gemini.install(python=sys.executable)
        self.assertEqual(self.read(), first)
        self.assertEqual(len(self.ours(first)), 5)

    def test_uninstall_removes_empty_hooks_key(self):
        self.write({"theme": "x"})
        gemini.install(python=sys.executable)
        path, backup = gemini.uninstall()
        self.assertIsNotNone(backup)
        self.assertEqual(self.read(), {"theme": "x"})
        self.assertEqual(gemini.uninstall(), (self.path, None))

    def test_uninstall_missing_file(self):
        self.assertEqual(gemini.uninstall(), (self.path, None))
        self.assertFalse(os.path.exists(self.path))
        self.assertEqual(gemini.installed_events(), set())

    def test_not_an_object(self):
        self.write("[1, 2]")
        with self.assertRaises(ValueError):
            gemini.install(python=sys.executable)
        self.assertEqual(gemini.installed_events(), set())

    def test_detect(self):
        with mock.patch("shutil.which", return_value=None):
            self.assertFalse(gemini.detect())
            self.write({})
            self.assertTrue(gemini.detect())
        os.remove(self.path)
        with mock.patch("shutil.which", return_value="/usr/bin/gemini"):
            self.assertTrue(gemini.detect())


if __name__ == "__main__":
    unittest.main()

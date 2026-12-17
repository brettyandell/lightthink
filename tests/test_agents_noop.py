"""Cross-adapter checks: a repeated install changes nothing and makes no backup, and
lists that lightthink never touched (even empty ones) are left in place."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from lightthink import agents, hook  # noqa: E402


class AgentsNoopTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        home = self.tmp.name
        env = {"HOME": home, "USERPROFILE": home, "CODEX_HOME": os.path.join(home, ".codex"),
               "COPILOT_HOME": os.path.join(home, ".copilot")}
        self.env = mock.patch.dict(os.environ, env)
        self.env.start()
        self.user = mock.patch("os.path.expanduser", lambda p: p.replace("~", home, 1))
        self.user.start()

    def tearDown(self):
        self.user.stop()
        self.env.stop()
        self.tmp.cleanup()

    def test_paths_are_in_temp(self):
        for mod in agents.all_adapters():
            self.assertTrue(os.path.abspath(mod.config_path()).startswith(os.path.abspath(self.tmp.name)),
                            mod.NAME)

    def test_second_install_makes_no_backup(self):
        for mod in agents.all_adapters():
            with self.subTest(agent=mod.NAME):
                mod.install(python=sys.executable)
                with open(mod.config_path(), encoding="utf-8") as f:
                    first = f.read()
                _, backup = mod.install(python=sys.executable)
                self.assertIsNone(backup)
                with open(mod.config_path(), encoding="utf-8") as f:
                    self.assertEqual(f.read(), first)

    def test_untouched_empty_list_survives(self):
        for name in ("codex", "gemini"):
            mod = agents.load(name)
            with self.subTest(agent=name):
                path = mod.config_path()
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w", encoding="utf-8") as f:
                    json.dump({"hooks": {"Disabled": []}, "other": 1}, f)
                mod.install(python=sys.executable)
                mod.uninstall()
                with open(path, encoding="utf-8") as f:
                    data = json.load(f)
                self.assertEqual(data.get("hooks"), {"Disabled": []})
                self.assertEqual(data.get("other"), 1)

    def test_session_key_ignores_bool(self):
        self.assertIsNone(hook.session_key({"session_id": True}, "codex"))


class ClaudeDesktopFallbackTest(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_falls_back_to_single_package_folder(self):
        from lightthink import config
        with tempfile.TemporaryDirectory() as tmp:
            roaming = os.path.join(tmp, "Roaming")
            pkg = os.path.join(tmp, "Local", "Packages", "Claude_abc", "LocalCache", "Roaming", "lightthink")
            os.makedirs(pkg)
            open(os.path.join(pkg, "config.json"), "w").close()
            env = {"APPDATA": roaming, "LOCALAPPDATA": os.path.join(tmp, "Local")}
            with mock.patch.dict(os.environ, env):
                os.environ.pop("LIGHTTHINK_HOME", None)
                self.assertEqual(config.config_dir(), pkg)
                os.makedirs(os.path.join(roaming, "lightthink"))
                open(os.path.join(roaming, "lightthink", "config.json"), "w").close()
                self.assertEqual(config.config_dir(), os.path.join(roaming, "lightthink"))


if __name__ == "__main__":
    unittest.main()

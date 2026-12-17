"""Cursor hook adapter tests. Everything runs in a temp dir via HOME/USERPROFILE overrides."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
sys.path.insert(0, SRC)

from lightthink import hook, hooks_install  # noqa: E402
from lightthink.agents import cursor  # noqa: E402

FOREIGN = {"command": "./hooks/format.sh", "timeout": 5}


class CursorAdapterTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = os.path.join(self._tmp.name, "home")
        os.makedirs(self.home)
        self._env = mock.patch.dict(os.environ, {"HOME": self.home, "USERPROFILE": self.home,
                                                 "PATH": ""})
        self._env.start()
        self.path = os.path.join(self.home, ".cursor", "hooks.json")

    def tearDown(self):
        self._env.stop()
        self._tmp.cleanup()

    def read(self):
        with open(self.path, encoding="utf-8") as f:
            return json.load(f)

    def write(self, data_or_text):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(data_or_text if isinstance(data_or_text, str) else json.dumps(data_or_text))

    def ours(self, entries):
        return [h for h in entries if hooks_install.MARKER in h["command"].replace("\\", "/")]

    def test_config_path_under_fake_home(self):
        self.assertEqual(os.path.normcase(cursor.config_path()), os.path.normcase(self.path))

    def test_detect(self):
        self.assertFalse(cursor.detect())
        os.makedirs(os.path.join(self.home, ".cursor"))
        self.assertTrue(cursor.detect())

    def test_install_missing_file(self):
        path, backup = cursor.install(python="/usr/bin/python3")
        self.assertIsNone(backup)
        data = self.read()
        self.assertEqual(data["version"], 1)
        self.assertEqual(set(data["hooks"]), set(cursor.EVENTS))
        for event, mode in cursor.EVENTS.items():
            entries = data["hooks"][event]
            self.assertEqual(len(entries), 1)
            self.assertIn("%s@cursor" % mode, entries[0]["command"])
            self.assertNotIn("matcher", entries[0])

    def test_install_empty_file(self):
        self.write("")
        path, backup = cursor.install(python="/usr/bin/python3")
        self.assertIsNotNone(backup)
        self.assertEqual(set(self.read()["hooks"]), set(cursor.EVENTS))

    def test_preserves_foreign_hooks_and_keys(self):
        self.write({"version": 1, "extra": {"a": 1},
                    "hooks": {"afterFileEdit": [FOREIGN], "beforeReadFile": [FOREIGN]}})
        cursor.install(python="/usr/bin/python3")
        data = self.read()
        self.assertEqual(data["extra"], {"a": 1})
        self.assertEqual(data["hooks"]["beforeReadFile"], [FOREIGN])
        self.assertEqual(data["hooks"]["afterFileEdit"][0], FOREIGN)
        self.assertEqual(len(data["hooks"]["afterFileEdit"]), 2)

    def test_idempotent(self):
        self.write({"version": 1, "hooks": {"stop": [FOREIGN]}})
        cursor.install(python="/usr/bin/python3")
        first = self.read()
        cursor.install(python="/usr/bin/python3")
        self.assertEqual(self.read(), first)
        for event in cursor.EVENTS:
            self.assertEqual(len(self.ours(first["hooks"][event])), 1)

    def test_uninstall_only_ours(self):
        original = {"version": 1, "hooks": {"stop": [FOREIGN], "beforeReadFile": [FOREIGN]}}
        self.write(original)
        cursor.install(python="/usr/bin/python3")
        path, backup = cursor.uninstall()
        self.assertIsNotNone(backup)
        self.assertEqual(self.read(), original)
        # Nothing of ours left: no rewrite, no backup.
        self.assertEqual(cursor.uninstall(), (path, None))

    def test_uninstall_missing_file(self):
        path, backup = cursor.uninstall()
        self.assertIsNone(backup)
        self.assertFalse(os.path.exists(self.path))

    def test_installed_events(self):
        self.assertEqual(cursor.installed_events(), set())
        self.write({"version": 1, "hooks": {"stop": [FOREIGN]}})
        self.assertEqual(cursor.installed_events(), set())
        cursor.install(python="/usr/bin/python3")
        self.assertEqual(cursor.installed_events(), set(cursor.EVENTS))
        cursor.uninstall()
        self.assertEqual(cursor.installed_events(), set())

    def test_bad_hooks_shape_raises(self):
        self.write({"version": 1, "hooks": []})
        with self.assertRaises(ValueError):
            cursor.install(python="/usr/bin/python3")

    def test_session_key_reads_conversation_id(self):
        key = hook.session_key({"conversation_id": "abc", "generation_id": "g1"}, agent="cursor")
        self.assertIn("abc", key)


if __name__ == "__main__":
    unittest.main()

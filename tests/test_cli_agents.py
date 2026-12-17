"""CLI multi-agent wiring (--agent, status, `agents`), with fake adapter modules.
Run: python -m unittest discover -s tests"""
import contextlib
import io
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
sys.path.insert(0, SRC)

from lightthink import cli, hooks_install  # noqa: E402


def fake_adapter(name, calls, detected=False, fail=None, events=()):
    """A module following the adapter contract that records its calls instead of writing."""
    mod = types.ModuleType("lightthink.agents." + name)
    path = os.path.join("fake", name, "hooks.json")
    mod.NAME, mod.LABEL, mod.EVENTS = name, "Fake " + name, {"Start": "think"}
    mod.config_path = lambda: path
    mod.detect = lambda: detected

    def install(python=None):
        calls.append((name, "install", python))
        if fail == "install":
            raise ValueError("boom")
        return path, path + ".bak"

    def uninstall():
        calls.append((name, "uninstall", None))
        if fail == "uninstall":
            raise ValueError("boom")
        return path, None

    def installed_events():
        if fail == "status":
            raise RuntimeError("broken")
        return set(events)

    mod.install, mod.uninstall, mod.installed_events = install, uninstall, installed_events
    return mod


class AgentCliTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = self._tmp.name
        self.claude_dir = os.path.join(self.home, ".claude")
        self.env = mock.patch.dict(os.environ, {
            "HOME": self.home, "USERPROFILE": self.home, "CLAUDE_CONFIG_DIR": self.claude_dir,
            "LIGHTTHINK_HOME": os.path.join(self.home, "lt")})
        self.env.start()
        self.calls = []
        # Fake adapters shadow the real ones (which may or may not exist yet).
        self.mods = mock.patch.dict(sys.modules, {
            "lightthink.agents.codex": fake_adapter("codex", self.calls, detected=True, events=("Stop", "Start")),
            "lightthink.agents.copilot": fake_adapter("copilot", self.calls),
            "lightthink.agents.gemini": fake_adapter("gemini", self.calls, fail="install"),
            "lightthink.agents.cursor": fake_adapter("cursor", self.calls, detected=True, fail="status"),
            "lightthink.agents.antigravity": fake_adapter("antigravity", self.calls),
        })
        self.mods.start()

    def tearDown(self):
        self.mods.stop()
        self.env.stop()
        self._tmp.cleanup()

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = cli.main(list(argv))
        return rc, out.getvalue(), err.getvalue()

    def claude_installed(self):
        return hooks_install.is_installed(hooks_install.load())

    def test_default_is_claude_only_with_skill(self):
        rc, out, _ = self.run_cli("install", "--python", "py")
        self.assertEqual(rc, 0)
        self.assertEqual(self.calls, [])
        self.assertEqual(set(self.claude_installed()), set(hooks_install.EVENTS))
        self.assertTrue(os.path.exists(os.path.join(self.claude_dir, "skills", "lightthink", "SKILL.md")))
        self.assertIn("Start a new Claude Code session", out)
        self.assertNotIn("other tools", out)
        rc, out, _ = self.run_cli("uninstall")
        self.assertEqual(rc, 0)
        self.assertEqual(self.calls, [])
        self.assertFalse(self.claude_installed())

    def test_single_adapter_leaves_claude_alone(self):
        rc, out, _ = self.run_cli("install", "--agent", "codex", "--python", "py")
        self.assertEqual(rc, 0)
        self.assertEqual(self.calls, [("codex", "install", "py")])
        self.assertFalse(os.path.exists(hooks_install.settings_path()))
        self.assertFalse(os.path.exists(os.path.join(self.claude_dir, "skills")))
        self.assertIn("codex hooks installed in %s (backup %s.bak)"
                      % (os.path.join("fake", "codex", "hooks.json"), os.path.join("fake", "codex", "hooks.json")), out)
        self.assertNotIn("Claude Code session", out)

    def test_repeat_and_comma_lists_dedupe_in_fixed_order(self):
        rc, out, _ = self.run_cli("install", "--agent", "antigravity,codex", "--agent", "codex", "--agent", "claude",
                                  "--no-skills")
        self.assertEqual(rc, 0)
        self.assertEqual([c[0] for c in self.calls], ["codex", "antigravity"])
        self.assertTrue(self.claude_installed())
        self.assertFalse(os.path.exists(os.path.join(self.claude_dir, "skills")))  # --no-skills honoured

    def test_all_continues_past_a_failure_and_exits_1(self):
        rc, out, err = self.run_cli("install", "--agent", "all")
        self.assertEqual(rc, 1)
        self.assertEqual([c[0] for c in self.calls], ["codex", "copilot", "gemini", "cursor", "antigravity"])
        self.assertIn("gemini install failed: ValueError: boom", err)
        self.assertIn("antigravity hooks installed", out)
        self.assertTrue(self.claude_installed())

    def test_detected_is_claude_plus_detected_adapters(self):
        rc, out, _ = self.run_cli("install", "--agent", "detected", "--no-skills")
        self.assertEqual(rc, 0)
        self.assertEqual([c[0] for c in self.calls], ["codex", "cursor"])
        self.assertTrue(self.claude_installed())

    def test_detected_skips_adapter_that_cannot_load(self):
        sys.modules["lightthink.agents.codex"] = None  # import of it now raises ImportError
        rc, _, _ = self.run_cli("install", "--agent", "detected", "--no-skills")
        self.assertEqual(rc, 0)
        self.assertEqual([c[0] for c in self.calls], ["cursor"])

    def test_unknown_agent_is_an_error_and_changes_nothing(self):
        rc, _, err = self.run_cli("install", "--agent", "codex,vim")
        self.assertEqual(rc, 1)
        self.assertIn("unknown agent 'vim'", err)
        self.assertEqual(self.calls, [])
        self.assertFalse(os.path.exists(hooks_install.settings_path()))

    def test_uninstall_adapters(self):
        hooks_install.install(None, "py")
        rc, out, _ = self.run_cli("uninstall", "--agent", "codex,copilot")
        self.assertEqual(rc, 0)
        self.assertEqual(self.calls, [("codex", "uninstall", None), ("copilot", "uninstall", None)])
        self.assertIn("no codex hooks of ours in", out)
        self.assertTrue(self.claude_installed())  # claude not selected, so untouched

    def test_uninstall_failure_exits_1(self):
        sys.modules["lightthink.agents.copilot"] = fake_adapter("copilot", self.calls, fail="uninstall")
        rc, _, err = self.run_cli("uninstall", "--agent", "all")
        self.assertEqual(rc, 1)
        self.assertIn("copilot uninstall failed", err)
        self.assertEqual(len(self.calls), 5)

    def test_status_lists_adapters_and_survives_broken_ones(self):
        sys.modules["lightthink.agents.gemini"] = None
        rc, out, _ = self.run_cli("status")
        self.assertEqual(rc, 0)
        self.assertIn("agents:   codex hooks: Start, Stop", out)
        self.assertIn("agents:   copilot not installed", out)
        self.assertIn("agents:   cursor unavailable (RuntimeError: broken)", out)
        self.assertIn("agents:   gemini unavailable (", out)

    def test_agents_command(self):
        sys.modules["lightthink.agents.antigravity"] = None
        rc, out, _ = self.run_cli("agents")
        self.assertEqual(rc, 0)
        lines = out.splitlines()
        self.assertEqual(lines[0].split(), ["NAME", "LABEL", "DETECTED", "CONFIG"])
        self.assertEqual(lines[1].split()[0], "claude")
        codex = [l for l in lines if l.startswith("codex")][0]
        self.assertIn("Fake codex", codex)
        self.assertIn("yes", codex)
        self.assertIn(os.path.join("fake", "codex", "hooks.json"), codex)
        self.assertIn("no", [l for l in lines if l.startswith("copilot")][0].split())
        self.assertIn("unavailable", [l for l in lines if l.startswith("antigravity")][0])


if __name__ == "__main__":
    unittest.main()

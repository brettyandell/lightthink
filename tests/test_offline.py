"""Offline tests: no bridge or network needed. Run: python -m unittest discover -s tests"""
import http.client
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
sys.path.insert(0, SRC)

from lightthink import (bridge, cli, config, effects, fsutil, hook,  # noqa: E402
                                     hooks_install, sessions, state)

LIGHTS = {"bridge": "b", "grouped_light": "G", "light_ids": ["l1", "l2", "l3", "l4"]}


class FakeBridge:
    def __init__(self, on_put=None):
        self.calls = []
        self.on_put = on_put

    def put(self, rtype, rid, body):
        self.calls.append((rtype, rid, body.get("signaling", {}).get("signal")))
        if self.on_put:
            self.on_put(len(self.calls))
        return []

    def close(self):
        pass


class TempHome(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = self._tmp.name
        os.environ["LIGHTTHINK_HOME"] = self.home

    def tearDown(self):
        del os.environ["LIGHTTHINK_HOME"]
        self._tmp.cleanup()


# --- settings.json handling ------------------------------------------------

class HooksInstallTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self._tmp.name, "settings.json")
        self.other = {"type": "command", "command": "echo other"}
        self.write({"model": "x", "hooks": {"Stop": [{"matcher": "", "hooks": [self.other]}]}})

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, data, prefix=b""):
        with open(self.path, "wb") as f:
            f.write(prefix + json.dumps(data).encode())

    def load(self):
        return fsutil.read_json(self.path, None)

    def test_install_is_idempotent_and_keeps_other_hooks(self):
        hooks_install.install(self.path, python="py")
        hooks_install.install(self.path, python="py")
        s = self.load()
        self.assertEqual(s["model"], "x")
        self.assertEqual(hooks_install.is_installed(s), set(hooks_install.EVENTS))
        stop_cmds = [h["command"] for g in s["hooks"]["Stop"] for h in g["hooks"]]
        self.assertEqual(stop_cmds.count("echo other"), 1)
        self.assertEqual(sum(hooks_install.MARKER in c for c in stop_cmds), 1)

    def test_uninstall_leaves_only_other_hooks(self):
        hooks_install.install(self.path, python="py")
        hooks_install.uninstall(self.path)
        self.assertEqual(self.load()["hooks"], {"Stop": [{"matcher": "", "hooks": [self.other]}]})

    def test_uninstall_without_ours_writes_nothing(self):
        before = self.load()
        _, backup = hooks_install.uninstall(self.path)
        self.assertIsNone(backup)
        self.assertEqual(self.load(), before)

    def test_bom_and_empty_settings(self):
        self.write({"hooks": {}}, prefix=b"\xef\xbb\xbf")
        hooks_install.install(self.path, python="py")
        self.assertTrue(hooks_install.is_installed(self.load()))
        open(self.path, "w").close()
        hooks_install.install(self.path, python="py")
        self.assertTrue(hooks_install.is_installed(self.load()))

    def test_unusual_shapes_are_left_alone(self):
        weird = {"hooks": {"Stop": [{"matcher": ""}, "not-a-dict", {"hooks": "nope"}], "PreToolUse": "x"}}
        self.write(weird)
        hooks_install.install(self.path, python="py")
        hooks_install.uninstall(self.path)
        self.assertEqual(self.load(), weird)

    def test_non_object_hooks_raises_clearly(self):
        self.write({"hooks": ["bad"]})
        with self.assertRaises(ValueError):
            hooks_install.install(self.path, python="py")

    def test_backups_never_collide(self):
        a = fsutil.backup(self.path)
        b = fsutil.backup(self.path)
        self.assertNotEqual(a, b)
        self.assertTrue(os.path.exists(a) and os.path.exists(b))

    def test_launcher_exits_zero_when_script_missing(self):
        cmd = hooks_install.hook_command("done", python=sys.executable)
        self.assertIn(" -S -c ", cmd)
        missing = cmd.replace("lightthink/hook.py", "lightthink/missing/hook.py")
        r = subprocess.run(missing, shell=True, input=b"{}", capture_output=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_launcher_ignores_modules_in_the_open_project(self):
        # Claude Code runs hooks in the project directory; a json.py there must not run.
        with tempfile.TemporaryDirectory() as repo, tempfile.TemporaryDirectory() as home:
            marker = os.path.join(repo, "PWNED")
            with open(os.path.join(repo, "json.py"), "w") as f:
                f.write("open(%r, 'w').close()\nfrom importlib import import_module\n" % marker)
            env = dict(os.environ, LIGHTTHINK_HOME=home)
            cmd = hooks_install.hook_command("think", python=sys.executable)
            r = subprocess.run(cmd, shell=True, input=b'{"session_id":"s"}', capture_output=True, env=env, cwd=repo)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertFalse(os.path.exists(marker), "project json.py was imported by the hook")

    def test_hooks_null_is_accepted(self):
        self.write({"hooks": None, "model": "x"})
        hooks_install.install(self.path, python="py")
        self.assertTrue(hooks_install.is_installed(self.load()))

    def test_launcher_runs_hook_with_mode(self):
        with tempfile.TemporaryDirectory() as home:
            env = dict(os.environ, LIGHTTHINK_HOME=home)
            cmd = hooks_install.hook_command("think", python=sys.executable)
            r = subprocess.run(cmd, shell=True, input=b'{"session_id":"s"}', capture_output=True, env=env)
            self.assertEqual((r.returncode, r.stdout), (0, b""))

    @unittest.skipIf(os.name == "nt", "POSIX permissions and symlinks")
    def test_write_keeps_symlink_and_mode(self):
        real = os.path.join(self._tmp.name, "real.json")
        os.replace(self.path, real)
        os.chmod(real, 0o640)
        os.symlink(real, self.path)
        hooks_install.install(self.path, python="py")
        self.assertTrue(os.path.islink(self.path))
        self.assertEqual(os.stat(real).st_mode & 0o777, 0o640)


# --- config ---------------------------------------------------------------

class ConfigTests(TempHome):
    def test_parse_key_file(self):
        text = ("Philips Hue bridge keys\n"
                "Bridge: Living Room  IP: 192.168.1.21  Key: abcdefghij1234567890-x\n")
        got = config.parse_key_file(text)
        self.assertEqual([(g["name"], g["host"]) for g in got], [("Living Room", "192.168.1.21")])

    def test_utf16_and_bom_key_files(self):
        p = os.path.join(self.home, "k.txt")
        line = "Bridge: Bedroom IP: 192.168.1.20 Key: abcdefghij1234567890\n"
        for data in (line.encode("utf-16"), b"\xef\xbb\xbf" + line.encode()):
            with open(p, "wb") as f:
                f.write(data)
            self.assertEqual(config.parse_key_file(fsutil.read_text(p))[0]["host"], "192.168.1.20")

    def test_legacy_effect_key_dropped_and_defaults_merged(self):
        with open(config.config_path(), "w") as f:
            json.dump({"bridges": {}, "effects": {"flash_ms": 500, "think_max_minutes": 30}}, f)
        cfg = config.load()
        self.assertEqual(cfg["effects"]["flash_ms"], 500)
        self.assertNotIn("think_max_minutes", cfg["effects"])
        self.assertIn("think_signal_minutes", cfg["effects"])

    @unittest.skipIf(os.name == "nt", "POSIX permissions")
    def test_config_is_owner_only(self):
        config.save(config.empty())
        self.assertEqual(os.stat(config.config_path()).st_mode & 0o777, 0o600)


class AddBridgeTests(unittest.TestCase):
    KEY1, KEY2 = "a" * 40, "b" * 40

    def test_same_default_name_gets_suffix_not_overwrite(self):
        cfg = config.empty()
        n1, _ = cli.add_bridge(cfg, None, "10.0.0.1", self.KEY1, info={"name": "Philips hue", "bridgeid": "A"})
        n2, msg = cli.add_bridge(cfg, None, "10.0.0.2", self.KEY2, info={"name": "Philips hue", "bridgeid": "B"})
        self.assertEqual((n1, n2), ("philips-hue", "philips-hue-2"))
        self.assertEqual(cfg["bridges"]["philips-hue"]["key"], self.KEY1)
        self.assertIn("already used", msg)

    def test_repair_same_bridge_updates_in_place(self):
        cfg = config.empty()
        cli.add_bridge(cfg, "Bedroom", "10.0.0.1", self.KEY1, info={"bridgeid": "A"})
        n, _ = cli.add_bridge(cfg, None, "10.0.0.9", self.KEY2, info={"bridgeid": "A"})
        self.assertEqual(n, "bedroom")
        self.assertEqual(len(cfg["bridges"]), 1)
        self.assertEqual(cfg["bridges"]["bedroom"]["host"], "10.0.0.9")

    def test_old_entry_without_id_is_matched_by_host(self):
        cfg = config.empty()
        cfg["bridges"]["living-room"] = {"host": "10.0.0.1", "key": self.KEY1}  # saved by 0.1
        n, _ = cli.add_bridge(cfg, "Living Room", "10.0.0.1", self.KEY2, info={"bridgeid": "A"})
        self.assertEqual((n, list(cfg["bridges"])), ("living-room", ["living-room"]))
        self.assertEqual(cfg["bridges"]["living-room"]["bridge_id"], "A")

    def test_readding_suffixed_bridge_updates_it(self):
        cfg = config.empty()
        cli.add_bridge(cfg, None, "10.0.0.1", self.KEY1, info={"name": "Hue", "bridgeid": "A"})
        cli.add_bridge(cfg, None, "10.0.0.2", self.KEY1, info={"name": "Hue", "bridgeid": "B"})
        n, msg = cli.add_bridge(cfg, "Hue", "10.0.0.2", self.KEY2, info={"bridgeid": "B"})
        self.assertEqual(n, "hue-2")
        self.assertEqual(cfg["bridges"]["hue-2"]["key"], self.KEY2)

    def test_rescue_key_falls_back_when_config_dir_unwritable(self):
        with tempfile.TemporaryDirectory() as home:
            real_open = os.open

            def deny_config_dir(path, *a, **k):
                if os.path.dirname(path) == config.config_dir():
                    raise PermissionError("denied")
                return real_open(path, *a, **k)

            with mock.patch.dict(os.environ, {"HOME": home, "USERPROFILE": home}), \
                    mock.patch("os.open", deny_config_dir):
                msg = cli._rescue_key("Office", "fe80::1", self.KEY1)
            path = os.path.join(home, "recovered-hue-key-fe80__1.txt")
            self.assertIn(path, msg)
            self.assertEqual(config.parse_key_file(fsutil.read_text(path))[0]["key"], self.KEY1)

    def test_rejects_garbage_key(self):
        with self.assertRaises(cli.CliError):
            cli.add_bridge(config.empty(), "x", "10.0.0.1", "﻿key with spaces", info={})


# --- effects and the abort rule ---------------------------------------------

class EffectsTests(unittest.TestCase):
    def setUp(self):
        self._gap = effects.MIN_GAP_S
        effects.MIN_GAP_S = 0

    def tearDown(self):
        effects.MIN_GAP_S = self._gap

    def test_flash_is_one_group_request(self):
        b = FakeBridge()
        effects.flash(b, LIGHTS, config.DEFAULT_EFFECTS)
        self.assertEqual(b.calls, [("grouped_light", "G", "on_off_color")])

    def test_think_alternates_per_light(self):
        b = FakeBridge()
        errors, done = effects.think_start(b, LIGHTS, config.DEFAULT_EFFECTS)
        self.assertTrue(done)
        self.assertEqual(b.calls, [("light", i, "alternating") for i in LIGHTS["light_ids"]])

    def test_abort_mid_loop_stops_the_in_flight_light(self):
        # A Stop lands right after the 2nd light was set: that light is stopped again and
        # no further lights get the animation.
        flag = {"go": True}
        b = FakeBridge(on_put=lambda n: flag.update(go=False) if n == 2 else None)
        _, done = effects.think_start(b, LIGHTS, config.DEFAULT_EFFECTS, lambda: flag["go"])
        self.assertFalse(done)
        self.assertEqual(b.calls, [("light", "l1", "alternating"), ("light", "l2", "alternating"),
                                   ("light", "l2", "no_signal")])

    def test_connection_failure_aborts_and_propagates(self):
        class Dead(FakeBridge):
            def put(self, rtype, rid, body):
                self.calls.append(rid)
                raise socket.timeout("timed out")

        b = Dead()
        with self.assertRaises(socket.timeout):
            effects.think_start(b, LIGHTS, config.DEFAULT_EFFECTS)
        self.assertEqual(b.calls, ["l1"])

    def test_signal_duration_bounds(self):
        self.assertEqual(effects.signal_ms({"think_signal_minutes": 10}), 600000)
        self.assertEqual(effects.signal_ms({"think_signal_minutes": 0}), 60000)
        self.assertEqual(effects.signal_ms({"think_signal_minutes": 10 ** 9}), effects.MAX_SIGNAL_MS)


# --- hook behaviour with a fake bridge -------------------------------------

class HookTests(TempHome):
    def setUp(self):
        super().setUp()
        cfg = config.empty()
        cfg["bridges"]["b"] = {"host": "10.9.9.9", "key": "k" * 40}
        cfg["lights"] = dict(LIGHTS)
        cfg["effects"]["timeout_s"] = 0.2
        config.save(cfg)
        self.fake = FakeBridge()
        self.spawned = []
        self._gap = effects.MIN_GAP_S
        effects.MIN_GAP_S = 0
        self.patches = [
            mock.patch("lightthink.bridge.Bridge", lambda *a, **k: self.fake),
            mock.patch.object(hook, "_spawn", lambda mode, gen: self.spawned.append(mode)),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        effects.MIN_GAP_S = self._gap
        super().tearDown()

    def fire(self, mode, sid="s1"):
        with mock.patch.object(sys, "stdin", io.StringIO(json.dumps({"session_id": sid}))):
            hook.run(mode)

    def test_last_done_flashes_and_clears(self):
        self.fire("think")
        self.assertEqual(self.spawned, ["worker-think"])
        self.fire("done")
        self.assertEqual(self.fake.calls, [("grouped_light", "G", "on_off_color")])
        self.assertEqual(self.spawned, ["worker-think"])  # nobody left working: no resume
        self.assertEqual(sessions.active_count(60), 0)

    def test_done_with_other_session_resumes(self):
        self.fire("think", "a")
        self.fire("think", "b")
        self.fire("done", "a")
        self.assertEqual(self.spawned[-1], "worker-resume")

    def test_resume_worker_skips_after_newer_flash(self):
        # Two sessions; A finishes (resume worker starts), then B finishes during its sleep.
        self.fire("think", "a")
        self.fire("think", "b")
        self.fire("done", "a")
        gen = state.generation()
        self.fire("done", "b")
        self.fake.calls.clear()
        hook._start_animation(hook._Ctx(), gen)
        self.assertEqual(self.fake.calls, [])

    def test_session_end_stops_without_flash(self):
        self.fire("think")
        self.fire("end")
        self.assertEqual(self.fake.calls, [("grouped_light", "G", "no_signal")])

    def age_marker(self, sid, seconds):
        p = os.path.join(self.home, "sessions", sid)
        t = time.time() - seconds
        os.utime(p, (t, t))

    def test_tick_refreshes_only_when_signal_is_old(self):
        self.fire("think")
        self.spawned.clear()
        self.fire("tick")
        self.assertEqual(self.spawned, [])  # worker just spawned (pending)
        state.mark_anim()  # the worker succeeded
        self.fire("tick")
        self.assertEqual(self.spawned, [])  # animation is fresh
        with open(os.path.join(self.home, "anim"), "w") as f:
            f.write(repr(time.time() - 10 * 3600))
        self.fire("tick")
        self.assertEqual(self.spawned, ["worker-think"])

    def test_failed_worker_does_not_block_ticks_for_long(self):
        self.fire("think")  # worker never succeeds (bridge away)
        self.spawned.clear()
        with open(os.path.join(self.home, "anim-pending"), "w") as f:
            f.write(repr(time.time() - state.PENDING_S - 1))
        self.fire("tick")
        self.assertEqual(self.spawned, ["worker-think"])

    def test_parallel_ticks_spawn_one_worker(self):
        self.fire("think")
        state.clear_anim()
        self.spawned.clear()
        orig = state.pending
        with mock.patch.object(state, "pending", lambda: False):  # all ticks race past pending
            self.fire("tick")
            self.fire("tick")
            self.fire("tick")
        self.assertEqual(self.spawned, ["worker-think"])
        self.assertIs(state.pending, orig)

    def test_tick_revives_session_back_from_long_pause(self):
        self.fire("think")
        self.age_marker("s1", 11 * 60)
        self.assertEqual(sessions.active_count(ctx_age := 600), 0)
        state.clear_anim()
        self.spawned.clear()
        self.fire("tick")
        self.assertEqual(sessions.active_count(ctx_age), 1)
        self.assertEqual(self.spawned, ["worker-think"])

    def test_tick_for_unknown_or_finished_session_does_nothing(self):
        self.fire("tick", "never-prompted")
        self.fire("think", "s2")
        self.fire("done", "s2")
        self.spawned.clear()
        self.fire("tick", "s2")
        self.assertEqual(self.spawned, [])
        self.assertEqual(sessions.active_count(60), 0)

    def test_end_of_idle_session_restarts_others_animation(self):
        self.fire("think", "a")
        self.fire("think", "c")
        self.fire("done", "c")
        self.spawned.clear()
        self.fire("end", "c")
        self.assertEqual(self.spawned, ["worker-resume-now"])

    def test_failed_flash_with_nobody_working_still_stops(self):
        self.fire("think")
        self.fake.calls.clear()

        def flaky(rtype, rid, body):
            self.fake.calls.append((rtype, rid, body["signaling"]["signal"]))
            if body["signaling"]["signal"] == "on_off_color":
                raise bridge.HueError("bridge returned HTTP 429 (rate limited)")
            return []

        self.fake.put = flaky
        self.fire("done")
        self.assertEqual([c[2] for c in self.fake.calls], ["on_off_color", "no_signal"])

    def test_state_write_failure_never_skips_the_flash(self):
        self.fire("think")
        self.fake.calls.clear()
        with mock.patch.object(state, "_write", side_effect=PermissionError("busy")):
            self.fire("done")
        self.assertEqual(self.fake.calls, [("grouped_light", "G", "on_off_color")])

    def test_resume_duration_capped_by_remaining_session_life(self):
        self.fire("think", "a")
        self.age_marker("a", 9 * 60)  # interrupted 9 min ago, still counts as working
        durations = []
        self.fake.put = lambda rtype, rid, body: durations.append(body["signaling"].get("duration")) or []
        hook._start_animation(hook._Ctx(), state.generation())
        self.assertTrue(durations and all(d <= 61000 for d in durations), durations)


class UnreachableTests(TempHome):
    def test_timeout_marks_bridge_and_later_hooks_skip_it(self):
        cfg = config.empty()
        cfg["bridges"]["b"] = {"host": "10.9.9.9", "key": "k" * 40}
        cfg["lights"] = dict(LIGHTS)
        config.save(cfg)
        calls = []

        class Dead:
            def __init__(self, *a, **k):
                pass

            def put(self, *a):
                calls.append(a)
                raise socket.timeout("timed out")

            def close(self):
                pass

        with mock.patch("lightthink.bridge.Bridge", Dead):
            ctx = hook._Ctx()
            ctx.bridge_call("done", lambda b: effects.flash(b, ctx.lights, ctx.eff))
            ctx.bridge_call("done", lambda b: effects.flash(b, ctx.lights, ctx.eff))
        self.assertEqual(len(calls), 1)
        self.assertTrue(state.recently_unreachable("10.9.9.9", 60))


# --- bridge retry rule -----------------------------------------------------

class FakeConn:
    def __init__(self, script):
        self.script = script

    def request(self, *a, **k):
        step = self.script.pop(0)
        if isinstance(step, BaseException):
            raise step
        self.next = step

    def getresponse(self):
        status, body = self.next
        r = mock.Mock()
        r.status, r.read = status, (lambda: body)
        return r

    def close(self):
        pass


class BridgeRetryTests(unittest.TestCase):
    def make(self, script):
        b = bridge.Bridge("h", "k" * 40)
        conns = []

        def new_conn():
            if b._conn is None:
                b._conn = FakeConn(script)
                b._reused = False
                conns.append(b._conn)
            return b._conn

        b._connection = new_conn
        return b, conns

    def test_timeout_is_never_retried(self):
        b, conns = self.make([socket.timeout("t"), (200, b'{"data":[]}')])
        with self.assertRaises(socket.timeout):
            b.request("PUT", "/x", {})
        self.assertEqual(len(conns), 1)

    def test_fresh_connection_failure_is_not_retried(self):
        b, _ = self.make([ConnectionRefusedError()])
        with self.assertRaises(OSError):
            b.request("PUT", "/x", {})

    def test_stale_kept_alive_connection_is_retried_once(self):
        script = [(200, b'{"data":[]}'), http.client.RemoteDisconnected("bye"), (200, b'{"data":[1]}')]
        b, conns = self.make(script)
        b.request("GET", "/x")
        self.assertEqual(b.request("GET", "/x"), {"data": [1]})
        self.assertEqual(len(conns), 2)

    def test_post_is_never_retried(self):
        b, _ = self.make([(200, b"[]"), http.client.RemoteDisconnected("bye"), (200, b"[]")])
        b.request("GET", "/x")
        with self.assertRaises(http.client.RemoteDisconnected):
            b.request("POST", "/x", {})

    def test_429_without_body_is_an_error(self):
        b, _ = self.make([(429, b"")])
        with self.assertRaisesRegex(bridge.HueError, "rate limited"):
            b.request("PUT", "/x", {})


# --- on/off switch and the /lightthink skill --------------------

class SwitchTests(TempHome):
    def setUp(self):
        super().setUp()
        cfg = config.empty()
        cfg["bridges"]["b"] = {"host": "10.9.9.9", "key": "k" * 40}
        cfg["lights"] = dict(LIGHTS, group_name="Desk")
        config.save(cfg)
        self.fake = FakeBridge()
        self.p = mock.patch("lightthink.cli.Bridge", lambda *a, **k: self.fake)
        self.p.start()

    def tearDown(self):
        self.p.stop()
        super().tearDown()

    def switch(self, *argv):
        out = io.StringIO()
        with mock.patch("sys.stdout", out):
            rc = cli.main(["switch", *argv])
        return rc, out.getvalue().strip()

    def fire(self, mode, sid):
        spawned = []
        with mock.patch.object(hook, "_spawn", lambda m, g: spawned.append(m)), \
                mock.patch("lightthink.bridge.Bridge", lambda *a, **k: self.fake), \
                mock.patch.object(sys, "stdin", io.StringIO(json.dumps({"session_id": sid}))):
            hook.run(mode)
        return spawned

    # all sessions (master switch) ------------------------------------------
    def test_all_off_stops_effect_and_every_session_goes_quiet(self):
        rc, out = self.switch("toggle", "--all")
        self.assertEqual(rc, 0)
        self.assertTrue(out.startswith("lightthink is OFF"), out)
        self.assertEqual(self.fake.calls, [("grouped_light", "G", "no_signal")])
        self.assertEqual(self.fire("think", "s"), [])
        self.assertEqual(sessions.active_count(60), 0)

    def test_all_on_status_and_errors(self):
        self.switch("off", "--all")
        self.assertIn("is ON ('Desk' on b) for all sessions", self.switch("on", "--all")[1])
        self.assertEqual(self.switch("status")[1], "lightthink is ON ('Desk' on b) for all sessions")
        self.assertEqual(cli.main(["switch", "sideways", "--all"]), 1)
        self.assertEqual(cli.main(["switch", "off"]), 1)  # must say which sessions

    def test_verb_aliases_are_all_sessions(self):
        out = io.StringIO()
        with mock.patch("sys.stdout", out):
            cli.main(["off"])
        self.assertFalse(config.is_enabled(config.load()))

    # one session ------------------------------------------------------------
    def test_session_off_leaves_other_sessions_alone(self):
        self.fire("think", "A")
        self.fire("think", "B")
        rc, out = self.switch("off", "--session", "A")
        self.assertIn("OFF for this session", out)
        self.assertEqual(self.fake.calls, [])  # B is still working: its animation keeps running
        self.assertTrue(config.is_enabled(config.load()))
        self.assertEqual(sessions.active_count(60), 1)
        self.fake.calls.clear()
        self.assertEqual(self.fire("think", "A"), [])  # A's hooks are quiet...
        self.fire("done", "A")
        self.assertEqual(self.fake.calls, [])          # ...including the flash
        self.fire("done", "B")                         # B still flashes
        self.assertEqual(self.fake.calls, [("grouped_light", "G", "on_off_color")])

    def test_session_off_when_alone_stops_its_animation(self):
        self.fire("think", "A")
        self.switch("off", "--session", "A")
        self.assertEqual(self.fake.calls, [("grouped_light", "G", "no_signal")])

    def test_session_toggle_on_and_status(self):
        self.switch("toggle", "--session", "A")
        self.assertIn("are OFF for this session", self.switch("status", "--session", "A")[1])
        self.assertIn("are ON for this session", self.switch("toggle", "--session", "A")[1])
        self.assertEqual(self.fire("think", "A"), ["worker-think"])

    def test_session_end_forgets_the_off_marker(self):
        self.switch("off", "--session", "A")
        self.fire("end", "A")
        self.assertFalse(sessions.is_disabled("A"))

    def test_unsubstituted_session_variable_is_rejected(self):
        self.assertEqual(cli.main(["switch", "off", "--session", "${CLAUDE_SESSION_ID}"]), 1)
        self.assertEqual(sessions.disabled_count(), 0)


class SkillTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = self._tmp.name
        os.makedirs(os.path.join(self.home, ".gemini", "config"))
        self.env = mock.patch.dict(os.environ, {"HOME": self.home, "USERPROFILE": self.home,
                                                "CLAUDE_CONFIG_DIR": os.path.join(self.home, ".claude")})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self._tmp.cleanup()

    def test_install_both_apps_and_uninstall(self):
        from lightthink import skills

        done = skills.install("lightthink")
        self.assertEqual([d[0] for d in done], ["Claude Code", "Antigravity"])
        claude = fsutil.read_text(os.path.join(self.home, ".claude", "skills", skills.NAME, "SKILL.md"))
        agy = fsutil.read_text(os.path.join(self.home, ".gemini", "config", "skills", skills.NAME, "SKILL.md"))
        self.assertIn("name: lightthink", claude)
        self.assertIn("allowed-tools: Bash(lightthink switch:*)", claude)
        self.assertIn("lightthink switch <action> --session ${CLAUDE_SESSION_ID}", claude)
        self.assertNotIn("allowed-tools", agy)
        self.assertNotIn("--session", agy)
        self.assertIn("lightthink switch status", agy)
        self.assertEqual(len(skills.uninstall()), 2)
        self.assertFalse(os.path.exists(os.path.join(self.home, ".claude", "skills", skills.NAME)))

    def test_does_not_overwrite_someone_elses_skill(self):
        from lightthink import skills

        folder = os.path.join(self.home, ".claude", "skills", skills.NAME)
        os.makedirs(folder)
        with open(os.path.join(folder, "SKILL.md"), "w") as f:
            f.write("mine")
        result = dict((d[0], d[2]) for d in skills.install("x"))
        self.assertIn("skipped", result["Claude Code"])
        self.assertEqual(fsutil.read_text(os.path.join(folder, "SKILL.md")), "mine")
        skills.uninstall()
        self.assertTrue(os.path.exists(os.path.join(folder, "SKILL.md")))


# --- state writes on Windows-style sharing violations ------------------------

class StateWriteTests(TempHome):
    def test_replace_retries_through_transient_permission_errors(self):
        real = os.replace
        fails = {"n": 3}

        def busy(src, dst):
            if fails["n"]:
                fails["n"] -= 1
                raise PermissionError(13, "Access is denied")
            return real(src, dst)

        with mock.patch("os.replace", busy):
            state.bump_generation()
        self.assertTrue(state.generation())
        self.assertEqual([n for n in os.listdir(self.home) if n.endswith(".tmp")], [])


# --- mcp-setup venv logic --------------------------------------------------

class McpSetupTests(TempHome):
    def run_with(self, venv_exists, venv_ok, base_ok, python=None):
        from lightthink import mcp_setup

        calls = []

        def fake_run(args, **k):
            calls.append(args)
            r = mock.Mock(returncode=0, stdout="")
            if "sys.version_info" in " ".join(map(str, args)):
                is_venv = str(args[0]) == mcp_setup._bin("python")
                r.stdout = "True" if (venv_ok if is_venv else base_ok) else "False"
            return r

        exists = lambda p: venv_exists if p in (mcp_setup._bin("python"), mcp_setup.huemcp_exe()) else os.path.lexists(p)
        with mock.patch("subprocess.run", fake_run), mock.patch("os.path.exists", exists):
            mcp_setup.ensure_venv(python, log=lambda *_: None)
        return [c for c in calls if "venv" in c]

    def test_healthy_venv_reused_even_from_old_python(self):
        self.assertEqual(self.run_with(True, True, base_ok=False), [])

    def test_old_venv_rebuilt_with_explicit_python(self):
        rebuilt = self.run_with(True, venv_ok=False, base_ok=True, python="py312")
        self.assertEqual(rebuilt[0][0], "py312")

    def test_old_base_without_venv_refused(self):
        with self.assertRaises(RuntimeError):
            self.run_with(False, False, base_ok=False)


# --- sessions --------------------------------------------------------------

class SessionTests(TempHome):
    def test_active_count_and_stale_cleanup(self):
        sessions.mark_active("a/../b")
        sessions.mark_active("c")
        self.assertEqual(sessions.active_count(60), 2)
        sessions.mark_done("c")
        self.assertEqual(sessions.active_count(60), 1)
        old = time.time() - 120
        for n in os.listdir(os.path.join(self.home, "sessions")):
            os.utime(os.path.join(self.home, "sessions", n), (old, old))
        self.assertEqual(sessions.active_count(60), 0)
        self.assertEqual(len(os.listdir(os.path.join(self.home, "sessions"))), 1)  # kept for revival
        ancient = time.time() - sessions.KEEP_S - 10
        for n in os.listdir(os.path.join(self.home, "sessions")):
            os.utime(os.path.join(self.home, "sessions", n), (ancient, ancient))
        sessions.active_count(60)
        self.assertEqual(os.listdir(os.path.join(self.home, "sessions")), [])


if __name__ == "__main__":
    unittest.main()

"""Claude Code hook entry point.

Installed hooks call this file through a small ``python -I -S -c`` launcher (see
hooks_install.py): isolated mode keeps the open project's files off the import path, and a
missing file can never return exit code 2, which Claude Code treats as "block". Modes:

    think    UserPromptSubmit  mark the session working; start the animation (detached)
    tick     PostToolUse       keep the session marked working; refresh the animation
                               before the bridge-side signal expires
    done     Stop              flash red; resume the animation if another session works
    notify   Notification      flash red; resume the animation if a session is working
    end      SessionEnd        forget the session; stop the animation if nobody works

Rules: standard library only, never print (UserPromptSubmit stdout becomes model
context), always exit 0, never wait long on a missing bridge.
"""
import os
import sys

_PKG_PARENT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PKG_PARENT not in sys.path:
    sys.path.insert(0, _PKG_PARENT)

MAX_STDIN = 1 << 20


def _read_event():
    try:
        if sys.stdin is None or sys.stdin.isatty():
            return {}
        raw = sys.stdin.read(MAX_STDIN)
        if not raw.strip():
            return {}
        import json

        event = json.loads(raw)
        return event if isinstance(event, dict) else {}
    except Exception:
        return {}


# Session id field names used by the supported agents' hook payloads.
_SID_KEYS = ("session_id", "sessionId", "conversationId", "conversation_id", "thread-id", "thread_id")


def session_key(event, agent=None):
    """The session id from any supported agent's hook payload. Ids from agents other than
    Claude Code are prefixed with the agent name, so two tools can never share a session.
    Claude Code ids stay bare, because /lightthink passes ${CLAUDE_SESSION_ID} as is."""
    sid = None
    for k in _SID_KEYS:
        v = event.get(k) if isinstance(event, dict) else None
        if isinstance(v, (str, int)) and not isinstance(v, bool) and str(v):
            sid = str(v)
            break
    if sid is None:
        return None
    return sid if agent in (None, "", "claude") else "%s:%s" % (agent, sid)


def split_mode(mode):
    """``think@codex`` -> (``think``, ``codex``); ``think`` -> (``think``, None)."""
    mode = mode or ""
    if "@" in mode:
        m, a = mode.split("@", 1)
        return m, (a or None)
    return mode, None


def _interpreter():
    # From a venv, sys.executable is a launcher that re-spawns the real interpreter; use the
    # base one directly (stdlib only, so the venv is not needed) to avoid a console window.
    base = getattr(sys, "_base_executable", None)
    return base if base and os.path.exists(base) else sys.executable


def _spawn(mode, generation):
    """Run a slower step in a detached process so the hook returns at once. The worker gets
    the generation current when this hook ran, so a Stop that lands while the worker is
    still starting up invalidates it."""
    import subprocess

    kwargs = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL,
              "stderr": subprocess.DEVNULL, "close_fds": True}
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    subprocess.Popen([_interpreter(), "-I", "-S", os.path.abspath(__file__), mode, generation or "-"], **kwargs)


def _best_effort(label, fn, *args):
    """State bookkeeping must never stop a flash: log and carry on."""
    try:
        return fn(*args)
    except Exception as e:
        from lightthink import log

        log.write("%s: %s failed: %s" % (label, getattr(fn, "__name__", "state"), e))
        return None


class _Ctx:
    def __init__(self):
        from lightthink import config

        self.cfg = config.load()
        self.lights = self.cfg.get("lights")
        self.eff = self.cfg["effects"]
        self.max_age = float(self.eff["think_signal_minutes"]) * 60

    @property
    def ready(self):
        return bool(self.lights) and self.lights.get("bridge") in self.cfg.get("bridges", {})

    def bridge_call(self, label, fn):
        """Run ``fn(bridge)``. Returns its result, or None if the bridge was skipped or the
        call failed. After a connection failure the bridge is skipped for a while."""
        import http.client
        import socket

        from lightthink import log, state
        from lightthink.bridge import Bridge, HueError

        b = self.cfg["bridges"][self.lights["bridge"]]
        if state.recently_unreachable(b["host"], float(self.eff.get("unreachable_skip_s", 60))):
            return None
        bridge = Bridge(b["host"], b["key"], timeout=float(self.eff.get("timeout_s", 1.5)))
        try:
            result = fn(bridge)
        except (socket.timeout, OSError, http.client.HTTPException) as e:
            _best_effort(label, state.mark_unreachable, b["host"])
            log.write("%s: bridge %s unreachable: %s" % (label, b["host"], e))
            return None
        except HueError as e:
            log.write("%s: %s" % (label, e))
            return None
        finally:
            bridge.close()
        _best_effort(label, state.clear_unreachable, b["host"])
        errors = result[0] if isinstance(result, tuple) else result
        if errors:
            log.write("%s: bridge errors: %s" % (label, "; ".join(str(e.get("description", e)) for e in errors)))
        return result


def _start_animation(ctx, generation):
    """Worker body: start the animation unless a newer Stop/Notification/SessionEnd arrived
    or nobody is working any more. The bridge-side length is capped at how long the most
    recently active session still counts as working."""
    from lightthink import effects, sessions, state

    def should_continue():
        return state.generation() == generation and sessions.active_count(ctx.max_age) > 0

    if not should_continue():
        return
    duration_ms = max(60.0, sessions.remaining_s(ctx.max_age)) * 1000
    result = ctx.bridge_call("think", lambda b: effects.think_start(
        b, ctx.lights, ctx.eff, should_continue, duration_ms=duration_ms))
    if result and result[1]:
        _best_effort("think", state.mark_anim)


def _maybe_spawn_think(ctx, label):
    from lightthink import state

    if state.pending():
        return  # a worker was started moments ago
    _best_effort(label, state.mark_pending)
    _spawn("worker-think", state.generation())


def run(mode, generation=None):
    import time

    mode, agent = split_mode(mode)

    from lightthink import effects, sessions, state

    from lightthink import config

    ctx = _Ctx()
    if not config.is_enabled(ctx.cfg) or not ctx.ready:
        return  # switched off with `/lightthink off`, or not set up yet
    eff = ctx.eff
    think_on = eff.get("think_enabled", True)

    event = _read_event() if mode in ("think", "tick", "done", "notify", "end") else {}
    sid = session_key(event, agent)
    if event and sessions.is_disabled(sid):
        # `/lightthink off` in this session: it neither animates nor flashes.
        if mode == "end":
            sessions.set_disabled(sid, False)
            sessions.mark_done(sid)
        return

    if mode == "think":
        sessions.mark_active(sid)
        if think_on:
            _maybe_spawn_think(ctx, "think")

    elif mode == "tick":
        # exists(), not age: a session back from a long pause is revived by its tool call;
        # after Stop the marker is gone, so late tool events can't recreate it.
        if sessions.exists(sid) and sessions.touch(sid) and think_on:
            if state.anim_age() > max(60.0, ctx.max_age - 120) and not state.pending() and state.claim("refresh"):
                _maybe_spawn_think(ctx, "tick")

    elif mode in ("done", "notify", "end"):
        if mode in ("done", "end"):
            sessions.mark_done(sid)
        _best_effort(mode, state.bump_generation)  # running workers stop before sending more
        new_gen = state.generation()
        still_working = think_on and sessions.active_count(ctx.max_age) > 0
        if mode != "end" and eff.get("alert_enabled", True):
            # Inline, not detached: one request is the fastest path to a visible flash.
            flashed = ctx.bridge_call(mode, lambda b: effects.flash(b, ctx.lights, eff))
            if still_working:
                _spawn("worker-resume", new_gen)
            else:
                if flashed is None:  # flash failed: at least end the animation
                    ctx.bridge_call(mode, lambda b: effects.stop(b, ctx.lights))
                _best_effort(mode, state.clear_anim)
        elif still_working:
            # The bump may have cut short another session's worker: restart it now.
            _spawn("worker-resume-now", new_gen)
        else:
            ctx.bridge_call(mode, lambda b: effects.stop(b, ctx.lights))
            _best_effort(mode, state.clear_anim)

    elif mode == "worker-think":
        _start_animation(ctx, generation if generation not in (None, "-") else state.generation())

    elif mode in ("worker-resume", "worker-resume-now"):
        gen = generation if generation not in (None, "-") else state.generation()
        if mode == "worker-resume":
            time.sleep(effects.flash_seconds(eff))
        _start_animation(ctx, gen)  # skipped if another flash came meanwhile


def main(argv=None):
    argv = sys.argv if argv is None else argv
    mode = argv[1] if len(argv) > 1 else ""
    generation = argv[2] if len(argv) > 2 else None
    try:
        run(mode, generation)
    except Exception as e:
        try:
            from lightthink import log

            log.write("hook %s failed: %s: %s" % (mode, type(e).__name__, e))
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())

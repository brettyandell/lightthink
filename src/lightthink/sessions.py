"""Track which Claude Code sessions are mid-turn, so one session finishing does not end
the animation while another is still working. One empty marker file per session.

A marker's age says how recently the session showed activity (prompt or tool call). Only
markers younger than ``max_age`` count as working, but an older marker is kept for a day,
so a session that resumes after a long pause (permission prompt left open, a very long
tool call) is revived by its next tool call. Stop/SessionEnd remove the marker.
"""
import os
import re
import time

from lightthink import config

KEEP_S = 24 * 3600


def _dir():
    return os.path.join(config.config_dir(), "sessions")


def _safe(session_id):
    return re.sub(r"[^A-Za-z0-9_-]", "_", str(session_id or "unknown"))[:80]


def _marker(session_id):
    return os.path.join(_dir(), _safe(session_id))


def mark_active(session_id):
    d = _dir()
    os.makedirs(d, exist_ok=True)
    with open(_marker(session_id), "w") as f:
        f.write(str(time.time()))


def exists(session_id):
    """True if the session prompted and has not finished, however long ago."""
    return os.path.exists(_marker(session_id))


def touch(session_id):
    """Refresh an existing marker (a tool call shows the session is still working)."""
    try:
        os.utime(_marker(session_id), None)
        return True
    except OSError:
        return False


def mark_done(session_id):
    try:
        os.remove(_marker(session_id))
    except OSError:
        pass


# Per-session off switch -------------------------------------------------------
# `/lightthink off` in a Claude Code session writes a marker here. Hooks from
# that session then do nothing; other sessions are unaffected. Kept for a week at most.

DISABLED_KEEP_S = 7 * 24 * 3600


def _disabled_path(session_id):
    return os.path.join(config.config_dir(), "sessions-off", _safe(session_id))


def is_disabled(session_id):
    return bool(session_id) and os.path.exists(_disabled_path(session_id))


def set_disabled(session_id, disabled):
    path = _disabled_path(session_id)
    if disabled:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(str(time.time()))
        _cleanup_disabled()
    else:
        try:
            os.remove(path)
        except FileNotFoundError:
            pass


def disabled_count():
    d = os.path.join(config.config_dir(), "sessions-off")
    try:
        return len(os.listdir(d))
    except OSError:
        return 0


def _cleanup_disabled():
    d = os.path.join(config.config_dir(), "sessions-off")
    now = time.time()
    try:
        names = os.listdir(d)
    except OSError:
        return
    for name in names:
        p = os.path.join(d, name)
        try:
            if now - os.path.getmtime(p) > DISABLED_KEEP_S:
                os.remove(p)
        except OSError:
            pass


def _ages():
    d = _dir()
    try:
        names = os.listdir(d)
    except OSError:
        return []
    now = time.time()
    ages = []
    for name in names:
        path = os.path.join(d, name)
        try:
            age = now - os.path.getmtime(path)
        except OSError:
            continue
        if age > KEEP_S:
            try:
                os.remove(path)
            except OSError:
                pass
        else:
            ages.append(age)
    return ages


def active_count(max_age_s):
    """Number of sessions with activity within ``max_age_s``."""
    return sum(1 for a in _ages() if a <= max_age_s)


def remaining_s(max_age_s):
    """Seconds until the most recently active session would stop counting as working.
    A resumed animation lasts only this long, so a session that was interrupted without a
    Stop can't keep the lights going for a full signal length after other sessions end."""
    live = [max_age_s - a for a in _ages() if a <= max_age_s]
    return max(live) if live else 0.0

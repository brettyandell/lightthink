"""Gemini CLI hooks, in the user settings file ~/.gemini/settings.json.

Gemini CLI uses the same nested shape as Claude Code::

    {"hooks": {"<Event>": [{"matcher": "*", "hooks": [
        {"name": "lightthink-<mode>", "type": "command", "command": "...", "timeout": 10000}]}]}}

``timeout`` is in milliseconds. The payload on stdin carries ``session_id``. Exit code 2
blocks a turn; hook.py always exits 0 and prints nothing, which Gemini CLI accepts.

Only settings.json is read or written. ~/.gemini/config/ belongs to Antigravity on some
machines and is never touched.
"""
import copy
import os
import shutil

from lightthink import fsutil, hooks_install

NOTE = ("Gemini CLI's documentation (read 2026-12-16) carries a banner saying Gemini CLI was "
        "replaced by Antigravity CLI on 2026-06-18; use the antigravity adapter for that tool.")

NAME = "gemini"
LABEL = "Gemini CLI"
EVENTS = {
    "BeforeAgent": "think",
    "AfterTool": "tick",
    "AfterAgent": "done",
    "Notification": "notify",
    "SessionEnd": "end",
}
TIMEOUT_MS = 10000


def config_dir():
    # GEMINI_CLI_HOME is not honoured: its meaning is not verified in the docs.
    return os.path.join(os.path.expanduser("~"), ".gemini")


def config_path():
    return os.path.join(config_dir(), "settings.json")


def detect():
    try:
        return bool(shutil.which("gemini")) or os.path.isfile(config_path())
    except Exception:
        return False


def _load(path):
    settings = fsutil.read_json(path, {})
    if not isinstance(settings, dict):
        raise ValueError("%s is not a JSON object" % path)
    return settings


def install(python=None):
    path = config_path()
    settings = _load(path)
    _orig = copy.deepcopy(settings)
    hooks_install.strip(settings)
    if settings.get("hooks") is None:
        settings["hooks"] = {}
    hooks = settings["hooks"]
    for event, mode in EVENTS.items():
        groups = hooks.setdefault(event, [])
        if not isinstance(groups, list):
            raise ValueError("hooks.%s in %s is not a list; edit it by hand first" % (event, path))
        groups.append({
            "matcher": "*",
            "hooks": [{
                "name": "lightthink-%s" % mode,
                "type": "command",
                "command": hooks_install.hook_command("%s@%s" % (mode, NAME), python),
                "timeout": TIMEOUT_MS,
            }],
        })
    if settings == _orig and os.path.exists(path):
        return path, None  # already installed exactly like this: no write, no backup
    backup = fsutil.backup(path)
    fsutil.write_json(path, settings)
    return path, backup


def uninstall():
    path = config_path()
    settings = _load(path)
    if not hooks_install.strip(settings):
        return path, None
    backup = fsutil.backup(path)
    fsutil.write_json(path, settings)
    return path, backup


def installed_events():
    try:
        return hooks_install.is_installed(_load(config_path()))
    except (OSError, ValueError):
        return set()

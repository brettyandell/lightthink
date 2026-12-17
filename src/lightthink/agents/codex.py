"""lightthink hooks for OpenAI Codex (user-level $CODEX_HOME/hooks.json).

Codex's hooks.json has the same shape as Claude Code's settings.json hooks section:
{"hooks": {"<Event>": [{"matcher": "...", "hooks": [{"type": "command", "command": "...",
"timeout": 30}]}]}}, so the Claude Code strip/scan helpers are reused here."""
import copy
import os
import shutil

from lightthink import fsutil, hooks_install

NAME = "codex"
LABEL = "OpenAI Codex"
EVENTS = {
    "UserPromptSubmit": "think",
    "PostToolUse": "tick",
    "Stop": "done",
    "PermissionRequest": "notify",
    "SessionEnd": "end",
    "Interrupt": "end",  # an interrupted turn: stop the animation, no flash
}
# SessionEnd hooks default to 1 s in Codex and may be raised to at most 3 s.
TIMEOUTS = {"SessionEnd": 3, "Interrupt": 3}
DEFAULT_TIMEOUT = 10

NOTE = ("Codex asks you to review hooks that are not managed by an administrator once, "
        "before they run: open Codex and use /hooks to approve the lightthink entries.")


def config_dir():
    return os.environ.get("CODEX_HOME") or os.path.join(os.path.expanduser("~"), ".codex")


def config_path():
    return os.path.join(config_dir(), "hooks.json")


def detect():
    try:
        return os.path.isdir(config_dir()) or shutil.which("codex") is not None
    except Exception:
        return False


def _load(path):
    data = fsutil.read_json(path, {})
    if not isinstance(data, dict):
        raise ValueError("%s is not a JSON object; edit it by hand first" % path)
    hooks = data.get("hooks")
    if hooks is not None and not isinstance(hooks, dict):
        raise ValueError("'hooks' in %s is not an object; edit it by hand first" % path)
    return data


def _write(path, data):
    backup = fsutil.backup(path)
    fsutil.write_json(path, data)
    return backup


def install(python=None):
    path = config_path()
    data = _load(path)
    _orig = copy.deepcopy(data)
    hooks_install.strip(data)
    if data.get("hooks") is None:
        data["hooks"] = {}
    hooks = data["hooks"]
    for event, mode in EVENTS.items():
        groups = hooks.setdefault(event, [])
        if not isinstance(groups, list):
            raise ValueError("hooks.%s in %s is not a list; edit it by hand first" % (event, path))
        groups.append({
            "hooks": [{
                "type": "command",
                "command": hooks_install.hook_command("%s@%s" % (mode, NAME), python),
                "timeout": TIMEOUTS.get(event, DEFAULT_TIMEOUT),
            }],
        })
    if data == _orig and os.path.exists(path):
        return path, None  # already installed exactly like this: no write, no backup
    return path, _write(path, data)


def uninstall():
    path = config_path()
    if not os.path.exists(path):
        return path, None
    data = _load(path)
    if not hooks_install.strip(data):
        return path, None
    return path, _write(path, data)


def installed_events():
    try:
        data = _load(config_path())
    except (OSError, ValueError):
        return set()
    return hooks_install.is_installed(data)

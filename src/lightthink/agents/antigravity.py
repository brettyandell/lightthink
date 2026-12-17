"""lightthink hooks for Google Antigravity (the IDE).

Source: https://antigravity.google/docs/hooks (read 2026-12-16).

- Global hooks file: ~/.gemini/config/hooks.json (a workspace file .agents/hooks.json also
  exists; lightthink only writes the global one).
- The file is a NAMED map of hook groups::

      {"<hook-name>": {"<Event>": [{"matcher": "", "hooks": [{"type": "command",
                                    "command": "...", "timeout": 10}]}],
                       "enabled": true}}

  lightthink owns exactly one top-level name, ``"lightthink"``. install replaces that key
  only; uninstall deletes only that key; every other name is left as it is.
- Events used: PreInvocation (fires before every model call; Antigravity has no
  prompt-submit event, and lastUserInput is in the payload) -> think, PostToolUse -> tick,
  Stop -> done. There is no session-end or notification event, so ``end`` and ``notify``
  are not wired; the bridge ends the animation itself after think_signal_minutes.
- ``matcher`` "" (or "*") matches all tools; it is ignored for PreInvocation and Stop.
- Timeout is in seconds (default 30); we use 10.
- Stdin carries ``conversationId``; hook.session_key already reads it.

Windows quoting (checked 2026-12-16 with a Python path containing a space): the docs say commands run through cmd.exe, but not with which
switches. hooks_install.hook_command's ``"C:/.../python.exe" -I -S -c "..."`` worked under
``cmd.exe /d /s /c "<cmd>"`` (Node's shell:true form) and ``cmd.exe /c "<cmd>"``, but FAILED
under a bare ``cmd.exe /c <cmd>`` (cmd reports the path cut at the space as not recognized): cmd strips the first
and last quote when the command starts with a quote. Prefixing ``call `` made all three
forms work, with stdin and the exit code passed through unchanged, so on Windows the
command is ``call "<python>" -I -S -c "..."``.
"""
import copy
import os
import shutil

from lightthink import fsutil
from lightthink.hooks_install import MARKER, hook_command

NAME = "antigravity"
LABEL = "Antigravity"
KEY = "lightthink"
TIMEOUT = 10
EVENTS = {
    "PreInvocation": "think",
    "PostToolUse": "tick",
    "Stop": "done",
}
NOTE = ("A forum report says hooks never fired in Antigravity IDE 1.107 on Windows; if the "
        "lights stay still, check the Antigravity version before debugging lightthink.")


def config_dir():
    return os.path.join(os.path.expanduser("~"), ".gemini", "config")


def config_path():
    return os.path.join(config_dir(), "hooks.json")


def detect():
    try:
        if os.path.isdir(config_dir()):
            return True
        return bool(shutil.which("agy") or shutil.which("antigravity"))
    except Exception:
        return False


def _command(mode, python=None):
    cmd = hook_command("%s@%s" % (mode, NAME), python)
    return "call " + cmd if os.name == "nt" else cmd


def _load(path):
    data = fsutil.read_json(path, {})
    if not isinstance(data, dict):
        raise ValueError("%s is not a JSON object; edit it by hand first" % path)
    return data


def _write(path, data):
    backup = fsutil.backup(path)
    fsutil.write_json(path, data)
    return backup


# Only tool events take a matcher with nested hooks. Antigravity CLI 1.5.30 rejects a
# nested entry for PreInvocation and Stop ("command hook must specify 'command'", seen in
# its log on 2026-12-16), so those get the command entry directly.
MATCHER_EVENTS = ("PreToolUse", "PostToolUse")


def _group(python=None):
    group = {}
    for event, mode in EVENTS.items():
        hook = {"type": "command", "command": _command(mode, python), "timeout": TIMEOUT}
        group[event] = [{"matcher": "", "hooks": [hook]}] if event in MATCHER_EVENTS else [hook]
    group["enabled"] = True
    return group


def install(python=None):
    path = config_path()
    data = _load(path)
    _orig = copy.deepcopy(data)
    data[KEY] = _group(python)
    if data == _orig and os.path.exists(path):
        return path, None  # already installed exactly like this: no write, no backup
    return path, _write(path, data)


def uninstall():
    path = config_path()
    data = _load(path)
    if KEY not in data:
        return path, None
    del data[KEY]
    return path, _write(path, data)


def installed_events():
    try:
        data = _load(config_path())
    except (ValueError, OSError):
        return set()
    group = data.get(KEY)
    found = set()
    if not isinstance(group, dict):
        return found
    for event, entries in group.items():
        if not isinstance(entries, list):
            continue  # e.g. "enabled"
        for entry in entries:
            inner = entry.get("hooks") if isinstance(entry, dict) else None
            if not isinstance(inner, list):
                inner = [entry]  # flat command entry (non-tool events)
            for h in inner:
                if isinstance(h, dict) and MARKER in str(h.get("command", "")).replace("\\", "/"):
                    found.add(event)
    return found

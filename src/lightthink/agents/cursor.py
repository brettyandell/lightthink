"""Cursor hooks adapter: writes lightthink entries into the user-level ~/.cursor/hooks.json.

File shape (Cursor hooks docs, https://cursor.com/docs/hooks):

    {"version": 1, "hooks": {"<event>": [{"command": "...", "timeout": 10}, ...]}}

Each event holds a flat list of hook definitions (no matcher nesting). Every hook gets a JSON
payload on stdin whose common fields include ``conversation_id`` (stable across turns),
which hook.session_key already reads.
"""
import copy
import os
import shutil

from lightthink import fsutil, hooks_install

NAME = "cursor"
LABEL = "Cursor"

EVENTS = {
    "beforeSubmitPrompt": "think",
    "afterShellExecution": "tick",
    "afterMCPExecution": "tick",
    "afterFileEdit": "tick",
    "stop": "done",
    "sessionEnd": "end",
}

NOTE = ("Cursor runs hooks from ~/.cursor/hooks.json in the editor's agent. Users report that "
        "the CLI (cursor-agent / headless runs) may not emit beforeSubmitPrompt or stop, and "
        "cloud agents never run user-level hooks, so the lights only follow local editor "
        "sessions.")


def _home():
    return os.path.join(os.path.expanduser("~"), ".cursor")


def config_path():
    return os.path.join(_home(), "hooks.json")


def detect():
    try:
        if os.path.isdir(_home()):
            return True
        return bool(shutil.which("cursor") or shutil.which("cursor-agent"))
    except Exception:
        return False


def _load(path):
    data = fsutil.read_json(path, {})
    if not isinstance(data, dict):
        raise ValueError("%s is not a JSON object" % path)
    hooks = data.get("hooks")
    if hooks is not None and not isinstance(hooks, dict):
        raise ValueError("'hooks' in %s is not an object; edit it by hand first" % path)
    return data


def _strip(data):
    """Remove our entries in place; returns True if anything changed."""
    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        return False
    changed = False
    for event in list(hooks):
        entries = hooks[event]
        if not isinstance(entries, list):
            continue
        kept = [h for h in entries if not hooks_install._is_ours(h)]
        if len(kept) != len(entries):
            changed = True
            if kept:
                hooks[event] = kept
            else:
                del hooks[event]
    return changed


def _write(path, data):
    backup = fsutil.backup(path)
    fsutil.write_json(path, data)
    return backup


def install(python=None):
    path = config_path()
    data = _load(path)
    _orig = copy.deepcopy(data)
    _strip(data)
    data.setdefault("version", 1)
    if data.get("hooks") is None:
        data["hooks"] = {}
    hooks = data["hooks"]
    for event, mode in EVENTS.items():
        entries = hooks.setdefault(event, [])
        if not isinstance(entries, list):
            raise ValueError("hooks.%s in %s is not a list; edit it by hand first" % (event, path))
        entries.append({
            "command": hooks_install.hook_command("%s@%s" % (mode, NAME), python),
            "timeout": 10,
        })
    if data == _orig and os.path.exists(path):
        return path, None  # already installed exactly like this: no write, no backup
    return path, _write(path, data)


def uninstall():
    path = config_path()
    data = _load(path)
    if not _strip(data):
        return path, None
    return path, _write(path, data)


def installed_events():
    try:
        data = _load(config_path())
    except (ValueError, OSError):
        return set()
    found = set()
    for event, entries in (data.get("hooks") or {}).items():
        if isinstance(entries, list) and any(hooks_install._is_ours(h) for h in entries):
            found.add(event)
    return found

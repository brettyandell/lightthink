"""Add or remove this tool's hooks in Claude Code's user settings.json, leaving every
other setting and hook untouched."""
import os
import sys

from lightthink import fsutil

MARKER = "lightthink/hook.py"
EVENTS = {
    "UserPromptSubmit": "think",
    "PostToolUse": "tick",
    "Stop": "done",
    "Notification": "notify",
    "SessionEnd": "end",
}


def settings_path():
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    return os.path.join(base, "settings.json")


def hook_script():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "hook.py")


def hook_command(mode, python=None):
    """``python -I -S -c`` launcher that runs hook.py only if it still exists.

    - If the package folder is moved or deleted the hook does nothing and exits 0, instead of
      Python's exit code 2 ("can't open file"), which Claude Code treats as blocking.
    - ``-I`` (isolated) matters with ``-c``: otherwise the current directory, i.e. whatever
      project Claude Code has open, is first on sys.path, and a json.py or ssl.py there
      would run inside every hook. hook.py adds its own package folder itself."""
    py = (python or sys.executable).replace("\\", "/")
    script = hook_script().replace("\\", "/")
    for ch in "\"'$`":
        if ch in py or ch in script:
            raise ValueError("paths containing quotes or $ are not supported: %s / %s" % (py, script))
    code = ("import os,runpy,sys;p='%s';sys.argv=[p,'%s'];"
            "os.path.isfile(p) and runpy.run_path(p,run_name='__main__')") % (script, mode)
    return '"%s" -I -S -c "%s"' % (py, code)


def _is_ours(hook):
    return isinstance(hook, dict) and MARKER in str(hook.get("command", "")).replace("\\", "/")


def strip(settings):
    """Remove this tool's hook entries in place. Returns True if anything changed.
    Entries of shapes we don't recognise are left exactly as they are."""
    hooks = settings.get("hooks")
    if hooks is None:
        return False
    if not isinstance(hooks, dict):  # e.g. a list; null is handled above
        raise ValueError("'hooks' in settings.json is not an object; edit it by hand first")
    changed = False
    for event in list(hooks):
        groups = hooks[event]
        if not isinstance(groups, list):
            continue
        new_groups = []
        touched = False
        for group in groups:
            inner = group.get("hooks") if isinstance(group, dict) else None
            if not isinstance(inner, list):
                new_groups.append(group)
                continue
            kept = [h for h in inner if not _is_ours(h)]
            if len(kept) == len(inner):
                new_groups.append(group)
                continue
            changed = touched = True
            if kept:
                g = dict(group)
                g["hooks"] = kept
                new_groups.append(g)
        if new_groups or not touched:
            hooks[event] = new_groups
        else:
            del hooks[event]
    if not hooks and changed:
        del settings["hooks"]
    return changed


def is_installed(settings):
    hooks = settings.get("hooks") if isinstance(settings, dict) else None
    found = set()
    if not isinstance(hooks, dict):
        return found
    for event, groups in hooks.items():
        for group in groups if isinstance(groups, list) else []:
            inner = group.get("hooks") if isinstance(group, dict) else None
            for h in inner if isinstance(inner, list) else []:
                if _is_ours(h):
                    found.add(event)
    return found


def load(path=None):
    settings = fsutil.read_json(path or settings_path(), {})
    if not isinstance(settings, dict):
        raise ValueError("settings.json is not a JSON object")
    return settings


def _write(path, settings):
    backup = fsutil.backup(path)
    fsutil.write_json(path, settings)
    return backup


def install(path=None, python=None):
    path = path or settings_path()
    settings = load(path)
    strip(settings)
    if settings.get("hooks") is None:
        settings["hooks"] = {}
    hooks = settings["hooks"]
    for event, mode in EVENTS.items():
        groups = hooks.setdefault(event, [])
        if not isinstance(groups, list):
            raise ValueError("hooks.%s in settings.json is not a list; edit it by hand first" % event)
        groups.append({
            "matcher": "",
            "hooks": [{"type": "command", "command": hook_command(mode, python), "timeout": 10}],
        })
    return path, _write(path, settings)


def uninstall(path=None):
    path = path or settings_path()
    settings = load(path)
    if not strip(settings):
        return path, None
    return path, _write(path, settings)

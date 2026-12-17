"""GitHub Copilot CLI hooks.

Copilot CLI loads personal hooks from every ``*.json`` file in ``~/.copilot/hooks/``
(``%USERPROFILE%\\.copilot\\hooks\\`` on Windows, ``$COPILOT_HOME/hooks/`` when COPILOT_HOME
is set). lightthink owns exactly one file there, ``lightthink.json``, so installing writes that
file and uninstalling deletes it (after a backup). Nothing else in the folder is touched.

File shape::

    {"version": 1,
     "hooks": {"<event>": [{"type": "command", "bash": "<cmd>",
                            "powershell": "& <cmd>", "timeoutSec": 10}]}}

The payload Copilot sends on stdin carries ``sessionId``; ``hook.session_key`` already reads
that key and prefixes it with ``copilot:``.

PowerShell note: ``hooks_install.hook_command`` gives ``"C:/.../python.exe" -I -S -c "..."``.
PowerShell parses a leading quoted string as an expression, so run as-is it fails with
"Unexpected token '-I'". With the call operator in front (``& "C:/.../python.exe" ...``) it
runs. Checked by hand on 2026-12-16 with PowerShell 7.7.0 and Windows PowerShell 5.1
(``pwsh -NoProfile -Command`` / ``powershell.exe -NoProfile -Command``), with a python path
containing a space:
- a hand-built string of the same shape with a stand-in script path that does not exist plus
  a ``print``: with ``& `` both shells printed and exited 0; without it pwsh gave the
  ParserError above; the bash form (no ``&``) printed and exited 0;
- the real ``build()`` powershell string, with hook_script patched to a missing path: exited
  0 silently;
- stdin piped into ``& "python" -c "print(sys.stdin.read())"`` (``{"sessionId":"x"}``)
  reached python in both shells, so the payload gets through the call operator.
How Copilot itself starts PowerShell was not observed.
"""
import os
import shutil

from lightthink import fsutil, hooks_install

NAME = "copilot"
LABEL = "GitHub Copilot CLI"
NOTE = ("On some machines `copilot` on PATH is VS Code's Copilot shim rather than the "
        "standalone GitHub Copilot CLI; detection cannot tell them apart. These hooks are "
        "for the Copilot CLI only: VS Code's agent-mode hooks are not covered.")
FILENAME = "lightthink.json"
TIMEOUT_SEC = 10
EVENTS = {
    "userPromptSubmitted": "think",
    "postToolUse": "tick",
    "agentStop": "done",
    "notification": "notify",
    "sessionEnd": "end",
}
_CMD_KEYS = ("bash", "powershell", "command")


def copilot_home():
    return os.environ.get("COPILOT_HOME") or os.path.join(os.path.expanduser("~"), ".copilot")


def hooks_dir():
    return os.path.join(copilot_home(), "hooks")


def config_path():
    return os.path.join(hooks_dir(), FILENAME)


def detect():
    try:
        return os.path.isdir(copilot_home()) or shutil.which("copilot") is not None
    except Exception:
        return False


def _entry(mode, python=None):
    cmd = hooks_install.hook_command("%s@%s" % (mode, NAME), python)
    return {"type": "command", "bash": cmd, "powershell": "& " + cmd, "timeoutSec": TIMEOUT_SEC}


def build(python=None):
    return {"version": 1, "hooks": {ev: [_entry(m, python)] for ev, m in EVENTS.items()}}


def _commands(entry):
    if not isinstance(entry, dict):
        return []
    return [str(entry[k]) for k in _CMD_KEYS if k in entry]


def _has_marker(text):
    return hooks_install.MARKER in text.replace("\\", "/")


def _entries(data):
    """(event, entry) pairs of a hooks file, or None if its shape is not recognised."""
    if not isinstance(data, dict) or not isinstance(data.get("hooks"), dict):
        return None
    out = []
    for event, entries in data["hooks"].items():
        if not isinstance(entries, list):
            return None
        out.extend((event, e) for e in entries)
    return out


def _is_ours(data):
    """Ours only if every command in the file carries MARKER (and there is at least one)."""
    pairs = _entries(data)
    if not pairs:
        return False
    cmds = [c for _, e in pairs for c in _commands(e)]
    return bool(cmds) and all(_has_marker(c) for c in cmds) and all(_commands(e) for _, e in pairs)


def _load(path):
    """(exists, data). Unreadable or invalid JSON gives data=None (treated as foreign)."""
    if not os.path.exists(path):
        return False, None
    try:
        return True, fsutil.read_json(path, None)
    except (ValueError, OSError, UnicodeDecodeError):
        return True, None


def install(python=None):
    path = config_path()
    exists, data = _load(path)
    wanted = build(python)
    empty = exists and data is None and os.path.getsize(path) == 0
    if exists and not empty and not _is_ours(data):
        raise ValueError("%s exists and was not written by lightthink; move it away first" % path)
    if data == wanted:
        return path, None
    backup = fsutil.backup(path)
    fsutil.write_json(path, wanted)
    return path, backup


def uninstall():
    """Delete our file after a backup. The backup is named ``lightthink.json.bak-...``, which
    does not end in ``.json``, so Copilot does not load it as a hooks file."""
    path = config_path()
    exists, data = _load(path)
    if not exists or not _is_ours(data):
        return path, None
    backup = fsutil.backup(path)
    os.remove(path)
    return path, backup


def installed_events():
    exists, data = _load(config_path())
    if not exists or not _is_ours(data):
        return set()
    return {ev for ev, e in _entries(data) if any(_has_marker(c) for c in _commands(e))}

"""Hook installers for AI coding agents other than Claude Code.

Every adapter module in this package follows the same contract, so the CLI can treat them
alike:

    NAME          short id used in ``lightthink install --agent <NAME>`` and in hook modes
    LABEL         human name, e.g. "OpenAI Codex"
    EVENTS        {tool event name: lightthink mode}, modes being think/tick/done/notify/end
    config_path() the user-level file the hooks are written to (honours the tool's own
                  home-folder environment variable, if it has one)
    detect()      True if the tool looks installed (its config folder exists or its
                  command is on PATH); never raises
    install(python=None) -> (path, backup_path_or_None)
                  removes this tool's earlier lightthink entries, then adds one entry per
                  EVENTS item; every other setting and hook is left exactly as it was; the
                  file is backed up with fsutil.backup before it is changed
    uninstall()  -> (path, backup_path_or_None); removes only lightthink's entries
    installed_events() -> set of tool event names that currently carry a lightthink hook

Hook commands come from ``hooks_install.hook_command("<mode>@<NAME>", python)``; hook.py
splits the ``@`` suffix off and prefixes the payload's session id with the agent name.
Entries are recognised as ours by ``hooks_install.MARKER`` in the command text.
"""
import importlib

ADAPTERS = ("codex", "copilot", "gemini", "cursor", "antigravity")


def load(name):
    if name not in ADAPTERS:
        raise KeyError(name)
    return importlib.import_module("lightthink.agents." + name)


def all_adapters():
    return [load(n) for n in ADAPTERS]

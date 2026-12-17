"""The /lightthink slash command, installed as a skill for Claude Code
(~/.claude/skills) and Antigravity (~/.gemini/config/skills). Both apps turn a skill folder
into a /<name> command. In Claude Code the skill switches only the session it runs in
(`switch --session ${CLAUDE_SESSION_ID}`); in Antigravity, which has no session id to pass,
it shows status or flips the all-sessions switch when asked to."""
import os
import shutil
import sys

NAME = "lightthink"
MANAGED = "<!-- managed by lightthink; reinstall with `lightthink install` -->"

DESCRIPTION = (
    "Turn the lightthink Philips Hue effects on or off for this session, or show their "
    "status: the colour animation while a Claude Code session is thinking and the red flash when it "
    "finishes or needs input. Use when the user types /lightthink (optionally with "
    "on, off, toggle or status) or asks to turn the thinking lights on or off."
)

# Claude Code substitutes ${CLAUDE_SESSION_ID} in skill text with the current session's id,
# so the switch affects only the session the command was typed in.
CLAUDE_BODY = """{managed}

# lightthink on/off switch (this session only)

This switches the Hue "thinking lights" on or off for **this Claude Code session only**:
the colour animation while it works and the red flash when it finishes or needs input.
Other sessions keep their lights.

## What to do

1. Pick the action from what the user typed after the command, or what they asked for:
   - `on`, `off` or `status`: use that action.
   - `toggle`, or nothing at all: use `toggle`.
   - If they explicitly ask for **all** sessions, add `--all` instead of `--session ...`.
2. Run exactly this one command in the terminal and wait for it to finish:

   ```
   {cmd} switch <action> --session ${{CLAUDE_SESSION_ID}}
   ```

3. Reply with the line it printed and nothing else. If the command fails, show the error
   and suggest running `{cmd} status`.

Do not run any other command, change any lights or edit any config files.
"""

# Antigravity conversations drive the lights only when its hooks are installed
# (`lightthink install --agent antigravity`); either way there is no per-session switch here.
ANTIGRAVITY_BODY = """{managed}

# lightthink (status and all-sessions switch)

The Hue "thinking lights" show the colour animation while an AI coding session works and
the red flash when it finishes or needs input. Antigravity conversations drive them only if
lightthink's Antigravity hooks are installed. This command can't switch a single session off
from here; in Claude Code, type `/lightthink off` inside that session.

## What to do

1. If the user explicitly asks to turn the lights on or off for **all** sessions, the action
   is `on` or `off` with `--all`. For anything else, including no argument, the action is
   `status`.
2. Run exactly one of these commands in the terminal and wait for it to finish:

   ```
   {cmd} switch status
   {cmd} switch on --all
   {cmd} switch off --all
   ```

3. Reply with the line it printed. If the user wanted a single session switched, add one
   sentence explaining that this is done with `/lightthink` inside that
   Claude Code session. If the command fails, show the error.

Do not run any other command, change any lights or edit any config files.
"""


def cli_command():
    """How the skill should call the CLI: the bare name when it is on PATH (short, and
    allows a simple permission rule), else this interpreter with -m."""
    if shutil.which(NAME):
        return NAME
    py = sys.executable.replace("\\", "/")
    return '"%s" -m lightthink' % py if " " in py else "%s -m lightthink" % py


def _claude_dir():
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    return os.path.join(base, "skills")


def _antigravity_dir():
    return os.path.join(os.path.expanduser("~"), ".gemini", "config", "skills")


def targets():
    """(app label, skills folder, include Claude-only frontmatter). Antigravity is included
    only when it is set up on this computer."""
    out = [("Claude Code", _claude_dir(), True)]
    if os.path.isdir(os.path.dirname(_antigravity_dir())):
        out.append(("Antigravity", _antigravity_dir(), False))
    return out


def render(cmd, claude):
    lines = ["---", "name: " + NAME, "description: >-"]
    words, line = DESCRIPTION.split(), "  "
    for w in words:
        if len(line) + len(w) > 88:
            lines.append(line.rstrip())
            line = "  "
        line += w + " "
    lines.append(line.rstrip())
    if claude:
        lines.append('argument-hint: "[on|off|toggle|status]"')
        if cmd == NAME:
            lines.append("allowed-tools: Bash(%s switch:*)" % NAME)
    lines.append("---")
    body = CLAUDE_BODY if claude else ANTIGRAVITY_BODY
    return "\n".join(lines) + "\n\n" + body.format(managed=MANAGED, cmd=cmd)


def _ours(folder):
    try:
        with open(os.path.join(folder, "SKILL.md"), encoding="utf-8") as f:
            return MANAGED in f.read()
    except OSError:
        return False


def install(cmd=None):
    cmd = cmd or cli_command()
    done = []
    for label, base, claude in targets():
        folder = os.path.join(base, NAME)
        if os.path.exists(folder) and not _ours(folder):
            done.append((label, folder, "skipped: a skill with this name already exists and is not ours"))
            continue
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "SKILL.md"), "w", encoding="utf-8", newline="\n") as f:
            f.write(render(cmd, claude))
        done.append((label, folder, "installed"))
    return done


def uninstall():
    done = []
    for label, base, _ in targets():
        folder = os.path.join(base, NAME)
        if _ours(folder):
            os.remove(os.path.join(folder, "SKILL.md"))
            try:
                os.rmdir(folder)
            except OSError:
                pass  # the user added files there; leave them
            done.append((label, folder))
    return done

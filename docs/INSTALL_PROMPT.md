# Install prompt for Claude Code or Antigravity

Paste everything below the line into Claude Code or Antigravity on the computer you want
to set up. It is tested with a real bridge on Windows; macOS and Linux are covered by the CI tests. If you already have a copy of the
`lightthink` folder (a download, a network share or a USB drive), replace `<SOURCE>` with
its path; otherwise leave `<SOURCE>` as it is and the agent clones the repository.

---

Install the tool **lightthink** on this computer. It makes Philips Hue lights show a
colour animation while a Claude Code session (or another AI coding agent I choose) is
thinking, and flash red when a session finishes or needs me. It also adds a `/lightthink` command to Claude Code and
Antigravity. In Claude Code, that command turns the lights on or off for that one
session.

Source: `<SOURCE>`. If that is still the literal text `<SOURCE>`, get the code with
`git clone https://github.com/brettyandell/lightthink` instead. The source contains
`pyproject.toml`, `src/lightthink/` and `README.md`. Read its `README.md` before you
start.

## Rules
- Bridge application keys are secrets. Never print them in the chat or in logs, and
  never write them anywhere except the tool's own config. Mask them as the first 4
  characters plus `...` if you must refer to one.
- Don't edit `~/.claude/settings.json`, Antigravity's config or any other agent's hook
  or settings file by hand. The tool's own commands change them and back them up first.
- Don't delete or change anything in the source folder, and don't delete any key file I
  provide.
- Stop and ask me whenever a step needs my choice or a physical action (such as pressing
  the bridge's link button). Don't guess.
- If a step fails, show me the error and stop. Don't work around it silently.

## Steps

1. **Put the code in a permanent place.** The hooks run from wherever the tool is
   installed, so it must not live on a share or USB drive that can disappear.
   - Windows: `%USERPROFILE%\lightthink`
   - macOS / Linux: `~/lightthink`

   Clone into that folder, or copy `<SOURCE>` there, excluding `.git`, `__pycache__`
   and `*.egg-info`. If the folder already exists, ask me before replacing it.

2. **Python.** Find Python 3.10 or newer: `python --version` on Windows, `python3
   --version` elsewhere. On macOS, if the stock `python3` is 3.9, look for Homebrew's
   (`/opt/homebrew/bin/python3` on Apple silicon, `/usr/local/bin/python3` on Intel). If
   the newest is 3.9, the lights still work, but the optional MCP step needs 3.10+; tell
   me. If there is no Python 3.9+, stop and tell me how to install one for this OS.

3. **Install the package.**
   - Windows: `python -m pip install -e %USERPROFILE%\lightthink`
   - macOS / Linux, in a venv, because Homebrew and distro Pythons refuse system-wide
     installs: `<python3> -m venv ~/.venvs/lightthink`, then
     `~/.venvs/lightthink/bin/pip install -U pip`, then
     `~/.venvs/lightthink/bin/pip install -e ~/lightthink`.
     From here on, `CTL` means `~/.venvs/lightthink/bin/lightthink`.

   On Windows, `CTL` means `lightthink` if it's on PATH, otherwise
   `python -m lightthink`. Check it works with `CTL --version`.

4. **Run the offline tests** from the installed folder:
   `<python> -m unittest discover -s tests`. Use the venv's python on macOS / Linux.
   Stop if any test fails.

5. **Add the Hue bridge(s).** Ask me which way:
   - **Import existing keys:** I give you a text file with lines like
     `Bridge: Bedroom  IP: 192.168.1.20  Key: <key>`. Run `CTL import-keys <file>`.
   - **Pair fresh:** run `CTL discover` (it needs internet access; if it fails, ask me
     for the bridge's IP address), ask me which bridge(s), then for each one tell me to
     press the round link button on top of it and run `CTL pair --host <ip>` straight
     away. It waits up to 60 seconds. If it times out, ask me to press the button again
     and retry.

   Then run `CTL status` and check that every bridge shows as reachable.

6. **Choose the lights.** Run `CTL groups --bridge <name>` and show me the rooms and
   zones. Ask which one to use on this computer; don't assume it's the same as on
   another one. Then run `CTL use-group "<name or id>" --bridge <name>`. If I want a
   specific set of lights that isn't a room or zone yet, use
   `CTL create-zone "<new zone name>" --lights "<light 1>,<light 2>" --bridge <name> --use`.

7. **Try the effects.** Run `CTL test think`, ask me if the lights are animating, then
   run `CTL test stop`. Run `CTL test alert` and ask me if I saw the red flash.

8. **Install the hooks and the command.** Run `CTL install`. It adds five Claude Code
   hooks (UserPromptSubmit, PostToolUse, Stop, Notification, SessionEnd), backing up
   settings.json first. It also installs the `/lightthink` skill for Claude Code and, if
   Antigravity is set up, for Antigravity. Show me what it printed. Then run
   `CTL switch status`; it should report ON.

   **Other AI coding agents (optional).** Run `CTL agents` and show me which tools it
   lists as detected and the hooks file each would use. Ask me which of them, if any,
   should drive the lights too, and tell me their status from `docs/AI-TOOLS.md`
   (Antigravity tested with its CLI on Windows; Codex, Copilot CLI, Gemini CLI and Cursor unit tests only).
   For the ones I pick, run `CTL install --agent <name>[,<name>...]`, show me what it
   printed, and run `CTL status` to check the hooks are listed for each. If I picked
   Codex, tell me to run `/hooks` in Codex once and approve lightthink's hooks.

9. **Optional: Hue MCP servers.** Ask me whether I want Claude Code and Antigravity to
   get tools for controlling the lights directly. If yes, run `CTL mcp-setup`, adding
   `--python <path to Python 3.10+>` if the default Python is older. Then confirm with
   `claude mcp list`. If Antigravity's MCP config isn't found, tell me where you looked.

10. **Optional: inline dashboard.** Ask me whether I want the live lights dashboard in
    Claude Code. If yes, run `CTL dashboard-setup` (it needs the `claude` CLI on PATH)
    and confirm with `claude mcp list` that `hue-lights` is registered. Tell me that its
    on/off switches are not yet confirmed to work in Claude Desktop; asking Claude in the
    chat to switch a light works.

11. **Report:**
    - where the tool is installed and the path of its config (`CTL config-path`);
    - the bridges, with masked keys, and the chosen lights;
    - which files were changed and where their backups are;
    - the test results.

    Then remind me:
    - start a **new** Claude Code session so the hooks load, and restart Antigravity (and
      any other agent I picked) so it loads its hooks and the command;
    - the lights follow Claude Code sessions, plus the other agents I picked, if any;
      `CTL uninstall --agent <name>` removes an agent's hooks again;
    - `/lightthink off` in a Claude Code session turns them off for that session only.
      `CTL switch off --all` turns them off everywhere, for every agent;
    - if any key file I gave you should be deleted, I'll do that myself.

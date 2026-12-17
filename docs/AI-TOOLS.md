# Other AI coding agents

From 1.1.0, lightthink can drive the lights from AI coding agents other than Claude Code.
Each tool gets the same effects: the thinking animation while it works, and the red flash
when it finishes or needs you (where the tool has an event for that).

The event names, file locations and limitations below come from each tool's official
documentation, read on 2026-12-16. These tools change quickly; if a hook stops firing
after an update, check the tool's own hook docs first.

## Contents

- [Status](#status)
- [Install and remove](#install-and-remove)
- [What is shared between tools](#what-is-shared-between-tools)
- [OpenAI Codex](#openai-codex)
- [GitHub Copilot CLI](#github-copilot-cli)
- [Gemini CLI](#gemini-cli)
- [Cursor](#cursor)
- [Antigravity (CLI and IDE)](#antigravity-cli-and-ide)

## Status

As of 2026-12-16:

| Tool | Status |
| --- | --- |
| Claude Code | Tested |
| Antigravity | Tested: Antigravity CLI 1.5.30 on Windows (IDE not yet) |
| OpenAI Codex | Unit tests only\* |
| GitHub Copilot CLI | Unit tests only\* |
| Gemini CLI | Unit tests only\* |
| Cursor | Unit tests only\* |

\* The tool is not installed on the test machine, so its hooks have only been checked by
the offline test suite, not against the real tool.

## Install and remove

```bash
lightthink agents                          # each tool, whether it's detected, its hooks file
lightthink install --agent codex           # one tool
lightthink install --agent codex,cursor    # several (or repeat --agent)
lightthink install --agent detected        # every tool that looks installed
lightthink install --agent all             # every supported tool
lightthink status                          # hooks per agent
lightthink uninstall --agent codex         # same --agent values as install
```

Values for `--agent`: `claude`, `codex`, `copilot`, `gemini`, `cursor`, `antigravity`,
`all` and `detected`. Without `--agent`, `install` and `uninstall` act on Claude Code
only, exactly as in 1.0.

For every tool, `install` first removes lightthink's earlier entries from that tool's
file, then adds its own; every other setting and hook in the file is left as it was, and
the file is backed up next to itself before it is changed. `uninstall --agent <name>`
removes only lightthink's entries. Start a new session (or restart the tool) after
installing, so it loads the hooks.

## What is shared between tools

- **One set of lights.** Every tool uses the same bridges, room or zone and effects
  settings from lightthink's config.
- **Sessions never collide.** A session id from another tool is prefixed with the tool's
  name, so a Codex session and a Claude Code session with the same id are kept apart. If
  one tool finishes while another is still working, the lights flash and the animation
  resumes, as with two Claude Code sessions.
- **The master switch covers every tool.** `lightthink switch on|off --all` (or
  `lightthink on` / `off`) turns the effects on or off for all of them.
- **The per-session `/lightthink` command is Claude Code only.** Antigravity keeps the
  status / "all" version of the command it had in 1.0. The other tools get no command;
  use the master switch.

## OpenAI Codex

- **File:** `~/.codex/hooks.json` (`%USERPROFILE%\.codex\hooks.json` on Windows), or
  `hooks.json` in `$CODEX_HOME` if that is set.
- **Events:**

  | Codex event | lightthink |
  | --- | --- |
  | `UserPromptSubmit` | think |
  | `PostToolUse` | tick |
  | `Stop` | done (flash) |
  | `PermissionRequest` | notify (flash) |
  | `SessionEnd` | end |
  | `Interrupt` | end (stops the animation, no flash) |

- **Limitations:** Codex asks you to review new hooks before they run, and again whenever
  a hook's command changes (for example after reinstalling from a moved folder). After
  `install`, open Codex, run `/hooks` and approve lightthink's entries.
- **Remove:** `lightthink uninstall --agent codex`.

## GitHub Copilot CLI

- **File:** `~/.copilot/hooks/lightthink.json` (`%USERPROFILE%\.copilot\hooks\lightthink.json`
  on Windows), or `hooks/lightthink.json` under `$COPILOT_HOME` if that is set. Copilot CLI
  loads every `*.json` file in that folder; lightthink writes only its own file and
  touches nothing else there.
- **Events:**

  | Copilot CLI event | lightthink |
  | --- | --- |
  | `userPromptSubmitted` | think |
  | `postToolUse` | tick |
  | `agentStop` | done (flash) |
  | `notification` | notify (flash) |
  | `sessionEnd` | end |

- **Limitations:** this covers the Copilot CLI only. Copilot agent mode in VS Code is not
  covered. On some machines `copilot` on PATH is VS Code's Copilot shim, and detection
  can't tell the two apart.
- **Remove:** `lightthink uninstall --agent copilot` deletes `lightthink.json` after
  backing it up (the backup's name doesn't end in `.json`, so Copilot doesn't load it).

## Gemini CLI

- **File:** the hooks section of `~/.gemini/settings.json`
  (`%USERPROFILE%\.gemini\settings.json` on Windows). The rest of the file is left as it
  was.
- **Events:**

  | Gemini CLI event | lightthink |
  | --- | --- |
  | `BeforeAgent` | think |
  | `AfterTool` | tick |
  | `AfterAgent` | done (flash) |
  | `Notification` | notify (flash) |
  | `SessionEnd` | end |

- **Limitations:** Gemini CLI's documentation says it was replaced by the Antigravity CLI
  on 2026-06-18. This adapter is for installations that still run Gemini CLI.
- **Remove:** `lightthink uninstall --agent gemini`.

## Cursor

- **File:** `~/.cursor/hooks.json` (`%USERPROFILE%\.cursor\hooks.json` on Windows).
- **Events:**

  | Cursor event | lightthink |
  | --- | --- |
  | `beforeSubmitPrompt` | think |
  | `afterShellExecution` | tick |
  | `afterMCPExecution` | tick |
  | `afterFileEdit` | tick |
  | `stop` | done (flash) |
  | `sessionEnd` | end |

- **Limitations:**
  - Cursor has no notification hook, so there is no flash when it asks for input. If a
    turn ends without `stop`, the bridge ends the animation by itself after
    `think_signal_minutes` (10 by default).
  - Forum reports say the Cursor CLI (`cursor-agent`, headless runs) may not run hooks,
    and cloud agents don't run user-level hooks, so the lights follow local editor
    sessions.
- **Remove:** `lightthink uninstall --agent cursor`.

## Antigravity (CLI and IDE)

- **File:** `~/.gemini/config/hooks.json` (`%USERPROFILE%\.gemini\config\hooks.json` on
  Windows), under the name `lightthink`.
- **Events:**

  | Antigravity event | lightthink |
  | --- | --- |
  | `PreInvocation` | think |
  | `PostToolUse` | tick |
  | `Stop` | done (flash) |

- **Limitations:**
  - Antigravity has no prompt-submit event, so the animation starts on `PreInvocation`.
  - There is no session-end or notification event: no flash when it asks for input, and
    if a turn ends without `Stop`, the bridge ends the animation by itself after
    `think_signal_minutes` (10 by default).
  - Tested 2026-12-16 with Antigravity CLI 1.5.30 on Windows: `PreInvocation`,
    `PostToolUse` and `Stop` fire, with the conversation id in the payload. The CLI accepts
    a `matcher` with nested hooks only for tool events; `PreInvocation` and `Stop` take the
    command entry directly, which is what lightthink writes. If the file has a mistake,
    the CLI skips it and logs the reason in `~/.gemini/antigravity-cli/log/`.
  - The IDE reads the same file but was not tried. A forum report says hooks didn't fire
    in Antigravity IDE 1.107 on Windows.
  - This is separate from the `/lightthink` skill and the MCP servers that 1.0 already
    installed in Antigravity; those are unchanged.
- **Remove:** `lightthink uninstall --agent antigravity`.

## Windows note

**Claude Desktop and the config folder.** Claude Desktop for Windows is a packaged app, so
the config that a Claude Code session inside it writes to `%APPDATA%\lightthink` really
lives in `%LOCALAPPDATA%\Packages\Claude_*\LocalCache\Roaming\lightthink`, which other
tools can't see at `%APPDATA%`. When the real `%APPDATA%\lightthink` has no config,
lightthink uses that package folder, so Antigravity, Codex and the rest share the same
lights and switch. `lightthink config-path` shows which folder is in use.

Hook commands start with the quoted path of your Python interpreter. Antigravity runs hooks
through `cmd.exe`, so its hooks start with `call` to keep a path with spaces intact; Copilot
CLI's PowerShell form starts with `&`. Codex, Gemini CLI and Cursor have not been run on
Windows yet: if one of them shows an error about a path that is cut off at a space, please open
an issue with the tool's version.

<p align="center">
  <img src=".github/assets/lightthink-banner.png" alt="lightthink: quiet light while your assistant thinks" width="100%">
</p>


<div align="center">

[![ci](https://github.com/brettyandell/lightthink/actions/workflows/ci.yml/badge.svg)](https://github.com/brettyandell/lightthink/actions/workflows/ci.yml)
![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-2563EB?style=flat-square&labelColor=131722)
![Dependencies: none](https://img.shields.io/badge/dependencies-none-0F766E?style=flat-square&labelColor=131722)
![Hue MCP servers](https://img.shields.io/badge/Hue-MCP_servers-6D28D9?style=flat-square&labelColor=131722)
[![License: MIT](https://img.shields.io/badge/license-MIT-334155?style=flat-square&labelColor=0B0D12)](LICENSE)

</div>

lightthink makes Philips Hue lights animate while Claude Code and other AI coding agents
are thinking, and flash red when a session finishes or needs you.

<p align="center">
  <img src=".github/assets/lightthink-lights-demo.svg" alt="Six lights alternate between blue, violet, cyan and teal, out of phase, then flash red once and return to normal" width="100%">
</p>

## Contents

- [What it does](#what-it-does)
- [Requirements](#requirements)
- [Setup](#setup)
- [The lightthink command](#the-lightthink-command)
- [Other AI coding agents](#other-ai-coding-agents)
- [Hue MCP servers](#hue-mcp-servers)
- [Inline lights dashboard](#inline-lights-dashboard)
- [Configuration](#configuration)
- [How it works](#how-it-works)
- [Known limitations](#known-limitations)
- [Development](#development)

## What it does

- **Thinking:** when you send a prompt, each light in the chosen room or zone alternates
  between two colours (blue, violet, cyan, teal), out of phase with its neighbours.
- **Needs you:** when a session finishes (`Stop`) or asks for input (`Notification`),
  the whole group flashes red once and returns to exactly how it was.
- **Several sessions:** if one session finishes while another is still working, the
  lights flash and then the animation resumes.

The effects use the bridge's own CLIP v2 `signaling` feature. The bridge plays the
effect and restores each light's previous state itself, so lightthink never saves or
rewrites your colours. A flash is a single request, and no background process stays
running.

<p align="center">
  <img src=".github/assets/lightthink-how-it-works.svg" alt="How it works: your agent's prompt hook starts the animation, tool calls keep it alive, and the done or notify hook flashes red once and restores every light" width="100%">
</p>

## Requirements

- A Philips Hue Bridge with CLIP v2 (the square Bridge v2).
- Claude Code, or one of the [other AI coding agents](#other-ai-coding-agents). The
  `/lightthink` command can also be installed in Antigravity.
- Python 3.9 or newer for the hooks. The optional `mcp-setup` step needs Python 3.10+.
- No third-party Python packages: standard library only.

**Tested platform:** Windows with a Hue Bridge v2. macOS and Linux are covered by the CI
test suite (Python 3.9 to 3.13; 3.10 to 3.13 on Linux) but have not been tried against a real bridge.

## Setup

To have an agent do it for you, paste [docs/INSTALL_PROMPT.md](docs/INSTALL_PROMPT.md)
into Claude Code or Antigravity on the computer you want to set up. It asks before each
choice and before you press the link button.

Get the code and keep the folder somewhere permanent: the hooks run from it.

```bash
git clone https://github.com/brettyandell/lightthink
```

### Windows

```bash
python -m pip install -U pip     # editable installs need pip 21.3+
python -m pip install -e C:\path\to\lightthink
# if `lightthink` is not found afterwards, use `python -m lightthink` instead
```

### macOS and Linux

Homebrew and distro Pythons refuse system-wide pip installs, so use a venv:

```bash
python3 -m venv ~/.venvs/lightthink
~/.venvs/lightthink/bin/pip install -U pip        # editable installs need pip 21.3+
~/.venvs/lightthink/bin/pip install -e ~/lightthink
# then use ~/.venvs/lightthink/bin/lightthink (or put that folder on PATH)
```

### Then, on any OS

```bash
# add a bridge: pair with it (press the link button when asked)...
lightthink discover                      # uses the Philips discovery service (needs internet)
lightthink pair --host 192.168.1.20      # optional: --name bedroom, --wait 60
#   ...or import keys you already have, one line per bridge:
#   Bridge: Bedroom  IP: 192.168.1.20  Key: <application key>
lightthink import-keys /path/to/hue-keys.txt
#   ...or add one bridge with a key read from a file or stdin:
#   lightthink add-bridge --host 192.168.1.20 --name bedroom --key-file key.txt
lightthink bridges                       # list configured bridges (keys masked)

# choose the lights (any room or zone; or build a zone from named lights)
lightthink groups --bridge bedroom
lightthink use-group "Desk Lights" --bridge bedroom
#   lightthink create-zone "Desk" --lights "Desk Left,Desk Right" --use

# try it, then hook it into Claude Code
lightthink test think
lightthink test stop
lightthink test alert
lightthink install      # hooks + the /lightthink command (Claude Code)
lightthink status
```

<p align="center">
  <img src=".github/assets/lightthink-terminal-install.png" alt="Terminal: lightthink install --agent claude,codex,antigravity installs the hooks and the /lightthink command and prints where each went" width="720">
</p>

`--bridge` can be left out when only one bridge is configured. `install` accepts
`--settings PATH` (default `~/.claude/settings.json`), `--python PATH` (the interpreter
the hooks run with; default the current one) and `--no-skills`.

Start a new Claude Code session after `install`: running sessions keep the hooks they
loaded at start.

`uninstall` (also takes `--settings`) removes only lightthink's hooks, leaves other hooks
alone, and stops any running effect. Every change to `settings.json` is backed up next to
it first, and symlinks and file permissions are kept. If you move or delete the folder,
the hooks quietly do nothing; run `install` again from the new location.

## The lightthink command

`install` also adds a `/lightthink` slash command to Claude Code (`~/.claude/skills`)
and, if it's set up, Antigravity (`~/.gemini/config/skills`).

**In Claude Code, it affects only the session you type it in.** Other sessions keep
their animation and flash.

```text
/lightthink          toggle this session
/lightthink off      this session neither animates nor flashes
/lightthink on
/lightthink status
```

The skill passes the session's id (`${CLAUDE_SESSION_ID}`) to
`lightthink switch <action> --session <id>`. If that session was the only one working,
its running animation stops at once. A session's off setting is forgotten when the
session ends (`SessionEnd`); a stale one is cleared after at most a week, the next time a
session is switched off. In Claude Code the command is pre-allowed when `lightthink` is on
PATH; otherwise Claude Code asks once.

**In Antigravity**, the command shows the status, and switches every session on or off
only if you explicitly ask for "all". It has no per-session mode there. Other agents get
no command; use the master switch below.

**All sessions at once** (the master switch): `lightthink switch on|off|toggle --all`,
or the shortcuts `lightthink on`, `off` and `toggle`. `lightthink switch status` shows
the master switch and how many sessions are off individually.

Use `install --no-skills` to skip the command. `uninstall` removes it, but leaves alone
a skill of the same name that it didn't create.

## Other AI coding agents

From 1.1.0, the same lights can follow OpenAI Codex, GitHub Copilot CLI, Gemini CLI,
Cursor and Antigravity as well as Claude Code:

```bash
lightthink agents                          # each tool, detected or not, and its hooks file
lightthink install --agent codex,cursor    # or repeat --agent; also: all, detected, claude
lightthink uninstall --agent codex
```

<p align="center">
  <img src=".github/assets/lightthink-terminal-agents.png" alt="Terminal: lightthink agents lists Claude Code, Codex, Copilot CLI, Gemini CLI, Cursor and Antigravity with whether each is detected and its hooks file" width="720">
</p>

Without `--agent`, `install` and `uninstall` act on Claude Code only, as in 1.0. Sessions
from different tools never collide, and `lightthink switch on|off --all` covers every
tool; the per-session `/lightthink` command stays Claude Code only.

| Tool | Status (2026-12-16) |
| --- | --- |
| Claude Code | Tested |
| Antigravity | Tested: Antigravity CLI 1.5.30 on Windows (IDE not yet) |
| Codex, Copilot CLI, Gemini CLI, Cursor | Unit tests only\* |

\* The tool is not installed on the test machine.

Each tool's hooks file, event mapping, limitations (some have no "needs you" event) and
removal steps are in [docs/AI-TOOLS.md](docs/AI-TOOLS.md).

## Hue MCP servers

Optional: give Claude Code and Antigravity tools for controlling the lights directly.

```bash
lightthink mcp-setup            # --python /path/to/python3.10+ if needed
```

This creates a venv in the config folder, installs
[huemcp](https://pypi.org/project/huemcp/) (pinned to `mcp<2`, since huemcp uses the v1
FastMCP API), and registers one server per bridge (`hue-<bridge>`) with Claude Code (user
scope) and Antigravity (`~/.gemini/config/mcp_config.json`, backed up first, or
`--antigravity-config PATH`). Use `--no-claude` or `--no-antigravity` to skip either.
Both of those configs then hold the bridge keys too.

## Inline lights dashboard

```bash
lightthink dashboard-setup     # registers the hue-lights MCP server with Claude Code
```

<p align="center">
  <img src=".github/assets/lightthink-dashboard.png" alt="The inline dashboard: two bridges with rooms and a zone, each light with its colour, brightness and an on/off switch (demo data)" width="720">
</p>
<p align="center"><sub>Demo data. The view as it renders inline in Claude.</sub></p>

This needs the `claude` CLI on PATH. `--python PATH` picks the interpreter the server
runs with.

In a new Claude Code session, ask for your Hue lights dashboard, or have Claude call
`hue_lights_dashboard`. In a host that renders MCP App views, an inline view opens in the
chat, laid out like the Hue app:

- every bridge, with its rooms and then its zones as cards; each card is tinted with the
  colours of its lit lights;
- every light, with its current colour, brightness, an "Unreachable" label when the
  bridge can't reach it, and an animated on/off switch;
- a switch for each room and zone.

The state is live. The server keeps one event-stream connection to each bridge, so
changes from the Hue app, a wall switch or an automation reach it within moments, and the
view re-reads the state about once a second while it is on screen. If a bridge stops
answering, its section shows "Offline" within about 90 seconds, even when no events are
coming in, and it reconnects with backoff.

**How it is built.** Inline views run sandboxed and can't reach the network, so the view
never talks to a bridge or sees a key. It is an
[MCP App](https://modelcontextprotocol.io): it asks the host to read
`ui://hue-lights/state.json` from lightthink's MCP server, which holds the keys and the
live state. A switch is sent through the first channel the host allows: a
`hue_set_light` tool call, or a one-time command resource
(`ui://hue-lights/cmd/<token>/...`, accepted only from a view this server rendered). A
refusal from the bridge is final, a command that times out is never re-sent through
another channel, and the view never posts to the chat by itself: if neither channel
works, it shows an "Ask Claude to do it" button. `hue_set_light` is also available to
Claude in the conversation, which is the dependable way to switch lights today (see
[Known limitations](#known-limitations)).

Each channel's use is counted in `dashboard-diag.log` in the config folder, so you can
check from outside whether a view is live.

## Configuration

`lightthink config-path` prints the config file location:

- **Windows:** `%APPDATA%\lightthink\config.json`
- **macOS:** `~/Library/Application Support/lightthink/config.json`
- **Linux:** `~/.config/lightthink/config.json` (or `$XDG_CONFIG_HOME/lightthink/`)

`LIGHTTHINK_HOME` overrides the folder. Hooks only see it if it is set where Claude Code
starts, not just in a terminal.

The top-level `enabled` key is the master switch (`lightthink on` / `off`). Settings
under `effects`; only the ones you change are written to the file, so improved defaults
reach you later:

| Key | Default | Meaning |
| --- | --- | --- |
| `think_enabled` | `true` | the thinking animation |
| `alert_enabled` | `true` | the red flash |
| `think_pairs` | blue/violet, cyan/teal, ... | CIE xy colour pairs; light N uses pair N mod count |
| `alert_color` | `[0.675, 0.322]` | red, CIE xy |
| `flash_ms` | `1000` | flash length; the bridge rounds up to whole seconds |
| `think_signal_minutes` | `10` | see below |
| `timeout_s` | `1.5` | per-request timeout, see below |
| `unreachable_skip_s` | `60` | see below |

- `think_signal_minutes`: the animation ends by itself after this long unless a tool call
  refreshes it, so an interrupted turn can't leave it running for long.
- `timeout_s`: a hook never retries a fresh connection, so this is the most a Stop hook
  waits on a missing bridge.
- `unreachable_skip_s`: after a failed connection, hooks skip the bridge for this long,
  so there's no delay when you're away from home.

**The config file holds bridge application keys in plain text.** On macOS and Linux it
is owner-only (mode 600). Anyone with a key can control that bridge's lights.

Hook problems never interrupt Claude Code. Errors, including ones the bridge reports, go
to `hook.log` in the config folder.

## How it works

`install` adds five hooks to Claude Code, each running `hook.py` in one mode (other
agents map their own events onto the same modes; see [docs/AI-TOOLS.md](docs/AI-TOOLS.md)):

- **`UserPromptSubmit` (think):** marks the session working; a detached worker sends one
  `alternating` signal per light, paced at 10 per second.
- **`PostToolUse` (tick):** keeps the session marked working (and revives one that paused
  longer than `think_signal_minutes`, for example at a permission prompt), and refreshes
  the animation before the bridge-side signal expires. A local check with no network.
- **`Stop` (done):** marks the session done; one `on_off_color` request flashes the group,
  which also replaces the animation. If another session is still working, a worker
  restarts the animation after the flash.
- **`Notification` (notify):** the same flash; the animation resumes if a session is
  working.
- **`SessionEnd` (end):** forgets the session; stops the animation if nobody is working,
  without a flash.

Every done, notify and end bumps a generation stamp. A worker that started earlier checks
it before and after each light and stops, so an animation can't be restarted after the
last session's flash.

Each hook runs through a one-line `python -I -S -c` launcher (absolute interpreter path,
no `site` import) that only runs `hook.py` if it still exists. Without that, a missing
file would make Python exit with code 2, which Claude Code treats as "block the prompt".
`-I` (isolated mode) keeps the project Claude Code has open off Python's import path, so
a `json.py` or `ssl.py` in some repo can never run inside a hook. Hooks never print,
because `UserPromptSubmit` output becomes model context.

**Timings,** measured on the tested setup (Windows, Hue Bridge v2 BSB002 over Wi-Fi):
the `think` hook returns in about 165 ms, `tick` in about 155 ms (mostly Python
startup), and the `done` hook, from process start to the bridge accepting the flash,
takes about 370 ms, mostly the TLS handshake. With the bridge unreachable, the first Stop
waits `timeout_s` and later ones take about 210 ms.

## Known limitations

- **Dashboard switches in Claude Desktop are not confirmed working.** The desktop app
  does not relay a view's tool calls, so the `hue_set_light` channel is unavailable to the
  view there. The command-resource fallback is designed for that case but has not yet
  been confirmed to switch lights in Claude Desktop. Until it is, ask Claude in the
  conversation to switch a light, or use the Hue app.
- **The dashboard view only renders while the session is on screen in the desktop
  app.** It is not a background panel.
- **Other AI coding agents:** Antigravity's hooks were tested with Antigravity CLI 1.5.30 on
  Windows (the IDE uses the same file but was not tried); Codex, Copilot CLI, Gemini CLI and
  Cursor are covered by unit tests only.
  Cursor and Antigravity have no notification event, so no flash when they need you. See [docs/AI-TOOLS.md](docs/AI-TOOLS.md).
- **macOS and Linux** are covered by CI tests only, not by use with a real bridge.
- `discover` uses the Philips discovery service, so it needs internet access. Without it,
  pass the bridge's address to `pair --host`.

## Development

```bash
python -m unittest discover -s tests     # offline, no bridge needed
```

See [CONTRIBUTING.md](CONTRIBUTING.md), [CHANGELOG.md](CHANGELOG.md) and the
[security policy](.github/SECURITY.md). More docs are listed in [docs/](docs/README.md).

## License

[MIT](LICENSE).

Not affiliated with Philips, Signify, Anthropic, OpenAI, GitHub, Google or Cursor
(Anysphere); all product names are trademarks of their owners.

<sub>Created by <a href="https://github.com/brettyandell">Brett Yandell</a></sub>

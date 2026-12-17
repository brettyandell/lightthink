# Changelog

All notable changes to lightthink are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.1.0] - 2026-12-16

### Added

- **Other AI coding agents.** The thinking animation and red flash can now follow OpenAI
  Codex, GitHub Copilot CLI, Gemini CLI, Cursor and Antigravity as well as Claude
  Code. Each tool's hooks go in its own user-level file (`~/.codex/hooks.json`,
  `~/.copilot/hooks/lightthink.json`, `~/.gemini/settings.json`, `~/.cursor/hooks.json`,
  `~/.gemini/config/hooks.json`), backed up first, with every other hook left alone. Event
  mappings and limitations are in [docs/AI-TOOLS.md](docs/AI-TOOLS.md).
- `install --agent` and `uninstall --agent` with `claude`, `codex`, `copilot`, `gemini`,
  `cursor`, `antigravity`, `all` or `detected` (repeatable or a comma list).
- `lightthink agents` lists each supported tool, whether it is detected, and its hooks
  file.
- Status of each tool as of 2026-12-16: Claude Code tested; Antigravity tested with its CLI 1.5.30 on Windows (IDE not tried);
  Codex, Copilot CLI, Gemini CLI and Cursor covered by unit tests only (not installed on
  the test machine).

### Changed

- `status` shows the installed hooks per agent.
- Session ids from other tools are prefixed with the tool's name, so sessions from
  different tools never collide. The master switch (`lightthink switch on|off --all`)
  covers every tool; the per-session `/lightthink` command stays Claude Code only.
- `install` and `uninstall` without `--agent` still act on Claude Code only, as in 1.0.0.

### Fixed

- On Windows, tools other than Claude Desktop now find the config that Claude Desktop's
  packaged app keeps in its own `LocalCache` folder, so they share the same lights.
- Antigravity hooks for `PreInvocation` and `Stop` use the flat command entry the
  Antigravity CLI requires; the nested form was rejected.
- Uninstalling the Claude Code hooks no longer drops an empty, unrelated event list
  from `settings.json`.

## [1.0.0] - 2026-12-16

First public release. lightthink was previously developed privately; this is the
first version published on GitHub.

### Added

- **Thinking animation.** A `UserPromptSubmit` hook makes each light in the chosen room
  or zone alternate between two colours, out of phase with its neighbours. A
  `PostToolUse` hook keeps it alive during long turns and revives it after a pause.
- **Red flash.** When a session finishes (`Stop`) or needs input (`Notification`), the
  group flashes red once and returns to exactly how it was. If another session is still
  working, the animation resumes after the flash. `SessionEnd` forgets the session and
  stops the animation when nobody is working.
- **Bridge-side effects.** All effects use the Hue bridge's CLIP v2 `signaling` feature
  (`alternating`, `on_off_color`), so the bridge plays them and restores each light's
  state itself. No background process stays running.
- **Bridge setup.** `discover`, `pair` (link button), `import-keys`, `add-bridge`,
  `bridges`, `groups`, `use-group` and `create-zone`. A different bridge never silently
  replaces a stored key.
- **Hook install.** `install` / `uninstall` edit Claude Code's `settings.json` with a
  backup, keep symlinks and permissions, and leave other hooks alone. Hooks run through an
  isolated `python -I -S` launcher, never print, and never block Claude Code.
- **Per-session `/lightthink` slash command** for Claude Code (affects only the session it
  is typed in) and Antigravity (status, or all sessions on explicit request). The master
  switch is `lightthink switch on|off|toggle --all`.
- **Optional Hue MCP servers.** `lightthink mcp-setup` installs
  [huemcp](https://pypi.org/project/huemcp/) in its own venv and registers one
  `hue-<bridge>` server per bridge with Claude Code and Antigravity.
- **Live inline Hue dashboard.** `lightthink dashboard-setup` registers the `hue-lights`
  MCP App server with Claude Code. The `hue_lights_dashboard` view shows every bridge,
  room, zone and light with live state from the bridge event stream, and switches lights
  through `hue_set_light` or a one-time command resource, in hosts that render MCP App
  views (see Known limitations in the README). The view never sees a key.
- **Diagnostics.** `test think|stop|alert`, `status`, `config-path`, and logs (`hook.log`,
  `dashboard-diag.log`) in the config folder.
- Standard library only; hooks need Python 3.9+, `mcp-setup` needs 3.10+. Tested with a real
  bridge on Windows; macOS and Linux are covered by the CI tests.

[1.1.0]: https://github.com/brettyandell/lightthink/releases/tag/v1.1.0
[1.0.0]: https://github.com/brettyandell/lightthink/releases/tag/v1.0.0

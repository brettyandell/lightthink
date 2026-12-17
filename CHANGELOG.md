# Changelog

All notable changes to lightthink are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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

[1.0.0]: https://github.com/brettyandell/lightthink/releases/tag/v1.0.0

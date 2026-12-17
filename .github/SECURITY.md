# Security Policy

## Reporting a vulnerability

Please report security issues privately through
[GitHub security advisories](https://github.com/brettyandell/lightthink/security/advisories/new)
("Report a vulnerability" on the repository's Security tab). Please don't open a public
issue for a security problem.

Include what you found, how to reproduce it, and which version and OS you used. You'll
get a reply as soon as possible.

## Supported versions

Only the latest release receives security fixes.

## Things to know

- **`config.json` holds Hue bridge application keys in plain text.** Anyone with a key
  can control that bridge's lights. On macOS and Linux the file is owner-only (mode
  600); on Windows it is protected only by your user profile's permissions.
- `lightthink mcp-setup` also writes the keys into the Claude Code and Antigravity MCP
  configs.
- Never paste keys, `config.json` or unredacted logs into issues or pull requests. If a
  key leaks, pair again with the bridge to get a new key and remove the old one.

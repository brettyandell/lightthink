"""Config file handling. Standard library only (the hook runs under ``python -S``)."""
import os
import re
import sys

from lightthink import fsutil

APP = "lightthink"

DEFAULT_EFFECTS = {
    "think_enabled": True,
    "alert_enabled": True,
    # Pairs of CIE xy colours. Light N alternates between the two colours of pair N % len(pairs),
    # so neighbouring lights are out of phase.
    "think_pairs": [
        [[0.167, 0.04], [0.27, 0.10]],   # blue   <-> violet
        [[0.15, 0.25], [0.20, 0.45]],    # cyan   <-> teal
        [[0.27, 0.10], [0.167, 0.04]],   # violet <-> blue
        [[0.20, 0.45], [0.15, 0.25]],    # teal   <-> cyan
    ],
    "alert_color": [0.675, 0.322],       # red
    "flash_ms": 1000,
    # The bridge ends the animation by itself after this long unless a tool call in a
    # working session refreshes it, so an interrupted turn can't leave it running for long.
    # Also the age after which a session with no activity counts as abandoned.
    "think_signal_minutes": 10,
    # Per-request timeout. Hooks never retry a fresh connection, so this is also the most a
    # Stop hook can wait on a missing bridge; after a failure the bridge is skipped for
    # ``unreachable_skip_s`` so later hooks don't wait at all.
    "timeout_s": 1.5,
    "unreachable_skip_s": 60,
}

_KEY_RE = re.compile(r"[A-Za-z0-9_-]{20,}")


def config_dir():
    override = os.environ.get("LIGHTTHINK_HOME")
    if override:
        return override
    if os.name == "nt":
        base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Roaming")
        if not os.path.isfile(os.path.join(base, APP, "config.json")):
            packaged = _claude_desktop_dir()
            if packaged:
                return packaged
    elif sys.platform == "darwin":
        base = os.path.join(os.path.expanduser("~"), "Library", "Application Support")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, APP)


def _claude_desktop_dir():
    """Claude Desktop for Windows is a packaged (MSIX) app: files that a Claude Code session
    inside it writes under %APPDATA% really land in the package's LocalCache folder, and only
    packaged processes see them at %APPDATA%. Other tools (Antigravity, Codex, a plain
    terminal) look in the real %APPDATA% and find nothing. If the real folder has no config
    but exactly one Claude package folder does, use that one, so every tool shares it."""
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        return None
    import glob

    found = [os.path.dirname(c) for c in glob.glob(os.path.join(
        local, "Packages", "Claude_*", "LocalCache", "Roaming", APP, "config.json"))]
    return found[0] if len(found) == 1 else None


def config_path():
    return os.path.join(config_dir(), "config.json")


def empty():
    return {"version": 1, "enabled": True, "bridges": {}, "lights": None, "effects": dict(DEFAULT_EFFECTS)}


def is_enabled(cfg):
    """The master switch (`switch on|off`): when off, hooks do nothing at all."""
    return cfg.get("enabled", True) is not False


def load():
    cfg = fsutil.read_json(config_path(), None)
    if cfg is None:
        return empty()
    if not isinstance(cfg, dict):
        raise ValueError("config file %s is not a JSON object" % config_path())
    cfg.setdefault("version", 1)
    cfg.setdefault("enabled", True)
    cfg.setdefault("bridges", {})
    cfg.setdefault("lights", None)
    saved = dict(cfg.get("effects") or {})
    saved.pop("think_max_minutes", None)  # replaced by think_signal_minutes in 0.2
    effects = dict(DEFAULT_EFFECTS)
    effects.update(saved)
    cfg["effects"] = effects
    return cfg


def save(cfg):
    """Atomic write; the file holds bridge keys, so it is owner-only on POSIX."""
    d = config_dir()
    os.makedirs(d, mode=0o700, exist_ok=True)
    out = dict(cfg)
    # Store only effect settings the user changed, so improved defaults reach them later.
    out["effects"] = {k: v for k, v in (cfg.get("effects") or {}).items() if DEFAULT_EFFECTS.get(k) != v}
    return fsutil.write_json(config_path(), out, secret=True)


def slug(name):
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return s or "bridge"


def mask(key):
    return (key[:4] + "...") if key else "(none)"


def valid_key(key):
    return bool(key) and bool(_KEY_RE.fullmatch(key))


_KEY_LINE = re.compile(r"Bridge:\s*(?P<name>.+?)\s+IP:\s*(?P<ip>[0-9A-Za-z.:%\[\]-]+)\s+Key:\s*(?P<key>\S+)", re.I)


def parse_key_file(text):
    """Parse lines like ``Bridge: Living Room  IP: 192.168.1.21  Key: abc...``."""
    found = []
    for line in text.splitlines():
        m = _KEY_LINE.search(line)
        if m:
            found.append({"name": m.group("name").strip(), "host": m.group("ip"), "key": m.group("key")})
    return found

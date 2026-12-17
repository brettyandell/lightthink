"""Careful file helpers for files we do not own (settings.json, mcp_config.json) and
files holding secrets (config.json)."""
import json
import os
import shutil
import time


def read_text(path):
    """Read a text file that may be UTF-8 (with or without BOM) or UTF-16 with BOM."""
    with open(path, "rb") as f:
        raw = f.read()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    return raw.decode("utf-8-sig")


def read_json(path, default):
    """Load JSON; a missing or empty file gives ``default``."""
    try:
        text = read_text(path)
    except FileNotFoundError:
        return default
    if not text.strip():
        return default
    return json.loads(text)


def backup(path, tag="lightthink"):
    """Copy ``path`` to a backup name that never overwrites an earlier backup."""
    if not os.path.exists(path):
        return None
    base = "%s.bak-%s-%s" % (path, tag, time.strftime("%Y%m%d-%H%M%S"))
    candidate, n = base, 1
    while os.path.exists(candidate):
        n += 1
        candidate = "%s-%d" % (base, n)
    shutil.copy2(path, candidate)
    return candidate


def write_json(path, data, secret=False):
    """Atomic write that keeps a symlinked target a symlink and keeps the target's mode.
    ``secret`` files are created readable by the owner only (POSIX) from the first byte."""
    real = os.path.realpath(path)
    os.makedirs(os.path.dirname(real) or ".", exist_ok=True)
    tmp = real + ".tmp"
    try:
        os.remove(tmp)  # a leftover from a crash could have a looser mode; never reuse it
    except FileNotFoundError:
        pass
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600 if secret else 0o666)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        if os.name != "nt":
            if secret:
                os.chmod(tmp, 0o600)
            elif os.path.exists(real):
                shutil.copymode(real, tmp)
        os.replace(tmp, real)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    return real

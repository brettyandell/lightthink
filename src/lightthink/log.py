"""Tiny append-only log for hook errors (hooks must never print or fail)."""
import os
import time

from lightthink import config

MAX_BYTES = 64 * 1024


def path():
    return os.path.join(config.config_dir(), "hook.log")


def write(message):
    try:
        p = path()
        os.makedirs(os.path.dirname(p), exist_ok=True)
        if os.path.exists(p) and os.path.getsize(p) > MAX_BYTES:
            os.replace(p, p + ".1")
        with open(p, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), message))
    except Exception:
        pass

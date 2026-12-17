"""Small shared state files in the config folder, used to keep concurrent hook
processes from undoing each other.

- generation: bumped by every Stop/Notification/SessionEnd. A worker carries the generation
  that was current when its hook ran; if it changes, the worker stops sending animation.
- anim: when a worker last started the bridge-side animation successfully.
- anim-pending: a hook spawned a worker; suppresses duplicate spawns briefly, but expires on
  its own if that worker never succeeds (bridge away, aborted), so ticks can try again.
- refresh-<bucket>: an exclusive claim so parallel tool-call ticks start one worker, not many.
- unreachable-<host>: a recent connection failure, so later hooks skip the bridge instead
  of each waiting for a timeout (laptop away from home).

On Windows, replacing a file fails while another process has it open, so writes retry
briefly; a failed state write must never stop a flash, so callers treat writes as best effort.
"""
import os
import re
import time

from lightthink import config

PENDING_S = 45.0


def _path(name):
    return os.path.join(config.config_dir(), name)


def _write(name, text):
    d = config.config_dir()
    os.makedirs(d, exist_ok=True)
    tmp = _path(name) + ".%d.tmp" % os.getpid()
    with open(tmp, "w") as f:
        f.write(text)
    for attempt in range(40):
        try:
            os.replace(tmp, _path(name))
            return
        except PermissionError:
            time.sleep(0.005 * (attempt + 1) if attempt < 10 else 0.05)
    try:
        os.remove(tmp)
    finally:
        raise PermissionError("could not update %s (file kept busy)" % _path(name))


def _read(name):
    try:
        with open(_path(name)) as f:
            return f.read().strip()
    except OSError:
        return ""


def _remove(name):
    try:
        os.remove(_path(name))
    except OSError:
        pass


def _age(name):
    try:
        return time.time() - float(_read(name) or "nan")
    except ValueError:
        return float("inf")


# generation --------------------------------------------------------------

def generation():
    return _read("generation")


def bump_generation():
    _write("generation", "%d-%d" % (time.time_ns(), os.getpid()))


# animation bookkeeping ---------------------------------------------------

def mark_anim():
    _write("anim", repr(time.time()))
    _remove("anim-pending")


def anim_age():
    a = _age("anim")
    return a if a == a else float("inf")  # NaN (missing) -> inf


def clear_anim():
    _remove("anim")
    _remove("anim-pending")


def mark_pending():
    _write("anim-pending", repr(time.time()))


def pending():
    a = _age("anim-pending")
    return a == a and a < PENDING_S


def claim(name, bucket_s=60):
    """Exclusive claim for this time bucket: True for exactly one caller."""
    d = config.config_dir()
    os.makedirs(d, exist_ok=True)
    bucket = int(time.time() // bucket_s)
    path = _path("%s-%d" % (name, bucket))
    try:
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
    except FileExistsError:
        return False
    for old in os.listdir(d):
        if old.startswith(name + "-") and old != os.path.basename(path):
            try:
                os.remove(os.path.join(d, old))
            except OSError:
                pass
    return True


# bridge reachability -----------------------------------------------------

def _host_file(host):
    return "unreachable-" + re.sub(r"[^A-Za-z0-9.-]", "_", host)


def recently_unreachable(host, window_s):
    try:
        return time.time() - os.path.getmtime(_path(_host_file(host))) < window_s
    except OSError:
        return False


def mark_unreachable(host):
    _write(_host_file(host), repr(time.time()))


def clear_unreachable(host):
    _remove(_host_file(host))

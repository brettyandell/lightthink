"""Light effects, all run by the bridge itself through CLIP v2 ``signaling``.

The bridge plays the signal and restores each light's previous state when the signal
ends or is replaced, so nothing here has to remember or restore colours.
"""
import math
import time

MAX_SIGNAL_MS = 65534000  # CLIP v2 upper bound for signaling duration
MIN_GAP_S = 0.1           # keep per-light commands at or under ~10/s, as Philips recommends
NO_SIGNAL = {"signaling": {"signal": "no_signal", "duration": 0}}


def _xy(p):
    return {"x": float(p[0]), "y": float(p[1])}


def signal_ms(effects):
    return int(min(MAX_SIGNAL_MS, max(60000, float(effects["think_signal_minutes"]) * 60000)))


def think_start(bridge, lights, effects, should_continue=None, duration_ms=None):
    """Start the thinking animation: each light alternates between its colour pair.

    ``should_continue`` is checked before and after every light. If it turns false after a
    light was set, that light is stopped again: a Stop flash may have landed between the
    check and the request, and the animation must not outlive it. ``duration_ms`` caps the
    bridge-side length (default: think_signal_minutes). Bridge-reported problems for one
    light (e.g. an unreachable bulb) are collected; connection failures abort the loop and
    propagate, so the caller can mark the bridge unreachable. Returns (errors, completed)."""
    from lightthink.bridge import HueError

    pairs = effects["think_pairs"]
    duration = signal_ms(effects) if duration_ms is None else int(min(MAX_SIGNAL_MS, max(1000, duration_ms)))
    errors = []
    last = 0.0
    for i, lid in enumerate(lights["light_ids"]):
        gap = MIN_GAP_S - (time.monotonic() - last)
        if gap > 0:
            time.sleep(gap)
        if should_continue is not None and not should_continue():
            return errors, False
        last = time.monotonic()
        a, b = pairs[i % len(pairs)]
        try:
            errors += bridge.put("light", lid, {
                "signaling": {"signal": "alternating", "duration": duration,
                              "colors": [{"xy": _xy(a)}, {"xy": _xy(b)}]},
            })
        except HueError as e:  # one bad light must not stop the others
            errors.append({"description": "%s: %s" % (lid, e)})
        if should_continue is not None and not should_continue():
            try:
                bridge.put("light", lid, NO_SIGNAL)
            except Exception:
                pass
            return errors, False
    return errors, True


def stop(bridge, lights):
    """End any signal on the group; the bridge restores the previous state."""
    return bridge.put("grouped_light", lights["grouped_light"], NO_SIGNAL)


def flash(bridge, lights, effects):
    """One request: flash the whole group in the alert colour, then the bridge restores it.
    This also replaces a running thinking animation."""
    return bridge.put("grouped_light", lights["grouped_light"], {
        "signaling": {"signal": "on_off_color", "duration": int(effects["flash_ms"]),
                      "colors": [{"xy": _xy(effects["alert_color"])}]},
    })


def flash_seconds(effects):
    """How long to wait before restarting the animation after a flash. The bridge rounds
    signal durations up, so allow an extra second."""
    return math.ceil(effects["flash_ms"] / 1000.0) + 1

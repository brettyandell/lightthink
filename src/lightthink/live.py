"""Live model of every light on every configured bridge, for the inline dashboard.

Each bridge gets one background thread that loads the full state (lights, rooms, zones,
devices, Zigbee connectivity), then follows the bridge's CLIP v2 event stream
(``/eventstream/clip/v2``) so the model changes within moments of a light changing, whether
from this dashboard, the Hue app, a wall switch or an automation. A full reload runs every
few minutes and after any add/delete event, so nothing drifts.

Standard library only.
"""
import http.client
import json
import math
import socket
import ssl
import threading
import time

from lightthink.bridge import Bridge, HueError

FULL_RELOAD_S = 300
RECONNECT_S = (2, 5, 15, 30, 60)
LOAD_TIMEOUT_S = 3.0     # connect / request timeout for loads and the stream's connect
STREAM_IDLE_S = 90.0     # an open stream with no traffic this long gets a liveness check
CMD_WAIT_S = 4.0         # how long a switch waits for another switch to the same bridge


class QuietStream(Exception):
    """The event stream is connected but has had no traffic for a while."""


def _xy_to_rgb(x, y, bri=100.0):
    """CIE xy + brightness -> sRGB, as Philips documents it (gamut clipping simplified)."""
    if y <= 0:
        return (255, 255, 255)
    z = 1.0 - x - y
    Y = 1.0
    X = (Y / y) * x
    Z = (Y / y) * z
    r = X * 1.656492 - Y * 0.354851 - Z * 0.255038
    g = -X * 0.707196 + Y * 1.655397 + Z * 0.036152
    b = X * 0.051713 - Y * 0.121364 + Z * 1.011530
    rgb = []
    for c in (r, g, b):
        c = max(c, 0.0)
        c = 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055
        rgb.append(c)
    m = max(rgb) or 1.0
    return tuple(int(round(255 * c / m)) for c in rgb)


def _mirek_to_rgb(mirek):
    """Colour temperature (mirek) -> approximate sRGB (Tanner Helland's fit)."""
    k = max(1000.0, min(40000.0, 1e6 / max(mirek, 1))) / 100.0
    if k <= 66:
        r = 255.0
        g = 99.4708025861 * math.log(k) - 161.1195681661
        b = 0.0 if k <= 19 else 138.5177312231 * math.log(k - 10) - 305.0447927307
    else:
        r = 329.698727446 * (k - 60) ** -0.1332047592
        g = 288.1221695283 * (k - 60) ** -0.0755148492
        b = 255.0
    return tuple(int(max(0, min(255, v))) for v in (r, g, b))


def light_rgb(light):
    """The colour a light is showing (or would show when switched on)."""
    color = light.get("color") or {}
    ct = light.get("color_temperature") or {}
    if ct.get("mirek_valid") and ct.get("mirek"):  # the bridge says it's in white (temperature) mode
        return _mirek_to_rgb(ct["mirek"])
    if color.get("xy"):
        return _xy_to_rgb(color["xy"]["x"], color["xy"]["y"])
    if ct.get("mirek"):
        return _mirek_to_rgb(ct["mirek"])
    return (255, 214, 160)  # dimmable white bulb: warm white


def _merge(dst, src):
    for k, v in src.items():
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            _merge(dst[k], v)
        else:
            dst[k] = v


class BridgeFeed:
    """State of one bridge, kept current by a background thread."""

    def __init__(self, key, cfg, on_change):
        self.key = key
        self.name = cfg.get("name") or key
        self.host = cfg["host"]
        self.app_key = cfg["key"]
        self.on_change = on_change
        self.lock = threading.RLock()
        self.lights = {}        # rid -> light resource (merged with events)
        self.groups = []        # rooms and zones
        self.device_of = {}     # light rid -> device rid
        self.conn_status = {}   # device rid -> zigbee status
        self.online = False
        self.error = ""
        self.loaded_at = 0.0
        self._last_reload = 0.0
        self._failures = 0
        self._stream_up = False
        self._cmd = Bridge(self.host, self.app_key, timeout=4)
        self._cmd_lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="hue-%s" % key, daemon=True)

    def start(self):
        self._thread.start()

    # loading ---------------------------------------------------------------

    def load(self):
        b = Bridge(self.host, self.app_key, timeout=LOAD_TIMEOUT_S)
        try:
            lights = b.get("light")
            devices = b.get("device")
            rooms = b.get("room")
            zones = b.get("zone")
            zigbee = b.get("zigbee_connectivity")
        finally:
            b.close()
        device_lights = {d["id"]: [s["rid"] for s in d.get("services", []) if s.get("rtype") == "light"]
                         for d in devices}
        groups = []
        for rtype, items in (("room", rooms), ("zone", zones)):
            for g in items:
                ids = []
                for c in g.get("children", []):
                    if c.get("rtype") == "light":
                        ids.append(c["rid"])
                    elif c.get("rtype") == "device":
                        ids += device_lights.get(c["rid"], [])
                gl = [s["rid"] for s in g.get("services", []) if s.get("rtype") == "grouped_light"]
                groups.append({"id": g["id"], "type": rtype, "name": g.get("metadata", {}).get("name", "?"),
                               "archetype": g.get("metadata", {}).get("archetype", ""),
                               "grouped_light": gl[0] if gl else None, "light_ids": ids})
        groups.sort(key=lambda g: (g["type"] != "room", g["name"].lower()))
        with self.lock:
            self.lights = {l["id"]: l for l in lights}
            self.device_of = {l["id"]: (l.get("owner") or {}).get("rid") for l in lights}
            self.conn_status = {(z.get("owner") or {}).get("rid"): z.get("status") for z in zigbee}
            self.groups = groups
            self.loaded_at = self._last_reload = time.time()
            self.online, self.error = True, ""
        self.on_change()

    # event stream ------------------------------------------------------------

    def _apply(self, events):
        changed = reload = False
        with self.lock:
            for ev in events:
                kind = ev.get("type")
                if kind in ("add", "delete"):
                    reload = True
                    continue
                if kind != "update":
                    continue
                for item in ev.get("data", []):
                    rtype, rid = item.get("type"), item.get("id")
                    if rtype == "light" and rid in self.lights:
                        _merge(self.lights[rid], {k: v for k, v in item.items() if k not in ("id", "type", "owner")})
                        changed = True
                    elif rtype == "zigbee_connectivity":
                        owner = (item.get("owner") or {}).get("rid")
                        if owner and "status" in item:
                            self.conn_status[owner] = item["status"]
                            changed = True
                    elif rtype in ("room", "zone") and "children" in item:
                        reload = True
                    elif rtype in ("room", "zone", "light") and "metadata" in item:
                        reload = True
        if reload:
            # A failed reload must not be lost: it propagates, breaks the stream, and the
            # run loop reloads before reconnecting.
            self.load()
        elif changed:
            self.on_change()

    def _stream(self):
        """Follow the bridge's server-sent event stream until it breaks. Raises QuietStream
        when an established stream has had no traffic for STREAM_IDLE_S; anything else
        (connect timeout, refusal, closed stream) is a real failure."""
        conn = http.client.HTTPSConnection(self.host, 443, context=ssl._create_unverified_context(),
                                           timeout=LOAD_TIMEOUT_S)
        try:
            conn.connect()
            conn.sock.settimeout(STREAM_IDLE_S)  # short connect, long quiet reads
            conn.request("GET", "/eventstream/clip/v2",
                         headers={"hue-application-key": self.app_key, "Accept": "text/event-stream"})
            resp = conn.getresponse()
            if resp.status != 200:
                raise HueError("event stream refused (HTTP %d)" % resp.status)
            self._stream_up = True  # connected and accepted: a later read timeout is just quiet
            data_lines = []
            while not self._stop.is_set():
                try:
                    raw = resp.readline()  # decodes chunked transfer encoding, unlike resp.fp
                except socket.timeout:
                    raise QuietStream()
                if not raw:
                    raise ConnectionError("event stream closed by the bridge")
                self._failures = 0  # the stream is delivering: reset the reconnect backoff
                line = raw.decode("utf-8", "replace").rstrip("\r\n")
                if line.startswith("data:"):
                    data_lines.append(line[5:].strip())
                elif line == "" and data_lines:
                    try:
                        events = json.loads("".join(data_lines))
                    except ValueError:
                        events = []
                    data_lines = []
                    self._apply(events)
                if time.time() - self._last_reload > FULL_RELOAD_S:
                    self.load()
        finally:
            conn.close()

    def _alive(self):
        """Cheap check that the bridge still answers (unauthenticated)."""
        try:
            Bridge(self.host, timeout=3).public_config()
            return True
        except Exception:
            return False

    def _run(self):
        need_load = True
        while not self._stop.is_set():
            self._stream_up = False
            try:
                if need_load or time.time() - self._last_reload > FULL_RELOAD_S:
                    self.load()
                    need_load = False
                self._stream()
            except QuietStream:
                # No events for a while is normal at night; make sure the bridge is still there.
                if self._alive():
                    if time.time() - self._last_reload > 60:
                        need_load = True  # cover anything missed while reconnecting
                    continue
                self._mark_offline("bridge stopped answering")
                need_load = True
                self._backoff()
            except Exception as e:  # keep going: the bridge may come back
                self._mark_offline("%s: %s" % (type(e).__name__, e))
                need_load = True
                self._backoff()

    def _mark_offline(self, error):
        with self.lock:
            self.online = False
            self.error = error
        self.on_change()

    def _backoff(self):
        delay = RECONNECT_S[min(self._failures, len(RECONNECT_S) - 1)]
        self._failures += 1
        self._stop.wait(delay)

    # commands ------------------------------------------------------------------

    def set_on(self, rtype, rid, on):
        """Switch one light (rtype 'light') or a whole room/zone ('grouped_light')."""
        if not self._cmd_lock.acquire(timeout=CMD_WAIT_S):
            # Fail fast instead of queueing past the view's own timeout.
            raise HueError("the bridge is busy with another switch; try again")
        try:
            try:
                errors = self._cmd.put(rtype, rid, {"on": {"on": bool(on)}})
            except Exception:
                self._cmd.close()
                raise
        finally:
            self._cmd_lock.release()
        if errors:
            raise HueError("; ".join(str(e.get("description", e)) for e in errors))
        # Reflect it at once; the event stream confirms it moments later.
        if rtype == "light":
            with self.lock:
                if rid in self.lights:
                    self.lights[rid].setdefault("on", {})["on"] = bool(on)
            self.on_change()

    # snapshot ------------------------------------------------------------------

    def snapshot(self):
        with self.lock:
            lights = {}
            for rid, l in self.lights.items():
                status = self.conn_status.get(self.device_of.get(rid))
                r, g, b = light_rgb(l)
                lights[rid] = {
                    "name": (l.get("metadata") or {}).get("name", "?"),
                    "archetype": (l.get("metadata") or {}).get("archetype", ""),
                    "on": bool((l.get("on") or {}).get("on")),
                    "bri": round((l.get("dimming") or {}).get("brightness", 100)),
                    "rgb": [r, g, b],
                    "reachable": status in (None, "connected"),
                }
            return {"key": self.key, "name": self.name, "online": self.online, "error": self.error,
                    "groups": [dict(g) for g in self.groups], "lights": lights}

    def find_light(self, name):
        with self.lock:
            for rid, l in self.lights.items():
                if (l.get("metadata") or {}).get("name", "").lower() == name.lower():
                    return rid
        return None

    def find_group(self, name):
        with self.lock:
            for g in self.groups:
                if g["name"].lower() == name.lower() or g["id"] == name:
                    return g
        return None


class LiveHome:
    """All bridges together, with a version number that moves on every change."""

    def __init__(self, bridges):
        self.version = 0
        self._vlock = threading.Lock()
        self.feeds = {k: BridgeFeed(k, b, self._bump) for k, b in bridges.items()}

    def _bump(self):
        with self._vlock:
            self.version += 1

    def start(self):
        for f in self.feeds.values():
            f.start()

    def wait_loaded(self, timeout=6.0):
        end = time.time() + timeout
        while time.time() < end:
            if all(f.loaded_at or f.error for f in self.feeds.values()):
                return
            time.sleep(0.05)

    def snapshot(self):
        return {"at": int(time.time() * 1000), "version": self.version,
                "bridges": [f.snapshot() for f in self.feeds.values()]}

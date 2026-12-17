"""MCP App server: a live Philips Hue dashboard shown inline in Claude.

Run with ``python -I -S .../dashboard_mcp.py`` (stdio JSON-RPC). It keeps a live model of
every light on every configured bridge (see live.py) and serves:

  tool      hue_lights_dashboard   shows the view inline (ui://hue-lights/view.html)
  tool      hue_set_light          switch a light or a whole room/zone on or off
  tool      hue_lights_state       the view's data feed (app-only)
  resource  ui://hue-lights/view.html    the view, with the current state embedded
  resource  ui://hue-lights/state.json   the live state, re-read by the view ~1/s
  resource  ui://hue-lights/cmd/...      a switch command, for hosts that relay a view's
                                         resources/read but not its tools/call

Inline views run sandboxed and can't reach the network, so everything goes through the
host to this server: the view never sees bridge keys. Each request channel the view uses is
counted in dashboard-diag.log in the config folder, so whether the view is live (and how it
switches lights) can be checked from this side.
"""
import json
import os
import secrets
import sys
import threading
import time
import urllib.parse

_PKG_PARENT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PKG_PARENT not in sys.path:
    sys.path.insert(0, _PKG_PARENT)

from lightthink import config, live  # noqa: E402
from lightthink.bridge import HueError  # noqa: E402

from lightthink import __version__ as VERSION  # noqa: E402
VIEW_URI = "ui://hue-lights/view.html"
DATA_URI = "ui://hue-lights/state.json"
CMD_PREFIX = "ui://hue-lights/cmd/"
EVT_PREFIX = "ui://hue-lights/evt/"   # the view's own input and switch events, for the diag log
VIEW_MIME = "text/html;profile=mcp-app"
PROTOCOLS = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"]
VIEW_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dashboard_view.html")

TOKEN = secrets.token_urlsafe(18)  # only a view this process rendered can send commands
_out_lock = threading.Lock()
_home = None
_home_lock = threading.Lock()


# diagnostics ---------------------------------------------------------------

_diag = {}
_diag_lock = threading.Lock()


def diag(channel, ok=True, note="", always=False):
    """Count a channel; write a log line on its first hit, on a failure, every 30 s, or always."""
    path = os.path.join(config.config_dir(), "dashboard-diag.log")
    with _diag_lock:
        c = _diag.setdefault(channel, {"n": 0, "fail": 0, "logged": 0.0})
        c["n"] += 1
        if not ok:
            c["fail"] += 1
        now = time.time()
        if always or c["n"] == 1 or not ok or now - c["logged"] > 30:
            c["logged"] = now
            try:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                if os.path.exists(path) and os.path.getsize(path) > 256 * 1024:
                    os.replace(path, path + ".1")
                with open(path, "a", encoding="utf-8") as f:
                    f.write(json.dumps({"t": time.strftime("%Y-%m-%d %H:%M:%S"), "pid": os.getpid(), "ch": channel,
                                        "n": c["n"], "fail": c["fail"], "ok": ok, "note": note[:200]}) + "\n")
            except OSError:
                pass


def channel_summary():
    with _diag_lock:
        return ", ".join("%s %d" % (k, v["n"]) for k, v in _diag.items()) or "none yet"


# live model ------------------------------------------------------------------

def home():
    global _home
    with _home_lock:
        if _home is None:
            cfg = config.load()
            _home = live.LiveHome(cfg.get("bridges") or {})
            _home.start()
            _home.wait_loaded(6)
        return _home


def snapshot_text():
    return json.dumps(home().snapshot(), separators=(",", ":"))


def summary():
    snap = home().snapshot()
    lines = []
    for b in snap["bridges"]:
        lights = b["lights"]
        on = sum(1 for l in lights.values() if l["on"] and l["reachable"])
        unr = sum(1 for l in lights.values() if not l["reachable"])
        state = "online" if b["online"] else "OFFLINE (%s)" % b["error"]
        lines.append("%s bridge: %s, %d lights, %d on, %d unreachable" % (b["name"], state, len(lights), on, unr))
        for g in b["groups"]:
            if g["type"] == "room":
                n_on = sum(1 for i in g["light_ids"] if lights.get(i, {}).get("on") and lights[i]["reachable"])
                lines.append("  %s: %d of %d on" % (g["name"], n_on, len(g["light_ids"])))
    return "\n".join(lines) or "No bridges configured. Run `lightthink pair` first."


# switching -------------------------------------------------------------------

class NotFound(Exception):
    pass


def parse_on(value):
    """Only a real boolean (or an explicit on/off/true/false word) may switch a light."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lower() in ("on", "true"):
        return True
    if isinstance(value, str) and value.strip().lower() in ("off", "false"):
        return False
    raise HueError("`on` must be true or false (got %r)" % (value,))


def set_light(on, bridge=None, light=None, group=None):
    """Switch a light (by id or name) or a room/zone (by id or name). Returns a message."""
    h = home()
    feeds = [h.feeds[bridge]] if bridge in h.feeds else list(h.feeds.values())
    if bridge and bridge not in h.feeds:
        raise HueError("no bridge named %r (have: %s)" % (bridge, ", ".join(h.feeds)))
    if not light and not group:
        raise HueError("say which light or group to switch")
    for f in feeds:
        if light:
            rid = light if light in f.lights else f.find_light(light)
            if rid:
                f.set_on("light", rid, on)
                name = (f.lights.get(rid, {}).get("metadata") or {}).get("name", rid)
                return "%s (%s) switched %s" % (name, f.name, "on" if on else "off")
        else:
            g = f.find_group(group)
            if g and g["grouped_light"]:
                f.set_on("grouped_light", g["grouped_light"], on)
                return "%s %s (%s) switched %s" % (g["type"], g["name"], f.name, "on" if on else "off")
    raise HueError("no %s named %r" % ("light" if light else "room or zone", light or group))


def run_command_uri(uri):
    """ui://hue-lights/cmd/<token>/<bridge>/<light|group>/<id>/<on|off>/<nonce>"""
    parts = [urllib.parse.unquote(p) for p in uri[len(CMD_PREFIX):].split("/")]
    if len(parts) < 5 or not secrets.compare_digest(parts[0], TOKEN):
        raise HueError("invalid or expired command; reopen the dashboard")
    _, bridge, kind, rid, state = parts[:5]
    if state not in ("on", "off") or kind not in ("light", "group"):
        raise HueError("malformed command")
    on = state == "on"
    if kind == "light":
        return set_light(on, bridge=bridge, light=rid)
    return set_light(on, bridge=bridge, group=rid)


def record_view_event(uri):
    """ui://hue-lights/evt/<token>/<name>/<detail>/<nonce>: log what the view saw (a click, a
    channel error), so a switch that never leaves the view still leaves a trace."""
    parts = [urllib.parse.unquote(p) for p in uri[len(EVT_PREFIX):].split("/")]
    if len(parts) < 2:
        raise HueError("invalid or expired view event")
    log_view_event(parts[0], parts[1], parts[2] if len(parts) > 2 else "")


def log_view_event(token, name, detail=""):
    """Write one view event to the diag log, unthrottled. The token proves it came from a view
    this process rendered."""
    if not isinstance(token, str) or not secrets.compare_digest(token, TOKEN):
        raise HueError("invalid or expired view event")
    name = "".join(ch for ch in str(name or "") if ch.isalnum() or ch in "-_.")[:32] or "event"
    diag("view " + name, note=str(detail or "")[:200], always=True)


# MCP surface -----------------------------------------------------------------

TOOLS = [
    {
        "name": "hue_lights_dashboard",
        "title": "Hue lights",
        "description": ("Show the live Philips Hue dashboard inline in the chat: every light on every configured bridge, "
                        "grouped by room and zone, with its current colour and an on/off switch per light and per "
                        "room or zone. The view keeps itself up to date. Call it when the user asks to see or control "
                        "their lights in a dashboard."),
        "inputSchema": {"type": "object", "properties": {}},
        "_meta": {"ui": {"resourceUri": VIEW_URI}, "ui/resourceUri": VIEW_URI},
    },
    {
        "name": "hue_set_light",
        "title": "Switch a Hue light",
        "description": ("Switch one Philips Hue light, or a whole room or zone, on or off. Give `light` (name or id) or "
                        "`group` (room or zone name or id), and optionally `bridge` (e.g. bedroom, living-room)."),
        "inputSchema": {"type": "object", "properties": {
            "on": {"type": "boolean"},
            "light": {"type": "string", "description": "light name or id"},
            "group": {"type": "string", "description": "room or zone name or id"},
            "bridge": {"type": "string", "description": "bridge short name; omit to search all"},
        }, "required": ["on"]},
        # Visible to the conversation and to the Hue lights view, which switches lights with it.
        "_meta": {"ui": {"visibility": ["model", "app"]}},
    },
    {
        "name": "hue_view_event",
        "title": "Hue lights view diagnostics",
        "description": "Diagnostics from the Hue lights inline view (its clicks and errors). Not for the conversation.",
        "inputSchema": {"type": "object", "properties": {
            "token": {"type": "string"},
            "name": {"type": "string"},
            "detail": {"type": "string"},
        }, "required": ["token", "name"]},
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "hue_lights_state",
        "title": "Hue lights data feed",
        "description": "Data feed for the Hue lights inline view. The view reads it itself; not for the conversation.",
        "inputSchema": {"type": "object", "properties": {}},
        "_meta": {"ui": {"resourceUri": DATA_URI, "visibility": ["app"]}},
    },
]


def text_result(text, is_error=False):
    r = {"content": [{"type": "text", "text": text}]}
    if is_error:
        r["isError"] = True
    return r


def call_tool(name, args):
    if name == "hue_lights_dashboard":
        diag("view-tool")
        return text_result(summary() + "\n(view data requests so far: %s)" % channel_summary())
    if name == "hue_lights_state":
        diag("tool-state")
        return text_result(snapshot_text())
    if name == "hue_view_event":
        try:
            log_view_event(args.get("token"), args.get("name"), args.get("detail"))
        except HueError as e:
            return text_result(str(e), is_error=True)
        return text_result("ok")
    if name == "hue_set_light":
        diag("tool-set")
        try:
            on = parse_on(args.get("on"))
            return text_result(set_light(on, args.get("bridge"), args.get("light"), args.get("group")))
        except Exception as e:  # any failure is a definite "no" from this server, not a lost message
            diag("tool-set", ok=False, note=str(e))
            return text_result("Couldn't switch it: %s" % e, is_error=True)
    raise AssertionError("unreachable")


def render_view():
    with open(VIEW_FILE, encoding="utf-8") as f:
        html = f.read()
    boot = {"state": home().snapshot(), "token": TOKEN, "dataUri": DATA_URI, "viewUri": VIEW_URI,
            "cmdPrefix": CMD_PREFIX, "evtPrefix": EVT_PREFIX, "version": VERSION}
    block = json.dumps(boot, separators=(",", ":")).replace("<", "\\u003c")
    return html.replace("<!--HUE_BOOT-->", '<script type="application/json" id="hue-boot">%s</script>' % block)


def handle(method, params):
    if method == "initialize":
        asked = (params or {}).get("protocolVersion")
        return {"protocolVersion": asked if asked in PROTOCOLS else "2025-06-18",
                "capabilities": {"tools": {}, "resources": {}},
                "serverInfo": {"name": "hue-lights", "title": "Hue lights", "version": VERSION},
                "instructions": "Live Philips Hue dashboard, shown inline with hue_lights_dashboard; "
                                "hue_set_light switches a light or room."}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": TOOLS}
    if method == "resources/list":
        return {"resources": [{"uri": VIEW_URI, "name": "Hue lights", "mimeType": VIEW_MIME,
                               "description": "Live Philips Hue dashboard.", "_meta": {"ui": {"prefersBorder": False}}}]}
    if method == "resources/templates/list":
        # Declared so hosts that only relay a view's reads of declared ui:// resources still
        # pass switch commands through. Commands carry a per-process token from the view.
        return {"resourceTemplates": [{
            "uriTemplate": CMD_PREFIX + "{token}/{bridge}/{kind}/{id}/{state}/{nonce}",
            "name": "Hue lights switch command",
            "description": "Used by the Hue lights view to switch a light or room. Not for the conversation.",
            "mimeType": "application/json",
        }, {
            "uriTemplate": EVT_PREFIX + "{token}/{name}/{detail}/{nonce}",
            "name": "Hue lights view event",
            "description": "Used by the Hue lights view to report its own events for diagnostics. Not for the conversation.",
            "mimeType": "application/json",
        }]}
    if method == "resources/read":
        uri = (params or {}).get("uri", "")
        if uri == VIEW_URI:
            diag("res-view")
            return {"contents": [{"uri": VIEW_URI, "mimeType": VIEW_MIME, "text": render_view(),
                                  "_meta": {"ui": {"prefersBorder": False}}}]}
        if uri == DATA_URI:
            diag("res-data")
            return {"contents": [{"uri": DATA_URI, "mimeType": "application/json", "text": snapshot_text()}]}
        if uri.startswith(CMD_PREFIX):
            try:
                msg = run_command_uri(uri)
                diag("res-cmd")
                body = {"ok": True, "message": msg}
            except Exception as e:  # a definite answer: the view must not retry on another channel
                diag("res-cmd", ok=False, note=str(e))
                body = {"ok": False, "error": str(e)}
            return {"contents": [{"uri": uri, "mimeType": "application/json", "text": json.dumps(body)}]}
        if uri.startswith(EVT_PREFIX):
            try:
                record_view_event(uri)
                body = {"ok": True}
            except HueError as e:
                body = {"ok": False, "error": str(e)}
            return {"contents": [{"uri": uri, "mimeType": "application/json", "text": json.dumps(body)}]}
        raise NotFound("Resource not found: %s" % uri)
    raise NotImplementedError("Method not found: %s" % method)


def send(msg):
    data = json.dumps(msg, separators=(",", ":"))
    with _out_lock:
        sys.stdout.write(data + "\n")
        sys.stdout.flush()


def serve(line):
    try:
        req = json.loads(line)
    except ValueError:
        return
    if not isinstance(req, dict):
        return
    rid, method, params = req.get("id"), req.get("method"), req.get("params") or {}
    if isinstance(method, str):
        # Every method name is counted once per channel, so a click that never reaches this
        # server shows up as a missing entry rather than a silent failure.
        diag("rpc " + method[:40])
    if rid is None or not isinstance(method, str):
        return  # notifications
    try:
        if method == "tools/call":
            if params.get("name") not in {t["name"] for t in TOOLS}:
                send({"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": "Unknown tool"}})
                return
            result = call_tool(params.get("name"), params.get("arguments") or {})
        else:
            result = handle(method, params)
        send({"jsonrpc": "2.0", "id": rid, "result": result})
    except NotFound as e:
        send({"jsonrpc": "2.0", "id": rid, "error": {"code": -32002, "message": str(e)}})
    except NotImplementedError as e:
        send({"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": str(e)}})
    except Exception as e:  # never let one request kill the server
        send({"jsonrpc": "2.0", "id": rid, "error": {"code": -32603, "message": "%s: %s" % (type(e).__name__, e)}})


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stdin.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    # Requests run on worker threads so a slow bridge command never blocks state reads.
    for line in sys.stdin:
        if line.strip():
            threading.Thread(target=serve, args=(line,), daemon=True).start()


if __name__ == "__main__":
    main()

"""lightthink command line."""
import argparse
import os
import subprocess
import sys
import time

from lightthink import __version__, agents, config, effects, fsutil, hooks_install
from lightthink.bridge import Bridge, HueError, discover, pair


class CliError(Exception):
    pass


def _client(cfg, name):
    b = cfg["bridges"][name]
    return Bridge(b["host"], b["key"], timeout=max(3.0, float(cfg["effects"].get("timeout_s", 1.5))))


def _pick_bridge(cfg, name):
    bridges = cfg["bridges"]
    if name:
        if name not in bridges:
            raise CliError("no bridge named %r (have: %s)" % (name, ", ".join(bridges) or "none"))
        return name
    if len(bridges) == 1:
        return next(iter(bridges))
    if not bridges:
        raise CliError("no bridges configured; run `pair` or `import-keys` first")
    raise CliError("several bridges configured; pass --bridge (%s)" % ", ".join(bridges))


def _lights(cfg):
    lights = cfg.get("lights")
    if not lights or lights.get("bridge") not in cfg["bridges"]:
        raise CliError("no light group selected; run `use-group` first")
    return lights


def add_bridge(cfg, name, host, key, info=None):
    """Store a bridge without ever silently replacing a different bridge's key.

    Same bridge (matching bridge id, or matching host when the id is unknown) -> its entry
    is updated in place. A different bridge whose name gives the same short name gets a
    numbered name instead (bedroom-2). Returns (short_name, message)."""
    if not config.valid_key(key):
        raise CliError("that does not look like a Hue application key")
    if info is None:
        try:
            info = Bridge(host, timeout=4).public_config() or {}
        except Exception:
            info = {}
    bridge_id = info.get("bridgeid")
    for existing, b in cfg["bridges"].items():
        stored_id = b.get("bridge_id")
        if bridge_id and stored_id:
            same = stored_id == bridge_id
        else:
            # One side doesn't know the id (older config, or the bridge didn't answer):
            # fall back to the address.
            same = b.get("host") == host
        if same:
            b.update({"host": host, "key": key, "bridge_id": bridge_id or stored_id})
            msg = "updated existing bridge %r" % existing
            if name and config.slug(name) != existing:
                msg += " (kept its name; it was not renamed to %r)" % config.slug(name)
            return existing, msg
    base = config.slug(name or info.get("name") or host)
    short, n = base, 1
    while short in cfg["bridges"]:
        n += 1
        short = "%s-%d" % (base, n)
    cfg["bridges"][short] = {"host": host, "key": key, "name": name or info.get("name") or short,
                             "bridge_id": bridge_id}
    msg = "saved as bridge %r" % short
    if short != base:
        msg += " (%r was already used by another bridge; pass --name to choose)" % base
    return short, msg


# commands -----------------------------------------------------------------

def cmd_discover(args):
    try:
        found = discover()
    except Exception as e:
        raise CliError("discovery failed (it needs internet access): %s; use --host with `pair`" % e)
    if not found:
        print("no bridges found")
    for b in found:
        name = "?"
        try:
            name = Bridge(b["host"], timeout=4).public_config().get("name", "?")
        except Exception:
            pass
        print("%-16s %-22s %s" % (b["host"], name, b["id"]))
    return 0


def cmd_pair(args):
    cfg = config.load()  # fail now, not after the link button was pressed
    host = args.host
    if not host:
        found = discover()
        if len(found) != 1:
            raise CliError("found %d bridges; pass --host (see `discover`)" % len(found))
        host = found[0]["host"]
    print("Press the round link button on the bridge at %s now (waiting up to %ds)..." % (host, args.wait))
    key = pair(host, wait_s=args.wait)
    try:
        name, msg = add_bridge(cfg, args.name, host, key)
        path = config.save(cfg)
    except Exception as e:
        raise CliError("paired, but the key could not be saved (%s). %s" % (e, _rescue_key(args.name or host, host, key)))
    print("paired; %s in %s" % (msg, path))
    return 0


def _rescue_key(name, host, key):
    """A freshly paired key must not be lost: save it where `import-keys` can read it back,
    trying several folders; print it only as the last resort."""
    import re
    import tempfile

    line = "Bridge: %s  IP: %s  Key: %s\n" % (name, host, key)
    fname = "recovered-hue-key-%s.txt" % re.sub(r"[^A-Za-z0-9.-]", "_", host)
    for folder in (config.config_dir(), os.path.expanduser("~"), tempfile.gettempdir()):
        path = os.path.join(folder, fname)
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(line)
            return "The key was written to %s; run `import-keys` on it later, then delete it." % path
        except OSError:
            continue
    print("WARNING: could not write the key to any file. Copy this line somewhere private:\n" + line,
          file=sys.stderr)
    return "The key was printed above."


def cmd_import_keys(args):
    entries = config.parse_key_file(fsutil.read_text(args.file))
    if not entries:
        raise CliError("no 'Bridge: <name> IP: <ip> Key: <key>' lines found in %s" % args.file)
    cfg = config.load()
    for e in entries:
        name, msg = add_bridge(cfg, e["name"], e["host"], e["key"])
        print("%s: %s (%s, key %s)" % (e["name"], msg, e["host"], config.mask(e["key"])))
    print("saved to %s" % config.save(cfg))
    return 0


def cmd_add_bridge(args):
    key = (fsutil.read_text(args.key_file) if args.key_file else sys.stdin.readline()).strip()
    if not key:
        raise CliError("no key given")
    cfg = config.load()
    name, msg = add_bridge(cfg, args.name, args.host, key)
    print("%s; saved to %s" % (msg, config.save(cfg)))
    return 0


def cmd_bridges(args):
    cfg = config.load()
    if not cfg["bridges"]:
        print("no bridges configured")
    for name, b in cfg["bridges"].items():
        print("%-14s %-16s key %s" % (name, b["host"], config.mask(b.get("key"))))
    return 0


def _groups(client):
    """Rooms and zones with their light ids and grouped_light id."""
    light_names = {l["id"]: l.get("metadata", {}).get("name", l["id"]) for l in client.get("light")}
    device_lights = {}
    for d in client.get("device"):
        device_lights[d["id"]] = [s["rid"] for s in d.get("services", []) if s.get("rtype") == "light"]
    out = []
    for rtype in ("room", "zone"):
        for g in client.get(rtype):
            ids = []
            for c in g.get("children", []):
                if c.get("rtype") == "light":
                    ids.append(c["rid"])
                elif c.get("rtype") == "device":
                    ids += device_lights.get(c["rid"], [])
            gl = [s["rid"] for s in g.get("services", []) if s.get("rtype") == "grouped_light"]
            out.append({"type": rtype, "id": g["id"], "name": g.get("metadata", {}).get("name", g["id"]),
                        "grouped_light": gl[0] if gl else None, "light_ids": ids,
                        "light_names": [light_names.get(i, i) for i in ids]})
    return out


def cmd_groups(args):
    cfg = config.load()
    name = _pick_bridge(cfg, args.bridge)
    for g in _groups(_client(cfg, name)):
        print("[%s] %s  (%d lights)  id=%s" % (g["type"], g["name"], len(g["light_ids"]), g["id"]))
        for n in g["light_names"]:
            print("      - " + n)
    return 0


def cmd_use_group(args):
    cfg = config.load()
    name = _pick_bridge(cfg, args.bridge)
    groups = _groups(_client(cfg, name))
    by_id = [g for g in groups if g["id"] == args.group]
    match = by_id or [g for g in groups if g["name"].lower() == args.group.lower()]
    if len(match) != 1:
        hint = "; several match, so pass the id from `groups`" if len(match) > 1 else "; see `groups`"
        raise CliError("%d groups match %r%s" % (len(match), args.group, hint))
    g = match[0]
    if not g["grouped_light"] or not g["light_ids"]:
        raise CliError("group %r has no lights" % g["name"])
    cfg["lights"] = {"bridge": name, "group_type": g["type"], "group_id": g["id"], "group_name": g["name"],
                     "grouped_light": g["grouped_light"], "light_ids": g["light_ids"]}
    config.save(cfg)
    print("using %s %r on bridge %r: %s" % (g["type"], g["name"], name, ", ".join(g["light_names"])))
    return 0


def cmd_create_zone(args):
    cfg = config.load()
    name = _pick_bridge(cfg, args.bridge)
    client = _client(cfg, name)
    if any(z.get("metadata", {}).get("name", "").lower() == args.name.lower() for z in client.get("zone")):
        raise CliError("a zone named %r already exists; use `use-group`" % args.name)
    wanted = [n.strip().lower() for n in args.lights.split(",") if n.strip()]
    by_name = {}
    for l in client.get("light"):
        by_name.setdefault(l.get("metadata", {}).get("name", "").lower(), []).append(l["id"])
    missing = [n for n in wanted if n not in by_name]
    dupes = [n for n in wanted if len(by_name.get(n, [])) > 1]
    if missing:
        raise CliError("unknown lights: %s" % ", ".join(missing))
    if dupes:
        raise CliError("several lights are named %s; rename them in the Hue app first" % ", ".join(dupes))
    created = client.post("zone", {"metadata": {"name": args.name, "archetype": "other"},
                                   "children": [{"rid": by_name[n][0], "rtype": "light"} for n in wanted]})
    print("created zone %r with %d lights" % (args.name, len(wanted)))
    if args.use and created:
        return cmd_use_group(argparse.Namespace(bridge=name, group=created[0]["rid"]))
    return 0


AGENT_CHOICES = ("claude",) + agents.ADAPTERS  # adapter modules themselves load lazily


def _selected_agents(args):
    """Names from --agent (repeatable, comma lists; `all`, `detected`), claude first.
    No --agent means claude only, as before multi-agent support."""
    raw = [n.strip().lower() for v in (getattr(args, "agent", None) or ["claude"]) for n in v.split(",")]
    raw = [n for n in raw if n]
    if not raw:
        raise CliError("--agent needs a name (%s, all, detected)" % ", ".join(AGENT_CHOICES))
    bad = [n for n in raw if n not in AGENT_CHOICES + ("all", "detected")]
    if bad:
        raise CliError("unknown agent %s; use %s, all or detected" % (", ".join(map(repr, bad)), ", ".join(AGENT_CHOICES)))
    wanted = set()
    for n in raw:
        if n == "all":
            wanted.update(AGENT_CHOICES)
        elif n == "detected":
            wanted.add("claude")
            for name in agents.ADAPTERS:
                try:
                    if agents.load(name).detect():
                        wanted.add(name)
                except Exception:
                    pass  # an adapter that can't load or check counts as not detected
        else:
            wanted.add(n)
    return [n for n in AGENT_CHOICES if n in wanted]


def _run_adapters(names, verb, python=None):
    """install/uninstall each non-claude adapter; one line each. Returns the failure count."""
    failed = 0
    for name in names:
        try:
            mod = agents.load(name)
            path, backup = mod.install(python) if verb == "install" else mod.uninstall()
        except Exception as e:
            failed += 1
            print("error: %s %s failed: %s: %s" % (name, verb, type(e).__name__, e), file=sys.stderr)
            continue
        if verb == "install":
            print("%s hooks installed in %s%s" % (name, path, (" (backup %s)" % backup) if backup else ""))
            note = getattr(mod, "NOTE", "")
            if note:
                print("  note: " + " ".join(str(note).split()))
        elif backup:
            print("%s hooks removed from %s (backup %s)" % (name, path, backup))
        else:
            print("no %s hooks of ours in %s" % (name, path))
    return failed


def cmd_install(args):
    from lightthink import skills

    names = _selected_agents(args)
    if "claude" in names:
        path, backup = hooks_install.install(args.settings, args.python)
        print("hooks installed in %s" % path)
        if backup:
            print("previous settings backed up to %s" % backup)
        for event in hooks_install.EVENTS:
            print("  %s -> hook.py %s" % (event, hooks_install.EVENTS[event]))
        if not args.no_skills:
            for label, folder, result in skills.install():
                print("/%s for %s: %s (%s)" % (skills.NAME, label, result, folder))
    others = [n for n in names if n != "claude"]
    failed = _run_adapters(others, "install", args.python)
    if "claude" in names:
        print("Start a new Claude Code session (or restart the app) for the hooks to load.")
    if len(others) > failed:
        print("Restart the other tools (or start new sessions) for their hooks to load.")
    print("If you move or delete this folder later, the hooks stop doing anything; run `install` again.")
    return 1 if failed else 0


def cmd_uninstall(args):
    from lightthink import skills

    names = _selected_agents(args)
    if "claude" in names:
        path, backup = hooks_install.uninstall(args.settings)
        print(("hooks removed from %s (backup %s)" % (path, backup)) if backup else "no hooks of ours in %s" % path)
        for label, folder in skills.uninstall():
            print("/%s removed from %s (%s)" % (skills.NAME, label, folder))
    failed = _run_adapters([n for n in names if n != "claude"], "uninstall")
    cfg = config.load()
    if cfg.get("lights") and cfg["lights"].get("bridge") in cfg["bridges"]:
        try:
            effects.stop(_client(cfg, cfg["lights"]["bridge"]), cfg["lights"])
        except Exception:
            pass
    return 1 if failed else 0


def cmd_agents(args):
    """List the AI tools lightthink can hook into."""
    rows = [("claude", "Claude Code", "yes" if os.path.isdir(os.path.dirname(hooks_install.settings_path())) else "no",
             hooks_install.settings_path())]
    for name in agents.ADAPTERS:
        try:
            mod = agents.load(name)
            rows.append((name, mod.LABEL, "yes" if mod.detect() else "no", mod.config_path()))
        except Exception as e:
            rows.append((name, "?", "?", "unavailable (%s: %s)" % (type(e).__name__, e)))
    print("%-12s %-20s %-9s %s" % ("NAME", "LABEL", "DETECTED", "CONFIG"))
    for row in rows:
        print("%-12s %-20s %-9s %s" % row)
    return 0


def cmd_test(args):
    cfg = config.load()
    lights = _lights(cfg)
    client = _client(cfg, lights["bridge"])
    t = time.perf_counter()
    if args.effect == "alert":
        errors = effects.flash(client, lights, cfg["effects"])
    elif args.effect == "think":
        errors, _ = effects.think_start(client, lights, cfg["effects"])
    else:
        errors = effects.stop(client, lights)
    ms = (time.perf_counter() - t) * 1000
    print("%s sent in %.0f ms (including the TLS connection)" % (args.effect, ms))
    for e in errors:
        print("  bridge: " + str(e.get("description", e)))
    if args.effect == "think":
        print("run `test stop` to end it (it also ends by itself after %s min)" % cfg["effects"]["think_signal_minutes"])
    return 0


def _describe(cfg):
    lights = cfg.get("lights")
    where = (" (%r on %s)" % (lights["group_name"], lights["bridge"])) if lights else " (no lights selected yet)"
    return "lightthink is %s%s" % ("ON" if config.is_enabled(cfg) else "OFF", where)


def _stop_lights(cfg):
    lights = cfg.get("lights")
    if not (lights and lights.get("bridge") in cfg["bridges"]):
        return ""
    b = cfg["bridges"][lights["bridge"]]
    try:
        effects.stop(Bridge(b["host"], b["key"], timeout=2), lights)
        return ""
    except Exception:
        return " (could not reach the bridge to stop a running effect; it ends on its own)"


def _switch_session(cfg, action, sid):
    """Per-session switch: what /lightthink runs inside a Claude Code session."""
    from lightthink import sessions, state

    off_now = sessions.is_disabled(sid)
    master = "" if config.is_enabled(cfg) else " Note: the lights are switched off for ALL sessions (`switch on --all`)."
    if action == "status":
        print("Thinking lights are %s for this session.%s" % ("OFF" if off_now else "ON", master))
        return 0
    turn_off = (not off_now) if action == "toggle" else action == "off"
    if not turn_off:
        sessions.set_disabled(sid, False)
        print("Thinking lights are ON for this session; the animation starts with your next prompt.%s" % master)
        return 0
    sessions.set_disabled(sid, True)
    sessions.mark_done(sid)
    note = ""
    try:
        state.bump_generation()  # a worker starting this session's animation stops
    except OSError:
        pass
    max_age = float(cfg["effects"]["think_signal_minutes"]) * 60
    if sessions.active_count(max_age) == 0:
        # Nobody else is working, so the animation running now was this session's.
        try:
            state.clear_anim()
        except OSError:
            pass
        note = _stop_lights(cfg)
    print("Thinking lights are OFF for this session; other sessions are unaffected.%s%s" % (note, master))
    return 0


def cmd_switch(args):
    """On/off switch. With --session (what /lightthink passes in Claude Code)
    it affects only that session; with --all it is the master switch for every session."""
    from lightthink import state

    action = (args.state or "toggle").lower()
    if action not in ("on", "off", "toggle", "status"):
        raise CliError("unknown action %r; use on, off, toggle or status" % action)
    cfg = config.load()
    sid = getattr(args, "session", None)
    if sid is not None:
        if not sid.strip() or "$" in sid or "{" in sid:
            raise CliError("no Claude Code session id was passed (got %r); this Claude Code version may not "
                           "support ${CLAUDE_SESSION_ID} in skills. Use `switch %s --all` instead." % (sid, action))
        return _switch_session(cfg, action, sid)
    if action == "status":
        from lightthink import sessions

        n = sessions.disabled_count()
        print(_describe(cfg) + (" for all sessions" if config.is_enabled(cfg) else "")
              + ("; %d session(s) switched off individually" % n if n else ""))
        return 0
    if not getattr(args, "all", False):
        raise CliError("say which sessions: --session <id> (what /lightthink passes) or --all")
    turn_on = (not config.is_enabled(cfg)) if action == "toggle" else action == "on"
    cfg["enabled"] = turn_on
    config.save(cfg)
    if not turn_on:
        try:
            state.clear_anim()
        except OSError:
            pass
        note = _stop_lights(cfg)
    else:
        note = "; the animation starts with the next prompt"
    print(_describe(cfg) + " for all sessions" + note)
    return 0


def cmd_status(args):
    cfg = config.load()
    print("lightthink %s" % __version__)
    print("switch:   %s" % ("ON" if config.is_enabled(cfg) else "OFF"))
    print("config:   %s" % config.config_path())
    for name, b in cfg["bridges"].items():
        try:
            info = Bridge(b["host"], timeout=3).public_config() or {}
            reach = "reachable (%s)" % info.get("name", "?")
        except Exception as e:
            reach = "UNREACHABLE (%s)" % e
        print("bridge:   %-12s %-16s key %s  %s" % (name, b["host"], config.mask(b.get("key")), reach))
    lights = cfg.get("lights")
    print("lights:   %s" % ("%s %r on %s (%d lights)" % (lights["group_type"], lights["group_name"], lights["bridge"],
                                                         len(lights["light_ids"])) if lights else "not set"))
    installed = hooks_install.is_installed(hooks_install.load())
    print("hooks:    %s" % (", ".join(sorted(installed)) or "not installed"))
    for name in agents.ADAPTERS:
        try:
            events = agents.load(name).installed_events()
            line = ("hooks: " + ", ".join(sorted(events))) if events else "not installed"
        except Exception as e:  # a broken adapter must never break status
            line = "unavailable (%s: %s)" % (type(e).__name__, e)
        print("agents:   %s %s" % (name, line))
    return 0


def cmd_mcp_setup(args):
    from lightthink import mcp_setup

    cfg = config.load()
    if not cfg["bridges"]:
        raise CliError("no bridges configured")
    exe = mcp_setup.ensure_venv(args.python)
    print("huemcp: %s" % exe)
    if not args.no_claude:
        print("Claude Code: %s" % (", ".join(mcp_setup.register_claude(cfg)) or "nothing registered"))
    if not args.no_antigravity:
        print("Antigravity: %s" % (", ".join(mcp_setup.register_antigravity(cfg, args.antigravity_config))
                                   or "nothing registered"))
    return 0


def cmd_dashboard_setup(args):
    """Register the inline dashboard MCP App (hue-lights) with Claude Code."""
    import shutil

    claude = shutil.which("claude")
    if not claude:
        raise CliError("claude CLI not found on PATH")
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dashboard_mcp.py")
    python = args.python or sys.executable
    subprocess.run([claude, "mcp", "remove", "hue-lights", "--scope", "user"], capture_output=True)
    r = subprocess.run([claude, "mcp", "add", "hue-lights", "--scope", "user", "--", python, "-I", "-S", script],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise CliError("claude mcp add failed: %s" % (r.stderr or r.stdout).strip())
    print("registered MCP server hue-lights (%s -I -S %s)" % (python, script))
    print("In a new Claude Code session, ask: show my Hue lights dashboard")
    return 0


def cmd_config_path(args):
    print(config.config_path())
    return 0


def build_parser():
    p = argparse.ArgumentParser(prog="lightthink",
                                description="Hue lights that show when Claude Code is thinking and flash when it needs you.")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd")
    sub.required = True

    sub.add_parser("discover", help="find Hue bridges on the network").set_defaults(fn=cmd_discover)

    s = sub.add_parser("pair", help="pair with a bridge (press its link button)")
    s.add_argument("--host")
    s.add_argument("--name", help="short name for this bridge (default: the bridge's own name)")
    s.add_argument("--wait", type=int, default=60)
    s.set_defaults(fn=cmd_pair)

    s = sub.add_parser("import-keys", help="import bridges from a 'Bridge: X IP: Y Key: Z' text file")
    s.add_argument("file")
    s.set_defaults(fn=cmd_import_keys)

    s = sub.add_parser("add-bridge", help="add a bridge with an existing key (key from --key-file or stdin)")
    s.add_argument("--host", required=True)
    s.add_argument("--name")
    s.add_argument("--key-file")
    s.set_defaults(fn=cmd_add_bridge)

    sub.add_parser("bridges", help="list configured bridges").set_defaults(fn=cmd_bridges)

    s = sub.add_parser("groups", help="list rooms and zones")
    s.add_argument("--bridge")
    s.set_defaults(fn=cmd_groups)

    s = sub.add_parser("use-group", help="choose the room or zone the effects use")
    s.add_argument("group", help="room/zone name or id")
    s.add_argument("--bridge")
    s.set_defaults(fn=cmd_use_group)

    s = sub.add_parser("create-zone", help="create a zone from named lights")
    s.add_argument("name")
    s.add_argument("--lights", required=True, help="comma-separated light names")
    s.add_argument("--bridge")
    s.add_argument("--use", action="store_true", help="also select it for the effects")
    s.set_defaults(fn=cmd_create_zone)

    s = sub.add_parser("switch", help="turn the effects on or off for one session or all of them")
    s.add_argument("state", nargs="?", default="toggle", help="on, off, toggle (default) or status")
    who = s.add_mutually_exclusive_group()
    who.add_argument("--session", help="Claude Code session id (what /lightthink passes)")
    who.add_argument("--all", action="store_true", help="master switch for every session")
    s.set_defaults(fn=cmd_switch)
    for verb in ("on", "off", "toggle"):
        s = sub.add_parser(verb, help="same as `switch %s --all`" % verb)
        s.set_defaults(fn=cmd_switch, state=verb, all=True, session=None)

    agent_help = ("tool to hook into: %s, all or detected; repeat or comma-separate "
                  "(default: claude; --settings and --no-skills apply to claude only)" % ", ".join(AGENT_CHOICES))
    s = sub.add_parser("install", help="add the hooks to Claude Code (or other tools with --agent) and the /lightthink command")
    s.add_argument("--settings", help="settings.json path (default: ~/.claude/settings.json)")
    s.add_argument("--python", help="python executable for the hooks (default: this one)")
    s.add_argument("--no-skills", action="store_true",
                   help="don't install the /lightthink command for Claude Code and Antigravity")
    s.add_argument("--agent", action="append", metavar="NAME", help=agent_help)
    s.set_defaults(fn=cmd_install)

    s = sub.add_parser("uninstall", help="remove the hooks, the slash command, and stop any running effect")
    s.add_argument("--settings")
    s.add_argument("--agent", action="append", metavar="NAME", help=agent_help)
    s.set_defaults(fn=cmd_uninstall)

    sub.add_parser("agents", help="list the AI tools lightthink can hook into").set_defaults(fn=cmd_agents)

    s = sub.add_parser("test", help="run an effect now")
    s.add_argument("effect", choices=["alert", "think", "stop"])
    s.set_defaults(fn=cmd_test)

    sub.add_parser("status", help="show configuration, bridge reachability and hooks").set_defaults(fn=cmd_status)

    s = sub.add_parser("mcp-setup", help="install the huemcp MCP server and register it with Claude Code / Antigravity")
    s.add_argument("--python", help="Python 3.10+ to build the huemcp venv with (default: this one)")
    s.add_argument("--antigravity-config", help="path to Antigravity's mcp_config.json if not the default")
    s.add_argument("--no-claude", action="store_true")
    s.add_argument("--no-antigravity", action="store_true")
    s.set_defaults(fn=cmd_mcp_setup)

    s = sub.add_parser("dashboard-setup", help="register the live inline lights dashboard (MCP App) with Claude Code")
    s.add_argument("--python", help="python executable for the server (default: this one)")
    s.set_defaults(fn=cmd_dashboard_setup)

    sub.add_parser("config-path", help="print the config file path").set_defaults(fn=cmd_config_path)
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return args.fn(args) or 0
    except (CliError, HueError) as e:
        msg = str(e)
    except subprocess.CalledProcessError as e:
        msg = "command failed (exit %s): %s" % (e.returncode, " ".join(map(str, e.cmd)))
    except KeyboardInterrupt:
        msg = "interrupted"
    except Exception as e:  # never show a traceback for an environment problem
        msg = "%s: %s" % (type(e).__name__, e)
    print("error: " + msg, file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())

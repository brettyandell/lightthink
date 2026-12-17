"""Optional: install the huemcp MCP server in a venv this tool owns, and register one
server per configured bridge with Claude Code and Antigravity."""
import os
import shutil
import subprocess
import sys

from lightthink import config, fsutil


def venv_dir():
    return os.path.join(config.config_dir(), "huemcp-venv")


def _bin(name):
    if os.name == "nt":
        return os.path.join(venv_dir(), "Scripts", name + ".exe")
    return os.path.join(venv_dir(), "bin", name)


def huemcp_exe():
    return _bin("huemcp")


def _python_ok(python):
    """huemcp's dependency `mcp` needs Python 3.10+."""
    r = subprocess.run([python, "-c", "import sys; print(sys.version_info[:2] >= (3, 10))"],
                       capture_output=True, text=True)
    return r.returncode == 0 and r.stdout.strip() == "True"


def _venv_healthy():
    """The venv exists, pip works in it, and its Python is new enough for huemcp."""
    if not os.path.exists(_bin("python")):
        return False
    if subprocess.run([_bin("python"), "-m", "pip", "--version"], capture_output=True).returncode != 0:
        return False
    return _python_ok(_bin("python"))


def ensure_venv(python=None, log=print):
    # An explicit --python always rebuilds; otherwise a healthy existing venv is reused even
    # if the Python running this command is older.
    if python or not _venv_healthy():
        base = python or sys.executable
        if not _python_ok(base):
            raise RuntimeError("huemcp needs Python 3.10 or newer; %s is older. Pass --python /path/to/python3.10+" % base)
        log("creating venv at %s" % venv_dir())
        subprocess.run([base, "-m", "venv", "--clear", venv_dir()], check=True)
    log("installing huemcp (with mcp<2: huemcp imports the v1 FastMCP API)")
    subprocess.run([_bin("python"), "-m", "pip", "install", "--quiet", "--upgrade", "huemcp", "mcp<2"], check=True)
    if not os.path.exists(huemcp_exe()):
        raise RuntimeError("huemcp executable missing after install: %s" % huemcp_exe())
    return huemcp_exe()


def server_name(bridge_name):
    return "hue-" + bridge_name


def _env(b):
    return {"HUE_BRIDGE_HOST": b["host"], "HUE_APPLICATION_KEY": b["key"], "HUE_VERIFY_TLS": "false"}


def register_claude(cfg, log=print):
    claude = shutil.which("claude")
    if not claude:
        log("claude CLI not found on PATH; skipping Claude Code registration")
        return []
    done = []
    for name, b in cfg["bridges"].items():
        server = server_name(name)
        subprocess.run([claude, "mcp", "remove", server, "--scope", "user"], capture_output=True)
        args = [claude, "mcp", "add", server, "--scope", "user"]
        for k, v in _env(b).items():
            args += ["-e", "%s=%s" % (k, v)]
        args += ["--", huemcp_exe()]
        r = subprocess.run(args, capture_output=True, text=True)
        if r.returncode != 0:
            log("could not register %s with Claude Code: %s" % (server, (r.stderr or r.stdout).strip()))
        else:
            done.append(server)
    return done


def antigravity_config_path():
    return os.path.join(os.path.expanduser("~"), ".gemini", "config", "mcp_config.json")


def register_antigravity(cfg, path=None, log=print):
    path = path or antigravity_config_path()
    if not os.path.exists(path):
        log("Antigravity MCP config not found at %s; skipping (pass --antigravity-config)" % path)
        return []
    data = fsutil.read_json(path, {})
    if not isinstance(data, dict):
        raise ValueError("%s is not a JSON object" % path)
    servers = data.setdefault("mcpServers", {})
    if not isinstance(servers, dict):
        raise ValueError("'mcpServers' in %s is not an object" % path)
    done = []
    for name, b in cfg["bridges"].items():
        servers[server_name(name)] = {"command": huemcp_exe(), "args": [], "env": _env(b)}
        done.append(server_name(name))
    backup = fsutil.backup(path)
    fsutil.write_json(path, data, secret=True)  # now holds bridge keys
    log("Antigravity config updated (backup: %s)" % backup)
    return done

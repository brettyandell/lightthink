"""Minimal Hue CLIP v2 client over one persistent HTTPS connection.

Reusing the connection matters: a new TLS handshake to a Hue bridge costs ~160 ms,
while a request on an open connection takes ~10-80 ms.
"""
import http.client
import json
import socket
import ssl
import time

_IDEMPOTENT = ("GET", "PUT", "DELETE")


class HueError(Exception):
    pass


class Bridge:
    def __init__(self, host, key=None, timeout=2.5):
        self.host = host
        self.key = key
        self.timeout = timeout
        # Hue bridges use a self-signed certificate on the LAN.
        self._ctx = ssl._create_unverified_context()
        self._conn = None
        self._reused = False  # True once a request has completed on the current connection

    def _connection(self):
        if self._conn is None:
            self._conn = http.client.HTTPSConnection(self.host, 443, context=self._ctx, timeout=self.timeout)
            self._reused = False
        return self._conn

    def close(self):
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:
                pass
            self._conn = None

    def request(self, method, path, body=None, auth=True):
        headers = {"Content-Type": "application/json"}
        if auth and self.key:
            headers["hue-application-key"] = self.key
        data = json.dumps(body) if body is not None else None
        while True:
            conn = self._connection()
            reused = self._reused
            try:
                conn.request(method, path, body=data, headers=headers)
                resp = conn.getresponse()
                raw = resp.read()
                status = resp.status
                self._reused = True
                break
            except socket.timeout:
                # A timeout means the bridge is slow or gone: retrying would double the wait.
                self.close()
                raise
            except (http.client.HTTPException, OSError):
                self.close()
                # Retry only a kept-alive connection the bridge may have closed, and only
                # requests that are safe to send twice.
                if not reused or method not in _IDEMPOTENT:
                    raise
        if status in (401, 403):
            raise HueError("bridge rejected the application key (HTTP %d)" % status)
        try:
            parsed = json.loads(raw.decode("utf-8") or "null")
        except ValueError:
            parsed = None
        if status >= 400 and not (isinstance(parsed, dict) and parsed.get("errors")):
            raise HueError("bridge returned HTTP %d%s" % (status, " (rate limited)" if status == 429 else ""))
        if parsed is None and raw.strip():
            raise HueError("unexpected response from bridge (HTTP %d)" % status)
        return parsed

    # CLIP v2 helpers -----------------------------------------------------

    def get(self, rtype, rid=None):
        path = "/clip/v2/resource/" + rtype + ("/" + rid if rid else "")
        res = self.request("GET", path)
        if isinstance(res, dict) and res.get("errors"):
            raise HueError(res["errors"][0].get("description", "error"))
        return (res or {}).get("data", [])

    def put(self, rtype, rid, body):
        res = self.request("PUT", "/clip/v2/resource/%s/%s" % (rtype, rid), body)
        return (res or {}).get("errors", []) if isinstance(res, dict) else []

    def post(self, rtype, body):
        res = self.request("POST", "/clip/v2/resource/" + rtype, body)
        if isinstance(res, dict) and res.get("errors"):
            raise HueError(res["errors"][0].get("description", "error"))
        return (res or {}).get("data", [])

    def public_config(self):
        """Unauthenticated bridge info (name, bridgeid, model)."""
        return self.request("GET", "/api/0/config", auth=False)


def discover(timeout=8):
    """Find bridges through the Philips discovery endpoint (needs internet access)."""
    import urllib.request

    with urllib.request.urlopen("https://discovery.meethue.com", timeout=timeout) as r:
        found = json.load(r)
    return [{"id": b.get("id"), "host": b.get("internalipaddress")} for b in found if b.get("internalipaddress")]


def pair(host, devicetype="lightthink#host", wait_s=60, on_wait=None):
    """Poll the bridge until its link button is pressed; returns the application key."""
    b = Bridge(host, timeout=5)
    deadline = time.monotonic() + wait_s
    last = None
    while time.monotonic() < deadline:
        b.close()  # fresh connection per poll: the bridge may drop idle keep-alives between polls
        try:
            res = b.request("POST", "/api", {"devicetype": devicetype, "generateclientkey": True}, auth=False)
        except (OSError, http.client.HTTPException) as e:
            raise HueError("cannot reach bridge at %s: %s" % (host, e))
        for item in res or []:
            if "success" in item:
                return item["success"]["username"]
            last = item.get("error", {}).get("description")
        if on_wait:
            on_wait(deadline - time.monotonic())
        time.sleep(2)
    raise HueError("pairing timed out (%s)" % (last or "no response"))

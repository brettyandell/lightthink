"""Offline tests for the live dashboard (live.py, dashboard_mcp.py). No bridge needed."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from lightthink import dashboard_mcp, live  # noqa: E402


def make_feed():
    f = live.BridgeFeed("bed", {"host": "10.0.0.9", "key": "k" * 40, "name": "Bedroom"}, lambda: None)
    f.lights = {
        "L1": {"id": "L1", "metadata": {"name": "Desk", "archetype": "sultan_bulb"}, "on": {"on": False},
               "dimming": {"brightness": 40.0}, "color": {"xy": {"x": 0.675, "y": 0.322}},
               "color_temperature": {"mirek": None, "mirek_valid": False}, "owner": {"rid": "D1"}},
        "L2": {"id": "L2", "metadata": {"name": "Lamp"}, "on": {"on": True}, "dimming": {"brightness": 100.0},
               "owner": {"rid": "D2"}},
    }
    f.device_of = {"L1": "D1", "L2": "D2"}
    f.conn_status = {"D1": "connected", "D2": "connected"}
    f.groups = [{"id": "R1", "type": "room", "name": "Bedroom", "archetype": "bedroom",
                 "grouped_light": "G1", "light_ids": ["L1", "L2"]}]
    f.loaded_at = 1.0
    f.online = True
    return f


class ColourTests(unittest.TestCase):
    def test_red_xy_is_red(self):
        r, g, b = live._xy_to_rgb(0.675, 0.322)
        self.assertGreater(r, 200)
        self.assertLess(g, 120)

    def test_warm_white_is_warm(self):
        r, g, b = live._mirek_to_rgb(454)  # ~2200 K
        self.assertGreater(r, b)

    def test_temperature_mode_wins_when_valid(self):
        light = {"color": {"xy": {"x": 0.17, "y": 0.7}}, "color_temperature": {"mirek": 454, "mirek_valid": True}}
        r, g, b = live.light_rgb(light)
        self.assertGreater(r, g)  # warm white, not the stale green xy

    def test_plain_white_bulb(self):
        self.assertEqual(live.light_rgb({}), (255, 214, 160))


class FeedTests(unittest.TestCase):
    def test_update_events_merge(self):
        f = make_feed()
        f._apply([{"type": "update", "data": [
            {"type": "light", "id": "L1", "on": {"on": True}, "dimming": {"brightness": 77.5}},
            {"type": "zigbee_connectivity", "id": "Z2", "owner": {"rid": "D2"}, "status": "connectivity_issue"},
        ]}])
        snap = f.snapshot()["lights"]
        self.assertTrue(snap["L1"]["on"])
        self.assertEqual(snap["L1"]["bri"], 78)
        self.assertEqual(snap["L1"]["name"], "Desk")  # partial update kept the rest
        self.assertFalse(snap["L2"]["reachable"])

    def test_add_or_delete_triggers_reload(self):
        f = make_feed()
        with mock.patch.object(f, "load") as load:
            f._apply([{"type": "add", "data": [{"type": "light", "id": "L9"}]}])
        load.assert_called_once()

    def test_unknown_light_update_is_ignored(self):
        f = make_feed()
        f._apply([{"type": "update", "data": [{"type": "light", "id": "NOPE", "on": {"on": True}}]}])
        self.assertNotIn("NOPE", f.snapshot()["lights"])

    def test_quiet_stream_with_dead_bridge_goes_offline(self):
        f = make_feed()
        calls = {"n": 0}

        def stream():
            calls["n"] += 1
            if calls["n"] > 1:
                f._stop.set()
            raise live.QuietStream()

        with mock.patch.object(f, "load"), mock.patch.object(f, "_stream", stream), \
                mock.patch.object(f, "_alive", return_value=False), mock.patch.object(f._stop, "wait"):
            f._run()
        snap = f.snapshot()
        self.assertFalse(snap["online"])
        self.assertIn("stopped answering", snap["error"])

    def test_quiet_stream_with_live_bridge_stays_online(self):
        f = make_feed()

        def stream():
            f._stop.set()
            raise live.QuietStream()

        with mock.patch.object(f, "load") as load, mock.patch.object(f, "_stream", stream), \
                mock.patch.object(f, "_alive", return_value=True):
            f._run()
        load.assert_called_once()
        self.assertTrue(f.snapshot()["online"])

    def test_failed_reload_from_an_event_propagates(self):
        f = make_feed()
        with mock.patch.object(f, "load", side_effect=OSError("timed out")):
            with self.assertRaises(OSError):
                f._apply([{"type": "delete", "data": [{"type": "light", "id": "L2"}]}])

    def test_busy_bridge_fails_fast(self):
        f = make_feed()
        f._cmd_lock.acquire()
        with mock.patch.object(live, "CMD_WAIT_S", 0.05):
            with self.assertRaisesRegex(Exception, "busy"):
                f.set_on("light", "L1", True)
        f._cmd_lock.release()

    def test_set_on_reports_bridge_errors(self):
        f = make_feed()
        f._cmd = mock.Mock(put=mock.Mock(return_value=[{"description": "device has communication issues"}]))
        with self.assertRaisesRegex(Exception, "communication issues"):
            f.set_on("light", "L1", True)
        self.assertFalse(f.snapshot()["lights"]["L1"]["on"])  # not optimistically flipped on failure


class FakeHome:
    def __init__(self):
        self.feed = make_feed()
        self.feed._cmd = mock.Mock(put=mock.Mock(return_value=[]))
        self.feeds = {"bed": self.feed}
        self.version = 1

    def snapshot(self):
        return {"at": 1, "version": self.version, "bridges": [self.feed.snapshot()]}


class McpTests(unittest.TestCase):
    def setUp(self):
        self.home = FakeHome()
        self.p = mock.patch.object(dashboard_mcp, "_home", self.home)
        self.p.start()
        self._tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"LIGHTTHINK_HOME": self._tmp.name})
        self.env.start()

    def tearDown(self):
        self.p.stop()
        self.env.stop()
        self._tmp.cleanup()

    def read(self, uri):
        return dashboard_mcp.handle("resources/read", {"uri": uri})["contents"][0]

    def test_tools_and_visibility(self):
        tools = {t["name"]: t for t in dashboard_mcp.handle("tools/list", {})["tools"]}
        self.assertEqual(tools["hue_lights_dashboard"]["_meta"]["ui"]["resourceUri"], dashboard_mcp.VIEW_URI)
        self.assertEqual(tools["hue_lights_state"]["_meta"]["ui"]["visibility"], ["app"])
        listed = [r["uri"] for r in dashboard_mcp.handle("resources/list", {})["resources"]]
        self.assertEqual(listed, [dashboard_mcp.VIEW_URI])  # data and command URIs are never listed

    def test_command_uri_needs_the_token(self):
        bad = self.read(dashboard_mcp.CMD_PREFIX + "forged/bed/light/L1/on/x")
        self.assertFalse(json.loads(bad["text"])["ok"])
        self.home.feed._cmd.put.assert_not_called()
        good = self.read(dashboard_mcp.CMD_PREFIX + "%s/bed/light/L1/on/x" % dashboard_mcp.TOKEN)
        self.assertTrue(json.loads(good["text"])["ok"])
        self.home.feed._cmd.put.assert_called_once_with("light", "L1", {"on": {"on": True}})

    def test_group_command_uses_grouped_light(self):
        self.read(dashboard_mcp.CMD_PREFIX + "%s/bed/group/R1/off/x" % dashboard_mcp.TOKEN)
        self.home.feed._cmd.put.assert_called_once_with("grouped_light", "G1", {"on": {"on": False}})

    def test_set_light_by_name_and_errors(self):
        r = dashboard_mcp.call_tool("hue_set_light", {"light": "lamp", "on": False})
        self.assertIn("Lamp", r["content"][0]["text"])
        r = dashboard_mcp.call_tool("hue_set_light", {"light": "nope", "on": False})
        self.assertTrue(r.get("isError"))

    def test_on_must_be_a_real_boolean(self):
        for bad in ("false-ish", None, 0, "maybe"):
            r = dashboard_mcp.call_tool("hue_set_light", {"light": "Lamp", "on": bad})
            self.assertTrue(r.get("isError"), bad)
        self.home.feed._cmd.put.assert_not_called()
        dashboard_mcp.call_tool("hue_set_light", {"light": "Lamp", "on": "off"})
        self.home.feed._cmd.put.assert_called_once_with("light", "L2", {"on": {"on": False}})

    def test_unexpected_errors_are_definite_answers(self):
        self.home.feed._cmd.put.side_effect = RuntimeError("boom")
        body = json.loads(self.read(dashboard_mcp.CMD_PREFIX + "%s/bed/light/L1/on/x" % dashboard_mcp.TOKEN)["text"])
        self.assertEqual(body, {"ok": False, "error": "boom"})
        r = dashboard_mcp.call_tool("hue_set_light", {"light": "Desk", "on": True})
        self.assertTrue(r.get("isError"))

    def test_command_template_is_declared(self):
        t = dashboard_mcp.handle("resources/templates/list", {})["resourceTemplates"]
        self.assertTrue(t[0]["uriTemplate"].startswith(dashboard_mcp.CMD_PREFIX))

    def test_malformed_command_rejected(self):
        body = json.loads(self.read(dashboard_mcp.CMD_PREFIX + "%s/bed/light/L1/maybe/x" % dashboard_mcp.TOKEN)["text"])
        self.assertFalse(body["ok"])
        self.home.feed._cmd.put.assert_not_called()

    def test_view_events_are_logged_every_time_and_need_the_token(self):
        from lightthink import config
        log = os.path.join(config.config_dir(), "dashboard-diag.log")
        bad = json.loads(self.read(dashboard_mcp.EVT_PREFIX + "forged/click/x/n")["text"])
        self.assertFalse(bad["ok"])
        self.assertFalse(os.path.exists(log))
        for i in range(3):
            body = json.loads(self.read(dashboard_mcp.EVT_PREFIX + "%s/click/button.sw%%20in%%20Switch%%20Lamp/n%d"
                                        % (dashboard_mcp.TOKEN, i))["text"])
            self.assertTrue(body["ok"])
        lines = [json.loads(l) for l in open(log, encoding="utf-8")]
        clicks = [l for l in lines if l["ch"] == "view click"]
        self.assertEqual(len(clicks), 3)  # never throttled, unlike the other channels
        self.assertEqual(clicks[0]["note"], "button.sw in Switch Lamp")
        self.home.feed._cmd.put.assert_not_called()  # an event never switches anything
        names = [t["uriTemplate"] for t in dashboard_mcp.handle("resources/templates/list", {})["resourceTemplates"]]
        self.assertTrue(any(n.startswith(dashboard_mcp.EVT_PREFIX) for n in names))

    def test_view_event_tool_logs_every_time_and_needs_the_token(self):
        from lightthink import config
        log = os.path.join(config.config_dir(), "dashboard-diag.log")
        bad = dashboard_mcp.call_tool("hue_view_event", {"token": "forged", "name": "click"})
        self.assertTrue(bad.get("isError"))
        self.assertFalse(os.path.exists(log))
        for _ in range(2):
            r = dashboard_mcp.call_tool("hue_view_event", {"token": dashboard_mcp.TOKEN, "name": "pointerdown",
                                                            "detail": "span.knob in Switch Lamp"})
            self.assertFalse(r.get("isError"))
        lines = [json.loads(l) for l in open(log, encoding="utf-8")]
        downs = [l for l in lines if l["ch"] == "view pointerdown"]
        self.assertEqual(len(downs), 2)
        self.assertEqual(downs[0]["note"], "span.knob in Switch Lamp")
        self.home.feed._cmd.put.assert_not_called()
        tools = {t["name"]: t for t in dashboard_mcp.handle("tools/list", {})["tools"]}
        self.assertEqual(tools["hue_view_event"]["_meta"]["ui"]["visibility"], ["app"])
        self.assertIn("app", tools["hue_set_light"]["_meta"]["ui"]["visibility"])
        self.assertIn("model", tools["hue_set_light"]["_meta"]["ui"]["visibility"])

    def test_unknown_resource_and_tool_errors(self):
        with self.assertRaises(dashboard_mcp.NotFound):
            dashboard_mcp.handle("resources/read", {"uri": "ui://hue-lights/nope"})
        sent = []
        with mock.patch.object(dashboard_mcp, "send", sent.append):
            dashboard_mcp.serve(json.dumps({"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "nope"}}))
        self.assertEqual(sent[0]["error"]["code"], -32602)

    def test_view_embeds_state_safely(self):
        self.home.feed.lights["L1"]["metadata"]["name"] = '</script><img src=x onerror=alert(1)>'
        html = self.read(dashboard_mcp.VIEW_URI)["text"]
        block = html.split('id="hue-boot">')[1].split("</script>")[0]
        boot = json.loads(block)  # the closing tag inside the name did not end the block
        self.assertEqual(boot["state"]["bridges"][0]["lights"]["L1"]["name"], '</script><img src=x onerror=alert(1)>')
        self.assertEqual(boot["token"], dashboard_mcp.TOKEN)

    def test_view_never_uses_innerhtml_for_data(self):
        with open(dashboard_mcp.VIEW_FILE, encoding="utf-8") as f:
            src = f.read()
        import re
        uses = re.findall(r"(\w+)\.innerHTML\s*=\s*([^;]+);", src) + re.findall(r"insertAdjacentHTML\([^,]+,\s*([^)]+)\)", src)
        for use in uses:
            text = " ".join(use) if isinstance(use, tuple) else use
            self.assertTrue("BULB" in text or "CHEV" in text, "innerHTML with non-constant content: %s" % text)


if __name__ == "__main__":
    unittest.main()

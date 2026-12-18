import asyncio
import unittest
from unittest.mock import MagicMock
from unittest.mock import patch

from aiohttp import WSServerHandshakeError
from aiohttp.test_utils import AioHTTPTestCase

import android
import station


class TestOnboarding(unittest.TestCase):
    def screen(self, title, labels, switch=None, extra=""):
        import xml.etree.ElementTree as ET
        tree = ET.Element("hierarchy")
        def add(kind, label, **attrs):
            ET.SubElement(tree, "node", {"package": android.PKG, "class": "android.widget." + kind,
                          "enabled": "true", "clickable": "true", "content-desc": label,
                          "bounds": "[20,10][100,50]", **attrs})
        add("View", title)
        if extra:
            add("View", extra)
        for label in labels:
            add("Button", label)
        if switch is not None:
            add("Switch", "", checkable="true", checked=switch)
        return ET.tostring(tree, encoding="unicode")

    def test_prompts(self):
        step = android.next_step
        update = self.screen("Update available", ["Later", "Open download page"])
        self.assertEqual(step(update), ("later", (60, 30)))
        self.assertIsNone(step(update.replace(android.PKG, "other.app")))
        self.assertIsNone(step(update.replace("Update available", "Other")))
        self.assertIsNone(step(update.replace("enabled=\"true\"", "enabled=\"false\"")))
        self.assertIsNone(step(update.replace("</hierarchy>", '<node password="true"/></hierarchy>')))
        self.assertEqual(step(self.screen("QSO One", ["Get Started"], extra="Amateur radio, reimagined."))[0], "get started")
        self.assertIsNone(step("ERROR: could not get idle state."))

    def test_choices(self):
        license = self.screen("Are you a licensed amateur radio operator?", ["Yes, I'm licensed", "No, not yet"])
        self.assertIsNone(android.next_step(license, private=True))
        self.assertEqual(android.next_step(license, licensed=True)[0], "yes, i'm licensed")
        for state, expected in [("true", "exclude callsign"), ("false", "continue"), ("unknown", None)]:
            xml = self.screen("Diagnostics", ["Continue", "Privacy policy"], state, "Include my callsign and account")
            self.assertIsNone(android.next_step(xml, licensed=True))
            action = android.next_step(xml, private=True)
            self.assertEqual(action and action[0], expected)
            include = android.next_step(xml, licensed=True, private=False)
            self.assertEqual(include and include[0], {"true": "continue", "false": "include callsign",
                                                      "unknown": None}[state])
            self.assertIsNone(android.next_step(xml.replace("Diagnostics", "Other"), private=True))


class TestStation(AioHTTPTestCase):
    async def get_application(self):
        return station.build()

    async def test_navigation(self):
        with patch.object(android, "shell", return_value="RELAY_INPUT_OK") as shell:
            for bad in [None, [], "UP; echo", "ENTER123", "POWER", ""]:
                self.assertFalse(await station.navigate(bad))
            shell.assert_not_called()
            for key in ["UP", "LEFT", "DOWN", "RIGHT", "CENTER"]:
                self.assertTrue(await station.navigate(key))
                shell.assert_awaited_with(
                    "input dpad keyevent KEYCODE_DPAD_"
                    + key
                    + " && echo RELAY_INPUT_OK",
                    3,
                )
            shell.return_value = "Unknown command"
            self.assertFalse(await station.navigate("CENTER"))

    async def test_pointer(self):
        touch = station.GuestTouch()
        with patch.object(
            android,
            "shell",
            side_effect=["Physical size: 1440x2696\nOverride size: 720x1348"]
            + ["RELAY_INPUT_OK"] * 6,
        ) as sh:
            for bad in [-1, 65536, False, {}, None, "0;id"]:
                self.assertFalse(await touch.perform(dict(action="tap", u=bad, v=1)))
            sh.assert_not_called()
            self.assertTrue(await touch.perform(dict(action="tap", u=32768, v=32768)))
            sh.assert_awaited_with(
                "input touchscreen tap 360 674 && echo RELAY_INPUT_OK", 3
            )
            self.assertFalse(await touch.perform(dict(action="move", u=1, v=1)))
            self.assertTrue(await touch.perform(dict(action="down", u=0, v=0)))
            self.assertTrue(await touch.perform(dict(action="move", u=65535, v=65535)))
            await touch.release()
            sh.assert_awaited_with(
                "input touchscreen motionevent CANCEL 719 1347 && echo RELAY_INPUT_OK",
                3,
            )
            self.assertIsNone(touch.last)

    async def connect(self):
        return await self.client.ws_connect(
            "/session", headers={"Host": "localhost:9443"},
            origin="http://localhost:9443",
        )

    async def test_fresh_each_time(self):
        leases = []
        async def open_guest(path):
            reader = asyncio.StreamReader()
            writer = MagicMock(spec=asyncio.StreamWriter)
            leases.append((reader, writer))
            return reader, writer

        async def session(ws):
            await ws.send_json({"ready": True})
            await ws.receive()

        with (
            patch.object(asyncio, "open_unix_connection", open_guest),
            patch.object(station, "signal_loop", session),
        ):
            for n in range(2):
                async with await self.connect() as ws:
                    self.assertIn("fresh", (await ws.receive_json())["stage"])
                    self.assertEqual(len(leases), n + 1)
                    reader, writer = leases[-1]
                    reader.feed_data(b"READY\n")
                    self.assertTrue((await ws.receive_json())["ready"])
                    await ws.send_json({"type": "stop"})
                    await ws.receive()
                    writer.close.assert_called_once()

    async def test_failed_or_cancelled_boot(self):
        for cancel in (False, True):
            reader = asyncio.StreamReader()
            writer = MagicMock(spec=asyncio.StreamWriter)
            with (
                patch.object(asyncio, "open_unix_connection", return_value=(reader, writer)),
                patch.object(station, "signal_loop") as session,
            ):
                ws = await self.connect()
                await ws.receive_json()
                if cancel:
                    await ws.send_json({"type": "stop"})
                else:
                    reader.feed_eof()
                    self.assertIn("error", await ws.receive_json())
                await ws.receive()
                session.assert_not_awaited()
                writer.close.assert_called_once()

    async def test_pad_wire(self):
        async def mock_peer(http, ws):
            async def no_messages():
                await asyncio.Event().wait()

            return None, no_messages

        with (
            patch.object(station, "fresh_session", station.signal_loop),
            patch.object(android, "prepare"),
            patch.object(station, "connect_cvd", mock_peer),
            patch.object(android, "shell", return_value="RELAY_INPUT_OK") as shell,
        ):
            async with self.client.ws_connect(
                "/session",
                headers={"Host": "127.0.0.1:9443"},
                origin="http://127.0.0.1:9443",
            ) as ws:
                self.assertIn("stage", await ws.receive_json())
                self.assertTrue((await ws.receive_json())["dpad"])
                for key in ["UP", "RIGHT", "LEFT", "DOWN", "CENTER"]:
                    await ws.send_json({"type": "dpad", "key": key})
                    self.assertTrue((await ws.receive_json())["padOK"])
                    shell.assert_awaited_with(
                        "input dpad keyevent KEYCODE_DPAD_"
                        + key
                        + " && echo RELAY_INPUT_OK",
                        3,
                    )
                await ws.send_json({"type": "dpad", "key": "HOME"})
                self.assertFalse((await ws.receive_json())["padOK"])
                self.assertEqual(shell.await_count, 5)
                shell.side_effect = ["Physical size: 720x1348", "RELAY_INPUT_OK"]
                await ws.send_json(dict(type="pointer", action="tap", u=32768, v=32768))
                self.assertTrue((await ws.receive_json())["pointerOK"])
                shell.assert_awaited_with(
                    "input touchscreen tap 360 674 && echo RELAY_INPUT_OK", 3
                )
                await ws.send_json({"type": "stop"})

    async def test_access(self):
        h = {"Host": "localhost:9443"}
        for path in [
            "/",
            "/app.js",
            "/manifest.webmanifest",
            "/sw.js",
            "/192.png",
            "/512.png",
        ]:
            r = await self.client.get(path, headers=h)
            self.assertEqual(r.status, 200)
            await r.read()
        self.assertEqual(
            (await self.client.get("/", headers={"Host": "invalid.test"})).status, 403
        )
        with self.assertRaises(WSServerHandshakeError):
            await self.client.ws_connect(
                "/session", headers=h, origin="https://invalid.test"
            )

        async def mock_session(ws):
            await ws.send_json({"ready": True})
            await ws.receive()

        with patch.object(station, "fresh_session", mock_session):

            async def connect():
                return await self.client.ws_connect(
                    "/session", headers=h, origin="http://localhost:9443"
                )

            first = await connect()
            self.assertTrue((await first.receive_json())["ready"])
            second = await connect()
            self.assertIn("in use", (await second.receive_json())["error"])
            await second.close()
            await first.close()


class TestTunnel(AioHTTPTestCase):
    host = "44.148.209.191"
    origin = "http://" + host
    headers = {"Host": host, "X-Relay-Port": "8081"}

    async def get_application(self):
        import tempfile
        from pathlib import Path
        self.enterContext(patch.object(station, "ACCESS", None))
        base = station.APPROVALS
        folder = tempfile.TemporaryDirectory(dir=base if base.is_dir() else None)
        self.addCleanup(folder.cleanup)
        self.enterContext(patch.object(station, "HAMNET", self.origin))
        self.enterContext(patch.object(station, "APPROVALS", Path(folder.name)))
        self.enterContext(patch.object(station, "busy", asyncio.Lock()))
        return station.build()

    async def connect(self):
        return await self.client.ws_connect(
            "/session", headers=self.headers, origin=self.origin
        )

    async def test_isolated_listener(self):
        for headers in [
            {"Host": self.host},
            {"Host": "localhost:9443", "X-Relay-Port": "8081"},
            {"Host": "other.invalid", "X-Relay-Port": "8081"},
        ]:
            self.assertEqual((await self.client.get("/", headers=headers)).status, 403)
        with patch.object(station, "HAMNET", ""):
            self.assertEqual((await self.client.get("/", headers=self.headers)).status, 403)
        with self.assertRaises(WSServerHandshakeError):
            await self.client.ws_connect("/session", headers=self.headers, origin="http://localhost:9443")

    async def test_health_and_assets_dont_boot(self):
        with patch.object(station, "fresh_session") as start:
            for path in ["/", "/app.js", "/style.css", "/health"]:
                r = await self.client.get(path, headers=self.headers)
                self.assertEqual(r.status, 200)
                await r.read()
            self.assertTrue((await r.json())["approval_required"])
            start.assert_not_awaited()

    async def test_approval_is_single_use(self):
        async def mock_guest(ws, *, remote):
            self.assertTrue(remote)
            await ws.send_json({"ready": True})
            await ws.receive()

        with patch.object(station, "fresh_session", mock_guest):
            async with await self.connect() as ws:
                code = (await ws.receive_json())["approval"]
                self.assertFalse(station.busy.locked())
                with self.assertRaises(SystemExit):
                    station.approve("../bad")
                station.approve(code)
                self.assertTrue((await ws.receive_json())["ready"])
                with self.assertRaises(SystemExit):
                    station.approve(code)
                async with await self.connect() as second:
                    self.assertIn("in use", (await second.receive_json())["error"])
                await ws.send_json({"type": "stop"})
        self.assertFalse(list(station.APPROVALS.iterdir()))

    async def test_cancel_before_approval(self):
        with patch.object(station, "fresh_session") as start:
            async with await self.connect() as ws:
                code = (await ws.receive_json())["approval"]
                await ws.send_json({"type": "offer"})
                await ws.receive()
            with self.assertRaises(SystemExit):
                station.approve(code)
            start.assert_not_awaited()

    async def test_approval_timeout(self):
        with patch.object(station, "APPROVAL_SECONDS", 0.02), patch.object(station, "fresh_session") as start:
            async with await self.connect() as ws:
                await ws.receive_json()
                self.assertIn("expired", (await ws.receive_json())["error"])
            self.assertFalse(list(station.APPROVALS.iterdir()))
            start.assert_not_awaited()

    async def test_exact_hostname_and_matching_origin(self):
        host = "cr7cke-2.wg.hamnet.cloud"
        headers = dict(self.headers, Host=host)
        with patch.object(station, "HAMNET_HOST", host):
            for name in (self.host, host):
                response = await self.client.get("/health", headers=dict(headers, Host=name))
                self.assertTrue((await response.json())["approval_required"])
            for name in ("other.wg.hamnet.cloud", host + ".example"):
                r = await self.client.get("/", headers=dict(headers, Host=name))
                self.assertEqual(r.status, 403)
            with self.assertRaises(WSServerHandshakeError):
                await self.client.ws_connect("/session", headers=headers, origin=self.origin)
            async with self.client.ws_connect(
                "/session", headers=headers, origin="http://" + host
            ) as ws:
                self.assertIn("approval", await ws.receive_json())

    async def test_remote_display_uses_only_approved_socket(self):
        reader = asyncio.StreamReader()
        writer = MagicMock(spec=asyncio.StreamWriter)
        reader.feed_data(b"READY\n")
        frame = (station.ROOT / "192.png").read_bytes()
        with (
            patch.object(asyncio, "open_unix_connection", return_value=(reader, writer)),
            patch.object(android, "prepare"),
            patch.object(android, "screen_png", return_value=frame) as capture,
            patch.object(station, "signal_loop") as webrtc,
            patch.object(station.GuestTouch, "perform", return_value=True) as tap,
            patch.object(station, "HAMNET_HOST", "cr7cke-2.wg.hamnet.cloud"),
        ):
            host = station.HAMNET_HOST
            async with self.client.ws_connect(
                "/session", headers=dict(self.headers, Host=host), origin="http://" + host
            ) as ws:
                code = (await ws.receive_json())["approval"]
                capture.assert_not_awaited()
                station.approve(code)
                self.assertIn("fresh", (await ws.receive_json())["stage"])
                self.assertIn("display", (await ws.receive_json())["stage"])
                self.assertEqual((await ws.receive_json())["display"], "png")
                await ws.send_json({"type": "frame"})
                self.assertEqual(await ws.receive_bytes(), frame)
                await ws.send_json({"type": "pointer", "action": "tap", "u": 3, "v": 4})
                self.assertTrue((await ws.receive_json())["pointerOK"])
                tap.assert_awaited_once()
                with patch.object(station, "command_ok", return_value=True) as key:
                    await ws.send_json({"type": "keyboard", "key": "Enter"})
                    self.assertTrue((await ws.receive_json())["keyboardOK"])
                    key.assert_awaited_once_with("input keyevent KEYCODE_ENTER")
                    await ws.send_json({"type": "keyboard", "key": "arbitrary"})
                    self.assertFalse((await ws.receive_json())["keyboardOK"])
                await ws.send_json({"type": "frame"})
                self.assertTrue((await ws.receive_json())["unchanged"])
                await ws.send_json({"type": "stop"})
                await ws.receive()
            writer.close.assert_called_once()
            webrtc.assert_not_awaited()


class KeyboardTests(unittest.IsolatedAsyncioTestCase):
    async def test_keyboard_rejects_untrusted_commands(self):
        with patch.object(station, "command_ok") as command:
            for data in ({"key": "KEYCODE_POWER"}, {"key": "Home; exit"}, {"key": []},
                         {"text": "test\n"}, {"text": "a"*129}, {"text": "é"}, {"text": ""}):
                self.assertFalse(await station.display_keyboard(data))
            command.assert_not_awaited()

    async def test_text_punctuation_and_control_keys(self):
        import subprocess
        text = "".join(chr(n) for n in range(32, 127)) + "%s"
        with patch.object(station, "command_ok", return_value=True) as command:
            self.assertTrue(await station.display_keyboard({"text": text}))
            result = ""
            for call in command.await_args_list:
                cmd = call.args[0]
                self.assertRegex(cmd, r"""^input text "\$\(printf '(?:\\[0-7]{3})+'\)"$""")
                result += subprocess.check_output(
                    ["/bin/sh", "-c", cmd.replace("input text", "printf '%s'", 1)], text=True)
            self.assertEqual(result, text)
            self.assertTrue(await station.display_keyboard({"key": "Backspace"}))
            command.assert_awaited_with("input keyevent KEYCODE_DEL")

    async def test_swipe(self):
        touch = station.GuestTouch()
        touch.size = (360, 720)
        with patch.object(station, "command_ok", return_value=True) as command:
            self.assertTrue(await touch.swipe(dict(u=32768, v=49152, endU=32768, endV=16384)))
            command.assert_called_once_with("input touchscreen swipe 180 540 180 180 220")
            self.assertFalse(await touch.swipe(dict(u=1, v=1, endU=65536, endV=0)))
            command.assert_called_once()

import asyncio
import unittest
from unittest.mock import patch

from aiohttp import WSServerHandshakeError
from aiohttp.test_utils import AioHTTPTestCase

import android
import station


class TestOnboarding(unittest.TestCase):
    def test_prompts(self):
        def step(name, package=android.PKG, extra=""):
            return android.next_step(
                f'<hierarchy><node package="{package}" clickable="true" enabled="true" content-desc="{name}" bounds="[20,10][100,50]"/>{extra}</hierarchy>'
            )

        for name in ["Get Started", "Later", "Sign In"]:
            self.assertEqual(step(name), (name.lower(), (60, 30)))
        self.assertIsNone(step("Allow"))
        self.assertIsNone(step("Get Started", "other.app"))
        self.assertIsNone(
            step(
                "Sign In",
                extra=f'<node enabled="true" package="{android.PKG}" password="true"/>',
            )
        )
        self.assertIsNone(android.next_step("ERROR: could not get idle state."))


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

    async def test_pad_wire(self):
        async def mock_peer(http, ws):
            async def no_messages():
                await asyncio.Event().wait()

            return None, no_messages

        with (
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

        with patch.object(station, "signal_loop", mock_session):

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

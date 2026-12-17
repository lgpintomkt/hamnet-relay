import asyncio
from unittest.mock import patch

from aiohttp import WSServerHandshakeError
from aiohttp.test_utils import AioHTTPTestCase

import station


class AutomaticAudio(AioHTTPTestCase):
    worker = {"Host": "127.0.0.1:9443", "X-Relay-Port": "9443"}
    monitor = {"Host": "localhost:9443", "X-Relay-Port": "8080"}
    remote = {"Host": "44.148.209.191", "X-Relay-Port": "8081"}

    async def get_application(self):
        for name, value in dict(AUTO_AUDIO=True, HAMNET="http://44.148.209.191",
                                bridge=None, voice=None, audio_phase="waiting",
                                last_beat=0, audio_levels={}).items():
            self.enterContext(patch.object(station, name, value))
        return station.build()

    async def status(self):
        response = await self.client.get("/audio-status", headers=self.monitor)
        return await response.json()

    async def arm(self):
        ws = await self.client.ws_connect("/bridge", headers=self.worker,
                                          origin="http://127.0.0.1:9443")
        self.assertFalse((await self.status())["online"])
        await ws.send_json({"heartbeat": True})
        for _ in range(20):
            if (await self.status())["online"]:
                return ws
            await asyncio.sleep(.01)
        self.fail("worker did not register")

    async def test_isolation(self):
        self.assertEqual((await self.client.get("/audio-status", headers=self.remote)).status, 403)
        for headers in [self.remote, self.monitor]:
            with self.assertRaises(WSServerHandshakeError):
                await self.client.ws_connect("/bridge", headers=headers, origin="http://" + headers["Host"])
        async with await self.arm():
            self.assertEqual((await self.status())["phase"], "waiting")
            station.last_beat -= 12
            self.assertFalse((await self.status())["online"])
        with patch.object(station, "AUTO_AUDIO", False):
            async with self.client.ws_connect("/bridge", headers=self.monitor, origin="http://localhost:9443"):
                self.assertTrue((await self.status())["online"])

    async def test_boot_and_cleanup(self):
        async def boot(ws, remote):
            self.assertEqual((await self.status())["phase"], "starting_android" if remote else "local_session")
        async with await self.arm():
            with patch.object(station, "_fresh_session", boot):
                for remote in (True, False):
                    await station.fresh_session(None, remote=remote)
                    self.assertEqual((await self.status())["phase"], "waiting")

    async def test_voice_route_and_status(self):
        async with await self.arm() as ws:
            v = station.voice = station.Voice(station.bridge)
            station.audio_phase = "signaling"
            async with self.client.ws_connect("/voice", headers=self.remote,
                                               origin="http://44.148.209.191") as operator:
                await operator.send_str(v.key)
                await ws.send_json({"session": v.key, "ready": True})
                self.assertEqual(await operator.receive_str(timeout=2), "ready")
                await ws.send_json({"session": v.key, "levels": {"mic": 1, "key": v.key}})
                await operator.send_bytes(bytes(320))
                self.assertEqual(await ws.receive_bytes(timeout=2), bytes(320))
                await ws.send_bytes(v.key.encode() + bytes(320))
                self.assertEqual(await operator.receive_bytes(timeout=2), bytes(320))
                state = await self.status()
                self.assertEqual(state["levels"], {"mic": 1})
                self.assertEqual(state["phase"], "connected")
                self.assertTrue(state["operator"])
                self.assertNotIn(v.key, str(state))
                await ws.send_json({"session": v.key, "failed": True})
                await operator.receive(timeout=2)
                self.assertEqual((await self.status())["phase"], "webrtc_failed")

    async def test_failed_signal_visible(self):
        async with await self.arm():
            v = station.voice = station.Voice(station.bridge)
            with patch.object(station, "connect_cvd", side_effect=TimeoutError):
                await station.voice_peer(v)
            self.assertEqual((await self.status())["phase"], "signaling_failed")

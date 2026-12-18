"""Loopback integration test through the operator client and station."""
import asyncio
from pathlib import Path
import socket
import tempfile
import threading
from unittest.mock import patch

from aiohttp import ClientSession, DummyCookieJar, WSMsgType, WSServerHandshakeError, web
from aiohttp.test_utils import AioHTTPTestCase

import access
import operator_voice as op
import station


class VoiceTest(AioHTTPTestCase):
    async def get_application(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = access.Registry("station.toml.example", Path(folder.name) / "db")
        for key, value in dict(HAMNET_HOST=op.HOST, HAMNET="http://" + op.ADDRESS,
                               ACCESS=self.store, busy=asyncio.Lock(), bridge=None, voice=None).items():
            self.enterContext(patch.object(station, key, value))

        @web.middleware
        async def nginx(req, handler):
            headers = req.headers.copy()
            headers["X-Relay-Port"] = "8081" if req.host == op.HOST else "8080"
            return await handler(req.clone(headers=headers))

        app = station.build()
        app.middlewares.insert(0, nginx)
        return app

    async def test_complete_relay(self):
        async with asyncio.timeout(12):
            await self.exercise()

    async def test_video_relay(self):
        self.enterContext(patch.object(station, "DISPLAY", "balanced"))
        async with asyncio.timeout(12):
            await self.exercise(video=True)

    async def exercise(self, video=False):
        async def guest(ws, remote):
            self.assertTrue(remote)
            await station.screen_loop(ws)

        async def cvd(http, sink):
            async def send(data):
                await sink.send_json({"signal": {"received": data["type"]}})

            async def read():
                await asyncio.Future()
            return send, read

        self.enterContext(patch.object(station, "fresh_session", guest))
        self.enterContext(patch.object(station.android, "prepare"))
        self.enterContext(patch.object(station, "connect_cvd", cvd))
        server = op.ThreadingHTTPServer(("127.0.0.1", 0), op.Client)
        server.socks = None
        thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        local = "127.0.0.1:" + str(server.server_port)
        self.enterContext(patch.object(op, "LOCAL", local))
        self.enterContext(patch.object(op, "connect", lambda _: socket.create_connection(
            ("127.0.0.1", self.server.port), timeout=5)))
        origin = "http://" + local
        async with ClientSession(base_url=origin, cookie_jar=DummyCookieJar()) as client:
            page = await client.get("/")
            self.assertIn('data-operator="voice"', await page.text())
            for path in ("/bridge", "/station.py", "/../station.toml", "/sw.js"):
                self.assertEqual((await client.get(path)).status, 404)
            self.assertEqual((await client.get("/", headers={"Host": "invalid"})).status, 403)
            self.assertEqual((await client.post("/access/request", json={})).status, 403)
            with self.assertRaises(WSServerHandshakeError):
                await self.client.ws_connect("/bridge", headers={"Host": op.HOST}, origin="http://" + op.HOST)
            request = await client.post("/access/request", headers={"Origin": origin},
                                        json={"callsign": "CT1ABC"})
            self.assertEqual(request.status, 200)
            self.store.command(["approve", (await request.json())["code"]])
            cookie = {"Cookie": "relay_voice=" + request.cookies["relay_voice"].value}
            state = await client.get("/access", headers=cookie)
            self.assertEqual((await state.json())["status"], "approved")
            async with self.client.ws_connect("/bridge", headers={"Host": "localhost:9443"},
                                              origin="http://localhost:9443") as bridge:
                async with client.ws_connect("/session", headers=cookie, origin=origin) as screen:
                    await screen.receive_json()
                    key = (await screen.receive_json())["voice"]
                    self.assertTrue(key)
                    start = await bridge.receive_json()
                    self.assertEqual(start["start"], key)
                    if video:
                        self.assertEqual(start["display"], "balanced")
                        await bridge.send_json({"session": key, "video": True})
                    await bridge.send_json({"session": key, "signal": {"type": "offer"}})
                    self.assertEqual((await bridge.receive_json())["signal"]["received"], "offer")
                    async with client.ws_connect("/voice", origin=origin) as wrong:
                        await wrong.send_str("wrong")
                        self.assertEqual((await wrong.receive()).type, WSMsgType.CLOSE)
                    async with client.ws_connect("/voice", origin=origin) as voice:
                        await voice.send_str(key)
                        await bridge.send_json({"session": key, "ready": True})
                        self.assertEqual(await voice.receive_str(), "ready")
                        await voice.send_bytes(b"x" * 320)
                        self.assertEqual(await bridge.receive_bytes(), b"x" * 320)
                        await bridge.send_bytes(b"z" * 363)  # previous session
                        await bridge.send_bytes(key.encode() + b"y" * 320)
                        self.assertEqual(await voice.receive_bytes(), b"y" * 320)
                        if video:
                            with patch.object(station.android, "screen_png", return_value=b"PNG") as capture:
                                jpeg = b"\xff\xd8\xfftest\xff\xd9"
                                for i in range(3):
                                    await screen.send_json({"type": "frame"})
                                    request = await bridge.receive_json()
                                    self.assertEqual(request["width"], 540)
                                    token = bytes.fromhex(request["pull"])
                                    if i:
                                        await bridge.send_bytes(old + jpeg)
                                    if i == 0:
                                        # Audio must keep flowing during an outstanding display request.
                                        await bridge.send_bytes(key.encode() + b"a" * 320)
                                        self.assertEqual(await voice.receive_bytes(), b"a" * 320)
                                    await bridge.send_bytes(token + (jpeg if i < 2 else b""))
                                    old = token
                                    if i == 0:
                                        self.assertEqual(await screen.receive_bytes(), jpeg)
                                    elif i == 1:
                                        self.assertTrue((await screen.receive_json())["unchanged"])
                                    else:
                                        self.assertEqual(await screen.receive_bytes(), b"PNG")
                                capture.assert_awaited_once()
                                self.assertEqual(station.voice.stats["misses"], 1)
                                self.assertEqual(station.voice.stats["frames"], 2)
                        await screen.send_json({"type": "stop"})
                        await voice.receive()
                        self.assertTrue(voice.closed)
                        self.assertEqual((await bridge.receive_json())["end"], key)
                self.assertIsNone(station.voice)

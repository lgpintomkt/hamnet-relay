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
                               ACCESS=self.store, busy=asyncio.Lock()).items():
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

    async def exercise(self):
        async def guest(ws, remote):
            self.assertTrue(remote)
            self.assertEqual(ws[station.ONBOARDING], "exclude")
            await ws.send_json({"display": "png"})
            await ws.receive()

        self.enterContext(patch.object(station, "fresh_session", guest))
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
            async with client.ws_connect("/session?setup=exclude", headers=cookie, origin=origin) as ws:
                self.assertEqual(await ws.receive_json(), {"display": "png"})
                await ws.send_json({"type": "stop"})

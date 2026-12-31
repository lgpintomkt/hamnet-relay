import asyncio
import unittest
from unittest.mock import patch

from aiohttp import WSServerHandshakeError
from aiohttp.test_utils import AioHTTPTestCase

import station


class TestStation(AioHTTPTestCase):
    async def get_application(self):
        return station.build()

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


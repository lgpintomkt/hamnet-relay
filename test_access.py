import asyncio
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from aiohttp.test_utils import AioHTTPTestCase

import access
import station


class RegistryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name) / "grants.db"
        self.store = access.Registry("station.toml.example", self.db)

    def test_persistence_and_duration(self):
        with patch("access.time.time", return_value=1000):
            token, request = self.store.request("", " cr7cke ")
            self.assertEqual(request["expires"], 87400)
            self.assertEqual(request["callsign"], "CR7CKE")
            self.assertNotIn(token.encode(), self.db.read_bytes())
            code = request["code"]
            reopened = access.Registry("station.toml.example", self.db)
            self.assertIn(code, reopened.command(["pending"]))
            reopened.command(["approve", code])
            self.assertEqual(self.store.state(token)["expires"], 1000 + 30*86400)
            self.store.command(["extend", "CR7CKE", "7d"])
            self.assertEqual(self.store.state(token)["expires"], 1000 + 37*86400)
            with self.assertRaises(ValueError):
                self.store.command(["approve", code])
        with patch("access.time.time", return_value=1000 + 37*86400):
            self.assertEqual(self.store.state(token)["status"], "new")

    def test_expired_pending_and_rejection(self):
        with patch("access.time.time", return_value=1):
            token, data = self.store.request("", "ct1abc")
        self.assertEqual(self.store.state(token)["status"], "new")
        with self.assertRaises(ValueError):
            self.store.command(["approve", data["code"]])
        token, data = self.store.request("", "ct1abc")
        self.store.command(["reject", data["code"]])
        self.assertEqual(self.store.state(token)["status"], "new")

    def test_limit_revoke_and_single_use(self):
        self.store.limit = 1
        token, first = self.store.request("", "ct1abc")
        other, second = self.store.request("", "ct1abc")
        self.store.command(["approve", first["code"], "permanent"])
        self.assertIn("permanent", self.store.command(["users"]))
        with self.assertRaises(ValueError):
            self.store.command(["approve", second["code"]])
        self.store.command(["revoke", "ct1abc"])
        for key in token, other:
            self.assertEqual(self.store.state(key)["status"], "new")
        self.store.remember = False
        key, data = self.store.request("", "CT1ABC/P")
        self.store.command(["approve", data["code"], "7d"])
        self.assertEqual(self.store.state(key, consume=True)["status"], "approved")
        self.assertEqual(self.store.state(key, consume=True)["status"], "new")


class AccessTests(AioHTTPTestCase):
    host = "cr7cke-2.wg.hamnet.cloud"
    headers = {"Host": host, "X-Relay-Port": "8081", "Origin": "http://" + host}

    async def get_application(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = access.Registry("station.toml.example", Path(folder.name) / "db")
        self.enterContext(patch.object(station, "HAMNET", "http://44.148.209.191"))
        self.enterContext(patch.object(station, "HAMNET_HOST", self.host))
        self.enterContext(patch.object(station, "ACCESS", self.store))
        self.enterContext(patch.object(station, "busy", asyncio.Lock()))
        return station.build()

    async def test_cookie_and_guest(self):
        post = await self.client.post("/access/request", headers=self.headers,
                                      json={"callsign": "ct1abc"})
        cookie = post.cookies[access.COOKIE]
        self.assertTrue(cookie["httponly"])
        self.assertEqual(cookie["samesite"], "Strict")
        headers = dict(self.headers, Cookie=access.COOKIE + "=" + cookie.value)
        code = (await post.json())["code"]
        info = await (await self.client.get("/access", headers=headers)).json()
        self.assertEqual(info["code"], code)
        self.assertNotIn("authorization", info)
        self.assertNotIn(cookie.value, str(info))
        with patch.object(station, "fresh_session") as start:
            async with await self.client.ws_connect("/session", headers=headers) as ws:
                self.assertIn("error", await ws.receive_json())
            self.store.command(["approve", code])
            self.client.session.cookie_jar.clear()
            async with await self.client.ws_connect("/session", headers=self.headers) as ws:
                self.assertIn("error", await ws.receive_json())
            start.assert_not_awaited()
            for _ in range(2):
                async with await self.client.ws_connect("/session", headers=headers) as ws:
                    await ws.receive()
            self.assertEqual(start.await_count, 2)
            self.assertTrue(start.await_args.kwargs["remote"])
            await self.client.post("/access/forget", headers=headers, json={})
            async with await self.client.ws_connect("/session", headers=headers) as ws:
                self.assertIn("error", await ws.receive_json())
            self.assertEqual(start.await_count, 2)

    async def test_invalid_requests(self):
        for headers, call, expected in [
            (dict(self.headers, Origin="http://other.invalid"), "ct1abc", 403),
            (self.headers, "../invalid", 400),
            (self.headers, None, 400),
            ({"Host": "localhost:9443"}, "ct1abc", 403),
        ]:
            result = await self.client.post("/access/request", headers=headers, json={"callsign": call})
            self.assertEqual(result.status, expected)
        self.assertEqual(self.store.command(["pending"]), "No entries")

    async def test_live_reservation(self):
        token, state = self.store.request("", "CT1ABC")
        self.store.command(["approve", state["code"]])
        headers = dict(self.headers, Cookie=access.COOKIE + "=" + token)
        self.enterContext(patch.object(station, "AUTO_AUDIO", False))
        self.enterContext(patch.object(station, "GRACE", 2))
        self.enterContext(patch.object(station.android, "prepare"))
        start = self.enterContext(patch.object(station, "fresh_session",
                                               side_effect=mock_display_guest))
        async def resume(key, h=headers):
            ws = await self.client.ws_connect("/resume-session", headers=h)
            await ws.send_str(key)
            return ws, await ws.receive_json(timeout=2)

        async def wait_for(check):
            async with asyncio.timeout(2):
                while not check():
                    await asyncio.sleep(.01)

        async with asyncio.timeout(8):
            ws = await self.client.ws_connect("/session?resume=1", headers=headers)
            await ws.receive_json()
            key = (await ws.receive_json())["resume"]
            other, msg = await resume(key)
            self.assertTrue(msg["retry"])
            await other.close()
            await ws.send_json({"type": "visibility", "hidden": True})
            # Raw network loss without WebSocket CLOSE or an operator stop.
            ws._response.connection.transport.abort()
            await ws.close()
            await wait_for(lambda: station.reserved and station.reserved.waiting)
            self.assertTrue(station.busy.locked())
            for wrong, h in [(key, self.headers), ("wrong", headers)]:
                other, msg = await resume(wrong, h)
                self.assertIn("error", msg)
                await other.close()
            ws, msg = await resume(key)
            self.assertEqual(msg["display"], "png")
            await ws.close()
            await wait_for(lambda: station.reserved and station.reserved.waiting
                           and not station.reserved.waiting.done())
            ws, msg = await resume(key)
            self.assertEqual(msg["display"], "png")
            await ws.send_json({"type": "stop"})
            await ws.receive()
            await wait_for(lambda: not station.busy.locked())
            self.assertIsNone(station.reserved)
            start.assert_awaited_once()

    async def test_reservation_expiry_and_revocation(self):
        token, state = self.store.request("", "CT1ABC")
        self.store.command(["approve", state["code"]])
        slot = station.Reservation(token, "origin", None)
        self.assertTrue(slot.accepts(token, "origin", slot.key))
        self.assertFalse(slot.accepts(token, "other", slot.key))
        slot.revision = b"old"
        self.assertFalse(slot.accepts(token, "origin", slot.key))
        slot.revision = None
        self.store.forget(token)
        self.assertFalse(slot.accepts(token, "origin", slot.key))
        class Closed(dict):
            closed = True
        with patch.object(station, "GRACE", .01), patch.object(station, "attached_screen"):
            await slot.run(Closed())
        self.assertIsNone(station.reserved)


async def mock_display_guest(ws, remote):
    await station.screen_loop(ws)

import asyncio
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import access
import android
import profiles
import station


class Profiles(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "db"
        self.store = access.Registry("station.toml.example", self.db)
        self.token = self.approve()

    def approve(self):
        token, state = self.store.request("", "CT1ABC")
        self.store.command(["approve", state["code"]])
        return token

    def test_isolation_and_integrity(self):
        other = self.approve()
        profiles.save(self.store, self.token, b"private profile")
        self.assertNotIn(b"private profile", self.db.read_bytes())
        self.assertEqual(profiles.load(self.store, self.token), b"private profile")
        self.assertIsNone(profiles.load(self.store, other))
        with self.store.transaction() as db:
            db.execute("UPDATE profiles SET owner=?", (access.digest(other),))
        with self.assertRaises(android.Problem):
            profiles.load(self.store, other)

    def test_delete_and_forget(self):
        profiles.save(self.store, self.token, b"one")
        profiles.status(self.store, self.token, delete=True)
        self.assertFalse(profiles.status(self.store, self.token))
        profiles.save(self.store, self.token, b"two")
        self.store.forget(self.token)
        with self.store.transaction() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM profiles").fetchone()[0], 0)

    def test_revoke_blocks_write(self):
        self.store.command(["revoke", "CT1ABC"])
        with self.assertRaises(android.Problem):
            profiles.save(self.store, self.token, b"replacement")

    def test_oversize_preserves_previous(self):
        profiles.save(self.store, self.token, b"one")
        with patch.object(profiles, "LIMIT", 3), self.assertRaises(android.Problem):
            profiles.save(self.store, self.token, b"long")
        self.assertEqual(profiles.load(self.store, self.token), b"one")

    def disk(self, *parts):
        reader = asyncio.StreamReader()
        for part in parts:
            reader.feed_data(len(part).to_bytes(4, "big") + part)
        reader.feed_eof()
        return reader

    async def test_disk_round_trip(self):
        writer = MagicMock(spec=asyncio.StreamWriter)
        await profiles.finish(self.store, self.token, b"x"*32,
                              self.disk(b"one", b"two", b""), writer)
        writer.reset_mock()
        reader = asyncio.StreamReader()
        reader.feed_data(b"x"*32)
        await profiles.begin(self.store, self.token, reader, writer)
        data = b"".join(c.args[0] for c in writer.write.call_args_list)
        self.assertEqual(data, b"R" + bytes(3) + b"\x03one" + bytes(3) + b"\x03two" + bytes(4))
        profiles.status(self.store, self.token, delete=True)
        with self.store.transaction() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM overlay_blocks").fetchone()[0], 0)

    async def test_interrupted_save(self):
        writer = MagicMock(spec=asyncio.StreamWriter)
        await profiles.finish(self.store, self.token, b"x"*32, self.disk(b"old", b""), writer)
        old = profiles.load(self.store, self.token)
        with self.assertRaises(asyncio.IncompleteReadError):
            await profiles.finish(self.store, self.token, b"x"*32, self.disk(b"partial"), writer)
        self.assertEqual(profiles.load(self.store, self.token), old)
        reader = asyncio.StreamReader()
        reader.feed_data(b"y"*32)
        with self.assertRaises(android.Problem):
            await profiles.begin(self.store, self.token, reader, writer)

    async def test_disk_tampering(self):
        writer = MagicMock(spec=asyncio.StreamWriter)
        await profiles.finish(self.store, self.token, b"x"*32, self.disk(b"one-two-secret", b""), writer)
        self.assertNotIn(b"one-two-secret", self.db.read_bytes())
        with self.store.transaction() as db:
            db.execute("UPDATE overlay_blocks SET data=zeroblob(20)")
        reader = asyncio.StreamReader()
        reader.feed_data(b"x"*32)
        from cryptography.exceptions import InvalidTag
        with self.assertRaises(InvalidTag):
            await profiles.begin(self.store, self.token, reader, writer)

    async def test_lease_consent(self):
        for opt_in, disconnect in [(False, True), (True, False), (True, True)]:
            reader = asyncio.StreamReader()
            reader.feed_data(b"READY\n")
            writer = MagicMock(spec=asyncio.StreamWriter)
            class Socket(dict):
                send_json = AsyncMock()
                async def receive(self):
                    await asyncio.Future()
            ws = Socket({station.SAVE_REQUESTED: disconnect})
            if opt_in:
                ws[station.PROFILE_TOKEN] = self.token
            with (patch.object(asyncio, "open_unix_connection", return_value=(reader, writer)),
                  patch.object(station, "ACCESS", self.store),
                  patch.object(station, "SAVE_ENABLED", True),
                  patch.object(station, "screen_loop"),
                  patch.object(profiles, "begin") as restore,
                  patch.object(profiles, "finish") as capture):
                await station.fresh_session(ws, remote=True)
                writer.write.assert_called_once_with(b"P" if opt_in else b"T")
                self.assertEqual(restore.await_count, int(opt_in))
                self.assertEqual(capture.await_count, int(opt_in and disconnect))
                writer.close.assert_called_once()


from aiohttp.test_utils import AioHTTPTestCase
from aiohttp import WSServerHandshakeError


class ConsentRoute(AioHTTPTestCase):
    async def get_application(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = access.Registry("station.toml.example", Path(tmp.name) / "db")
        self.host = "44.148.209.191"
        self.headers = {"Origin": "http://" + self.host, "Host": self.host, "X-Relay-Port": "8081"}
        for k, v in dict(ACCESS=self.store, SAVE_ENABLED=True, busy=asyncio.Lock(),
                         HAMNET=self.headers["Origin"]).items():
            self.enterContext(patch.object(station, k, v))
        return station.build()

    async def test_routes(self):
        with patch.object(station, "SAVE_ENABLED", False), self.assertRaises(WSServerHandshakeError):
            await self.client.ws_connect("/profile-session", headers=self.headers)
        token, state = self.store.request("", "CT1ABC")
        h = dict(self.headers, Cookie=access.COOKIE + "=" + token)
        with patch.object(station, "fresh_session") as begin:
            async with self.client.ws_connect("/profile-session", headers=h) as ws:
                self.assertIn("error", await ws.receive_json())
            begin.assert_not_awaited()
            self.store.command(["approve", state["code"]])
            for endpoint in ["/session", "/profile-session"]:
                async with self.client.ws_connect(endpoint, headers=h) as ws:
                    await ws.receive()
                expected = token if endpoint == "/profile-session" else None
                self.assertEqual(begin.await_args.args[0].get(station.PROFILE_TOKEN), expected)
        profiles.save(self.store, token, b"example")
        data = await (await self.client.get("/access", headers=h)).json()
        self.assertTrue(data["saved"])
        self.assertNotIn(token, str(data))
        self.assertNotIn("example", str(data))
        result = await self.client.post("/access/delete-profile", headers=h, json={})
        self.assertEqual(result.status, 200)
        self.assertIsNone(profiles.load(self.store, token))

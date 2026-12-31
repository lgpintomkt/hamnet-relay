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



from aiohttp.test_utils import AioHTTPTestCase


class EphemeralOnly(AioHTTPTestCase):
    async def get_application(self):
        return station.build()

    async def test_no_profile_claim(self):
        for route in ("/profile-session", "/access/delete-profile"):
            response = await self.client.get(route, headers={"Host": "localhost:9443"})
            self.assertEqual(response.status, 404)

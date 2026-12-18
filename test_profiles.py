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

    async def test_transport_refuses_other_provider(self):
        with patch.object(android, "shell", return_value="* cloud") as shell:
            with self.assertRaises(android.Problem):
                await profiles.check_transport()
            shell.assert_awaited_once()

    async def test_permission_denied_disables_manager(self):
        replies = ["* " + profiles.TRANSPORT, "currently disabled", "",
                   "Package @pm@ with result: Success", "", ""]
        with patch.object(android, "shell", side_effect=replies) as shell:
            with self.assertRaisesRegex(android.Problem, "unavailable"):
                await profiles.check_transport()
            shell.assert_awaited_with("bmgr enable false")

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
                  patch.object(station, "screen_loop"),
                  patch.object(profiles, "restore") as restore,
                  patch.object(profiles, "capture") as capture):
                await station.fresh_session(ws, remote=True)
                self.assertEqual(restore.await_count, int(opt_in))
                self.assertEqual(capture.await_count, int(opt_in and disconnect))
                writer.close.assert_called_once()

    async def test_preflight_fallback(self):
        for accept in [True, False]:
            reader = asyncio.StreamReader()
            writer = MagicMock(spec=asyncio.StreamWriter)
            class Socket(dict):
                send_json = AsyncMock()
                async def receive(self, timeout=None):
                    if not any(c.args[0].get("profileUnavailable")
                               for c in self.send_json.await_args_list):
                        await asyncio.Future()
                    msg = MagicMock(type=station.WSMsgType.TEXT)
                    msg.json.return_value = {"type": "temporary" if accept else "stop"}
                    return msg
            ws = Socket({station.PROFILE_TOKEN: self.token, station.SAVE_REQUESTED: True})
            reader.feed_data(b"READY\n")
            with (patch.object(asyncio, "open_unix_connection", return_value=(reader, writer)) as lease,
                  patch.object(station, "ACCESS", self.store),
                  patch.object(station, "screen_loop") as display,
                  patch.object(profiles, "check_transport", side_effect=profiles.TransferUnavailable),
                  patch.object(profiles, "load") as load,
                  patch.object(profiles, "capture") as save):
                if accept:
                    await station.fresh_session(ws, remote=True)
                    self.assertNotIn(station.PROFILE_TOKEN, ws)
                else:
                    with self.assertRaises(android.Problem):
                        await station.fresh_session(ws, remote=True)
                lease.assert_awaited_once()
                self.assertEqual(display.await_count, int(accept))
                load.assert_not_called()
                save.assert_not_awaited()
                writer.close.assert_called_once()

    async def test_simulated_two_guest_round_trip(self):
        data = b"synthetic backup"
        archive = [data]

        async def shell(cmd, *args):
            if cmd == "bmgr list transports":
                return "* " + profiles.TRANSPORT
            if cmd == "bmgr enabled":
                return "Backup Manager currently disabled"
            if cmd.startswith("bmgr backupnow "):
                return "Package " + cmd.split()[-1] + " with result: Success"
            if cmd.startswith("test -r "):
                return "READY"
            if cmd.startswith("stat "):
                return str(len(archive[0]))
            if cmd.startswith("sha256sum "):
                return profiles.hashlib.sha256(archive[0]).hexdigest() + "  archive"
            if cmd.startswith("bmgr restore"):
                return android.PKG + "\nrestoreFinished: 0"
            return ""

        async def adb(service, timeout, *, payload=None, limit=None):
            if payload is not None:
                archive[0] = payload
            return archive[0]

        with patch.object(android, "shell", shell), patch.object(android, "_adb", adb):
            await profiles.capture(self.store, self.token)
            archive[0] = b"empty"
            await profiles.restore(self.store, self.token)
            self.assertEqual(archive[0], data)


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

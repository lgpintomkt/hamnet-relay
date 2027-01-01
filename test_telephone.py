"""Private IVR transport tests. Synthetic identities and fake station only."""
import asyncio
from array import array
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import AsyncMock, Mock, patch

from voip import runtime
from voip.ivr import Call
from voip.routes import KEYS
from voip.settings import settings

ID = "237370235232"
ROUTES = [dict(network="dmr", provider="brandmeister", destination="visible_group", ptt=True)]
ROUTES.extend(dict(network=n, ptt=True) for n in KEYS.values() if n != "dmr")
CAPS = dict(radio_routes=ROUTES, network_api=True, bridge_online=True, standby=dict(state="ready"))


class Telephone(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.writer = Mock(drain=AsyncMock())
        self.line = runtime.Line(self.writer, {name: bytes(320) for name in runtime.LINES})
        self.call = Call(lambda *_: b"ok", ROUTES, trusted_number=ID)
        self.line.approval = Mock()
        self.busy = asyncio.Lock()

    def keys(self, digits):
        for key in digits:
            self.line.keys.put_nowait((time.monotonic(), key))

    def test_toml(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "station.toml"
            text = Path("station.toml.example").read_text()
            path.write_text(text)
            self.assertIsNone(settings(path))
            text = text.replace("[voip]\nenabled = false", "[voip]\nenabled = true").replace(
                'number = ""', 'number = "12345"').replace('username = ""', 'username = "user"').replace(
                'registrar = ""', 'registrar = "sip.example"')
            path.write_text(text)
            self.assertEqual(settings(path)["local_port"], 5062)
            for entry in ('password = "secret"', 'bind = "0.0.0.0"', 'rtp_port = 5062'):
                path.write_text(text + "\n" + entry)
                with self.assertRaises(ValueError):
                    settings(path)

    def test_audio(self):
        pcm = array("h", [-32000, -1024, 0, 1024, 32000]*64)
        packet = runtime.encode(pcm.tobytes())
        self.assertEqual(len(packet), 320)
        result = array("h", runtime.decode(packet))
        self.assertEqual(result[2], 0)
        self.assertLess(max(abs(a-b) for a,b in zip(pcm,result)), 800)

    async def test_each_network(self):
        for digit, network in KEYS.items():
            call = Call(lambda *_: b"ok", ROUTES, trusted_number=ID)
            self.keys("1234561"+digit+"42#")
            await self.line.menu(call)
            self.assertEqual((call.phase, call.network, str(call.group)), ("connecting", network, "42"))
            await self.line.stop_wait()

    async def test_cancel_during_setup(self):
        started = asyncio.Event()
        async def serve(**kwargs):
            started.set()
            await asyncio.Future()
        reader = asyncio.StreamReader()
        registry = Mock(voip_number="123", remember=True, voip_destinations={})
        with patch("enrollment.authorize_phone", return_value=b"ok"):
            reader.feed_data(ID.encode()+b"\n"+b"".join(b"D"+bytes([k]) for k in b"123456119#"))
            handler = asyncio.create_task(runtime.handle(reader, self.writer, self.line.prompts,
                                          registry, self.busy, AsyncMock(return_value=CAPS), serve))
            await asyncio.wait_for(started.wait(), 2)
            self.assertTrue(self.busy.locked())
            reader.feed_eof()
            await asyncio.wait_for(handler, 2)
            self.assertFalse(self.busy.locked())
            self.writer.close.assert_called_once()

    async def test_busy(self):
        overview = AsyncMock()
        async with self.busy:
            await self.line.run(ID, None, self.busy, overview, None)
        overview.assert_not_called()

    async def test_lost_sip_releases(self):
        await self.exercise_ptt(lost=True)

    async def test_transmit(self):
        await self.exercise_ptt(lost=False)

    async def exercise_ptt(self, lost):
        for digit in "123456119#":
            self.call.digit(digit)
        self.call.connected(9)
        for digit in "*9":
            self.call.digit(digit)
        ws = Mock(send_str=AsyncMock(), send_json=AsyncMock(), send_bytes=AsyncMock())
        ws.receive_json = AsyncMock(side_effect=[{"ready":"fresh", "talkgroup":9},
            {"capture":True}, {"pressed":True}, {"result":"released"}])

        @asynccontextmanager
        async def socket():
            yield ws

        self.keys("9")  # Arrived before station readiness, must be discarded.
        task = asyncio.create_task(self.line.transmit(self.call, Mock(ptt=socket, group=9)))
        async with asyncio.timeout(2):
            while not self.call.armed_until:
                await asyncio.sleep(.01)
            await asyncio.sleep(.05)
            ws.send_json.assert_not_called()
            self.keys("9")
            while self.line.capture is None:
                await asyncio.sleep(.01)
            for _ in range(2):
                self.line.capture.put_nowait((time.monotonic(), bytes(320)))
            while self.call.phase != "transmitting":
                await asyncio.sleep(.01)
            for _ in range(2):
                self.line.capture.put_nowait((time.monotonic(), bytes(320)))
            while ws.send_bytes.await_count < 2:
                await asyncio.sleep(.01)
            if lost:
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
            else:
                self.line.stop.set()
                await task
        self.line.approval.assert_called_once()
        ws.send_json.assert_awaited_once_with({"down":"fresh"})
        ws.send_str.assert_awaited_once_with("up")
        if not lost:
            self.assertEqual(self.call.phase, "receiving")
        self.assertIsNone(self.line.capture)

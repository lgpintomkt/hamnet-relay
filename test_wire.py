"""Run with QSO_SOURCE pointing at a separate Headless 0.9.3 checkout."""
import asyncio
import os
import sys
import unittest
from unittest.mock import AsyncMock, patch

from aiohttp.test_utils import TestClient, TestServer
import headless
import station


@unittest.skipUnless(os.getenv("QSO_SOURCE"), "Requires Headless source")
class StreamHandoff(unittest.IsolatedAsyncioTestCase):
    async def test_two_sessions(self):
        self.enterContext(patch.dict(sys.modules))
        for name in ("android", "service", "transport", "bridge", "discovery", "radio", "ptt", "fast_reader", "mic_test"):
            sys.modules.pop(name, None)
        with patch.object(sys, "path", [os.environ["QSO_SOURCE"], *sys.path]):
            import service, bridge, android, transport
        boots = []
        touches = []
        worker = bridge.Worker()
        worker.socket = AsyncMock()
        worker.online = lambda: True

        async def manager(reader, writer):
            boots.append(1)
            writer.write(b"READY\n")
            await reader.read()
            writer.close()

        async def voice(stream):
            stream.ready = True
            while True:
                if stream.client:
                    await stream.queue.put(bytes(320))
                await asyncio.sleep(.04)

        async def touch(_, data):
            touches.append(data["action"])
            return True

        manager_server = await asyncio.start_server(manager, "127.0.0.1", 0)
        self.addCleanup(manager_server.close)
        self.enterContext(patch("asyncio.open_unix_connection",
            lambda _: asyncio.open_connection(*manager_server.sockets[0].getsockname())))
        self.enterContext(patch("service.Path.is_socket", return_value=True))
        self.enterContext(patch.object(bridge.Voice, "run", voice))
        self.enterContext(patch.object(transport.GuestTouch, "perform", touch))
        for name in ("shell", "verify_licence_prompt", "grant_microphone", "prepare", "advance_setup"):
            self.enterContext(patch.object(android, name))
        self.enterContext(patch.object(android, "screen_png", return_value=b"frame"))
        token = "z"*40
        server = await self.enterAsyncContext(TestServer(service.build(token, worker=worker, prewarm=True)))
        gateway = headless.Gateway(str(server.make_url("/")), token, "balanced")
        self.enterContext(patch.object(station, "HEADLESS", gateway))
        self.enterContext(patch.object(station, "busy", asyncio.Lock()))
        client = await self.enterAsyncContext(TestClient(TestServer(station.build())))
        opts = dict(headers={"Host": "localhost:9443"}, origin="http://localhost:9443")
        async with asyncio.timeout(10):
            for count in (1, 2):
                while await gateway.availability() != "ready":
                    await asyncio.sleep(.02)
                self.assertEqual(len(boots), count)
                async with client.ws_connect("/session?setup=exclude", **opts) as screen:
                    while True:
                        msg = await screen.receive_json()
                        self.assertNotIn("error", msg)
                        if "voice" in msg:
                            break
                    async with client.ws_connect("/voice", **opts) as audio:
                        await audio.send_str(msg["voice"])
                        self.assertEqual(await audio.receive_str(), "ready")
                        self.assertEqual(await audio.receive_bytes(), bytes(320))
                        await audio.send_bytes(bytes(320))
                        await screen.send_json({"type": "frame"})
                        self.assertEqual(await screen.receive_bytes(), b"frame")
                        for action in ("tap", "down", "up"):
                            await screen.send_json(dict(type="pointer", action=action, u=1, v=1))
                            self.assertTrue((await screen.receive_json())["pointerOK"])
                        self.assertEqual(len(boots), count)
                        await screen.send_json({"type":"stop"})
                        await screen.receive()
        self.assertEqual(touches, ["tap", "down", "up"]*2)
        self.assertEqual(worker.socket.send_bytes.await_count, 2)

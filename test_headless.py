import asyncio
import os
import unittest
from unittest.mock import patch

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

import headless
import station


class GatewayTest(unittest.IsolatedAsyncioTestCase):
    def test_selection(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(headless.configured())
            os.environ.update(RELAY_HEADLESS_MODE="external", HEADLESS_URL="http://station",
                              HEADLESS_TOKEN="s" * 40)
            with self.assertRaises(ValueError):
                headless.configured()
            os.environ["HEADLESS_URL"] = "https://station"
            self.assertEqual(headless.configured().base, "https://station/v1")
            os.environ["RELAY_HEADLESS_MODE"] = "managed"
            os.environ["HEADLESS_URL"] = "http://relay-station-backend-1:8787"
            with self.assertRaises(ValueError):
                headless.configured()

    async def test_remote(self):
        commands = []
        app = web.Application()
        token = "t" * 40

        async def handler(req):
            self.assertEqual(req.headers["Authorization"], "Bearer " + token)
            if req.path == "/v1/station":
                return web.json_response(dict(api_version="v1", streamed_standby=True,
                    standby={"state": "ready"}, busy=False, manager_socket=True, bridge_online=True))
            if req.method == "POST":
                commands.append(await req.json())
                return web.json_response({"id": "test", "lease_seconds": 60}, status=202)
            if req.method == "DELETE":
                commands.append("released")
                return web.Response(status=204)
            ws = web.WebSocketResponse()
            await ws.prepare(req)
            if req.path.endswith("/events"):
                await ws.send_json({"state": "ready", "stage": "Connected"})
            elif req.path.endswith("/control"):
                await ws.send_json({"ready": True})
                async for msg in ws:
                    commands.append(msg.json())
                    await ws.send_bytes(b"jpeg")
            else:
                await ws.send_str("ready")
                async for msg in ws:
                    await ws.send_bytes(msg.data)
            return ws

        app.router.add_route("*", "/v1/{tail:.*}", handler)
        async with TestServer(app) as server:
            gateway = headless.Gateway(str(server.make_url("/")), token, "balanced")
            self.enterContext(patch.object(station, "HEADLESS", gateway))
            origin = "http://44.148.209.191"
            self.enterContext(patch.object(station, "HAMNET", origin))
            self.enterContext(patch.object(station, "authorize", return_value=None))
            self.enterContext(patch.object(station, "ACCESS", None))
            self.enterContext(patch.object(station, "busy", asyncio.Lock()))
            async with TestClient(TestServer(station.build())) as client:
                headers = {"Host": "44.148.209.191", "X-Relay-Port": "8081"}
                ws = await client.ws_connect("/session?setup=exclude", headers=headers, origin=origin)
                self.assertEqual((await ws.receive_json(timeout=2))["stage"], "Connected")
                info = await ws.receive_json(timeout=2)
                self.assertEqual(info["display"], "png")
                self.assertNotIn(token, str(info))
                await ws.send_json({"type": "frame"})
                self.assertEqual(await ws.receive_bytes(timeout=2), b"jpeg")
                audio = await client.ws_connect("/voice", headers=headers, origin=origin)
                await audio.send_str(info["voice"])
                self.assertEqual(await audio.receive_str(timeout=2), "ready")
                await audio.send_bytes(bytes(320))
                self.assertEqual(await audio.receive_bytes(timeout=2), bytes(320))
                await audio.close()
                await ws.send_json({"type": "stop"})
                await ws.receive(timeout=2)
                self.assertEqual(commands, [{"display": "balanced", "audio": "relay",
                                             "require_standby": True, "licensed": True, "private": True},
                                            {"type": "frame"}, "released"])

    def test_external_launcher(self):
        import subprocess
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            docker = Path(tmp) / "docker"
            docker.write_text('#!/bin/sh\necho "$@"\n')
            docker.chmod(0o700)
            env = dict(PATH=tmp + ":" + os.environ["PATH"], RELAY_HEADLESS_MODE="external",
                       HEADLESS_URL="https://station.example.org", HEADLESS_TOKEN="s" * 40)
            result = subprocess.run(["bash", "start.sh"], env=env, check=True,
                                    capture_output=True, text=True)
            self.assertEqual(result.stdout.strip(),
                             "compose -f compose.yaml up -d --build --wait")

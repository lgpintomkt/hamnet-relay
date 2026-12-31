"""Media and station status must never start a guest."""
import asyncio
import unittest
from unittest.mock import patch
from aiohttp import web, WSServerHandshakeError
from aiohttp.test_utils import TestClient, TestServer

import headless
import station


class StationReadiness(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.data = dict(api_version="v1", streamed_standby=True, busy=False,
                         manager_socket=True, bridge_online=True, standby={"state": "preparing"})
        self.requests = []

        async def handler(req):
            self.requests.append((req.method, req.path))
            return web.json_response(self.data)
        api = web.Application()
        api.router.add_route("*", "/{tail:.*}", handler)
        server = await self.enterAsyncContext(TestServer(api))
        self.gateway = headless.Gateway(str(server.make_url("/")), "k"*40, "balanced")
        self.enterContext(patch.object(station, "HEADLESS", self.gateway))
        self.enterContext(patch.object(station, "busy", asyncio.Lock()))
        self.client = await self.enterAsyncContext(TestClient(TestServer(station.build())))
        self.headers = {"Host": "localhost:9443"}

    async def test_not_ready_cannot_claim(self):
        for state in ("disabled", "preparing", "retrying"):
            self.data["standby"]["state"] = state
            result = await self.client.get("/health", headers=self.headers)
            self.assertFalse((await result.json())["ready"])
            async with self.client.ws_connect("/session?setup=include", headers=self.headers,
                                              origin="http://localhost:9443") as ws:
                self.assertIn("error", await ws.receive_json())
        self.assertEqual(self.requests, [("GET", "/v1/station")]*6)

    async def test_status_filters_and_requires_media(self):
        self.data["standby"].update(state="ready", secret="test")
        for key in ("bridge_online", "manager_socket", "streamed_standby"):
            self.data[key] = False
            self.assertNotEqual(await self.gateway.availability(), "ready")
            self.data[key] = True
        result = await self.client.get("/health", headers=self.headers)
        data = await result.json()
        self.assertTrue(data["ready"])
        self.assertNotIn("secret", str(data))

    async def test_no_licence_no_claim_or_voice(self):
        async with self.client.ws_connect("/session", headers=self.headers,
                                          origin="http://localhost:9443") as ws:
            self.assertIn("licence", (await ws.receive_json())["error"])
        with self.assertRaises(WSServerHandshakeError):
            await self.client.ws_connect("/voice", headers=self.headers, origin="http://localhost:9443")
        self.assertEqual(self.requests, [])

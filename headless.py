"""HAMNET Relay client for QSO One Headless."""
import asyncio
import os
import secrets
from urllib.parse import urlsplit

from aiohttp import ClientSession, ClientTimeout, WSMsgType, web


class Problem(Exception):
    """An operator-safe station error."""


class Gateway:
    def __init__(self, base, token, profile):
        self.base = base.rstrip("/") + "/v1"
        self.headers = {"Authorization": "Bearer " + token}
        self.profile = profile
        self.voice_key = self.operator = self.audio = None
        self.ready = False
        self.snapshot = {}

    async def voice(self, request):
        if not self.voice_key or self.operator:
            raise web.HTTPForbidden()
        ws = web.WebSocketResponse(heartbeat=15, max_msg_size=512, compress=False)
        await ws.prepare(request)
        try:
            msg = await ws.receive(timeout=5)
            if (msg.type != WSMsgType.TEXT or self.operator or not self.voice_key
                    or not secrets.compare_digest(msg.data.encode(), self.voice_key.encode())):
                return ws
            self.operator = ws
            if self.ready:
                await ws.send_str("ready")
            async for msg in ws:
                if (self.operator is not ws or msg.type != WSMsgType.BINARY
                        or len(msg.data) != 320):
                    break
                if self.ready:
                    await self.audio.send_bytes(msg.data)
        finally:
            if self.operator is ws:
                self.operator = None
            await ws.close()
        return ws

    async def listen(self, audio):
        async for msg in audio:
            if msg.type == WSMsgType.TEXT and msg.data == "ready":
                self.ready = True
                if self.operator:
                    await self.operator.send_str("ready")
            elif msg.type == WSMsgType.BINARY and len(msg.data) == 320:
                if self.operator and self.ready:
                    await self.operator.send_bytes(msg.data)
            else:
                return

    async def availability(self):
        async with ClientSession(headers=self.headers, timeout=ClientTimeout(total=4),
                                 raise_for_status=True) as http:
            async with http.get(self.base + "/station", allow_redirects=False) as response:
                if response.status != 200:
                    return "offline"
                data = await response.json()
        if data.get("api_version") != "v1" or not data.get("streamed_standby"):
            return "upgrade"
        if data.get("busy"):
            return "occupied"
        if not data.get("manager_socket") or not data.get("bridge_online"):
            return "preparing"
        state = data.get("standby", {}).get("state")
        return state if state in ("ready", "disabled", "retrying") else "preparing"

    async def session(self, browser, options, race):
        if await self.availability() != "ready":
            raise Problem("Wait for the station to finish preparing.")

        async with ClientSession(headers=self.headers, timeout=ClientTimeout(total=15),
                                 raise_for_status=True) as http:
            url = self.base + "/sessions"
            options.update(display=self.profile, audio="relay", require_standby=True)
            async with http.post(url, json=options, allow_redirects=False, raise_for_status=False) as response:
                options.pop("login", None)
                if response.status == 409:
                    raise Problem("The warm station was claimed or changed. Check readiness again.")
                if response.status != 202:
                    raise ConnectionError("Station refused session")
                info = await response.json()
            path = url + "/" + info["id"]
            self.snapshot = info
            channels = {}

            async def renew():
                while True:
                    await asyncio.sleep(info["lease_seconds"] / 3)
                    async with http.post(path + "/heartbeat", allow_redirects=False) as r:
                        self.snapshot = await r.json()
                        if self.snapshot["state"] not in ("starting", "ready"):
                            return

            async def input_loop():
                async for msg in browser:
                    if msg.type != WSMsgType.TEXT or not channels:
                        return
                    kind = msg.json().get("type")
                    if kind == "stop":
                        return
                    if kind not in ("pointer", "frame", "keyboard", "dpad", "back", "hold", "visibility"):
                        return
                    await channels["control"].send_str(msg.data)

            async def forward(ws):
                async for msg in ws:
                    if msg.type == WSMsgType.BINARY:
                        await browser.send_bytes(msg.data)
                    elif msg.type == WSMsgType.TEXT:
                        await browser.send_str(msg.data)
                    else:
                        return

            async def connect():
                async with http.ws_connect(path + "/events", heartbeat=10) as events:
                    async with asyncio.timeout(450):
                        while True:
                            status = await events.receive_json()
                            await browser.send_json({"stage": status["stage"]})
                            if status["state"] == "ready":
                                break
                            if status["state"] != "starting":
                                raise ConnectionError("Guest unavailable")
                async with (http.ws_connect(path + "/control", heartbeat=10,
                                            max_msg_size=8388608) as control,
                            http.ws_connect(path + "/audio", heartbeat=10) as stream):
                    if not (await control.receive_json(timeout=10)).get("ready"):
                        raise Problem("Station controls unavailable.")
                    self.audio = stream
                    self.voice_key = secrets.token_urlsafe(32)
                    channels.update(control=control)
                    await browser.send_json({"display": "png", "voice": self.voice_key})
                    await race(forward(control), self.listen(stream))

            try:
                await race(input_loop(), connect(), renew())
            finally:
                operator = self.operator
                self.operator = self.audio = self.voice_key = None
                self.ready = False
                self.snapshot = {}
                try:
                    if operator:
                        await operator.close()
                finally:
                    async with http.delete(path, raise_for_status=False, allow_redirects=False):
                        pass


def configured():
    if not os.getenv("HEADLESS_URL") and not os.getenv("HEADLESS_TOKEN"):
        return None
    if len(os.getenv("HEADLESS_TOKEN", "").strip()) < 32:
        raise ValueError("Missing or short station token")
    base = os.environ["HEADLESS_URL"]
    target = urlsplit(base)
    if (not target.hostname or target.username or target.password or target.query
            or target.fragment or target.path.rstrip("/").endswith("/v1")
            or (target.scheme != "https" and not (
                target.scheme == "http" and target.hostname in ("127.0.0.1", "localhost", "::1")))):
        raise ValueError("Use HTTPS or a loopback Headless URL without /v1")
    profile = os.getenv("RELAY_DISPLAY", "balanced")
    if profile not in ("png", "balanced", "economy", "fast", "turbo"):
        raise ValueError("Unknown Relay display profile")
    return Gateway(base, os.environ["HEADLESS_TOKEN"], profile)

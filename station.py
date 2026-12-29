"""One backend per dedicated Cuttlefish device. Only normalized signaling crosses the API."""

import asyncio as a
import hashlib
import ipaddress
import logging
import os
import re
import secrets
import sys
import time
from pathlib import Path

from aiohttp import ClientError, ClientSession, TCPConnector, WSMsgType, web

import access
import profiles
import headless
import enrollment
import android
from android import Problem

HEADLESS = headless.configured()
ROOT = Path(__file__).parent / "web"
DEVICE = os.getenv("CVD_ID", "cvd_1-1-1")
EXTERNAL = os.getenv("PUBLIC_ORIGIN", "")
ORIGINS = {"http://localhost:9443", "http://127.0.0.1:9443"}
if EXTERNAL:
    if not re.fullmatch(r"https://[A-Za-z0-9.-]+(:[0-9]+)?", EXTERNAL):
        raise SystemExit(
            "PUBLIC_ORIGIN must be an HTTPS origin without a trailing slash"
        )
    ORIGINS.add(EXTERNAL)
HAMNET = os.getenv("HAMNET_ORIGIN", "")
if HAMNET:
    if (not re.fullmatch(r"http://[0-9.]+", HAMNET)
            or ipaddress.ip_address(HAMNET[7:]) not in ipaddress.ip_network("44.128.0.0/10")):
        raise SystemExit("HAMNET_ORIGIN must be an HTTP HAMNET IPv4 origin on port 80")
HAMNET_HOST = os.getenv("HAMNET_HOST", "").lower()
if HAMNET_HOST and (not HAMNET or not re.fullmatch(
    r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.wg\.hamnet\.cloud", HAMNET_HOST
)):
    raise SystemExit("Expected a single assigned hostname under wg.hamnet.cloud")


def tunnel_origins():
    origins = {HAMNET} if HAMNET else set()
    if HAMNET and HAMNET_HOST:
        origins.add("http://" + HAMNET_HOST)
    return origins


CONFIG = os.getenv("STATION_CONFIG")
ACCESS = access.Registry(CONFIG, "/var/lib/relay/owned/access.db") if CONFIG else None
APPROVALS = Path("/run/relay/owned")
GUEST_SOCKET = Path("/run/hamnet-relay/guest.sock")
APPROVAL_SECONDS = 120
CVD = "https://127.0.0.1:1443"
busy = a.Lock()


async def polled(http, ws):
    async with http.post(
        CVD + "/polled_connections", json={"device_id": DEVICE}, raise_for_status=True
    ) as resp:
        cid = (await resp.json(content_type=None))["connection_id"]
    if not re.fullmatch(r"[\w.-]+", cid):
        raise Problem("Invalid device connection.")
    route = CVD + "/polled_connections/" + cid

    async def send(payload):
        async with http.post(
            route + "/:forward", json={"payload": payload}, raise_for_status=True
        ):
            pass

    async def read():
        offset = 0
        while True:
            async with http.get(
                route + f"/messages?start={offset}", raise_for_status=True
            ) as r:
                messages = await r.json(content_type=None)
            for msg in messages:
                await ws.send_json({"signal": msg["payload"]})
                offset += 1
            await a.sleep(0.2)

    return send, read


async def connect_cvd(http, ws):
    try:
        peer = await http.ws_connect(CVD + f"/devices/{DEVICE}/connect", heartbeat=20)
        info = await peer.receive_json(timeout=5)
        if "device_info" not in info:
            await peer.close()
            return await polled(http, ws)
    except (ClientError, TimeoutError, TypeError):
        return await polled(http, ws)

    async def read():
        async for msg in peer:
            if msg.type != WSMsgType.TEXT:
                break
            obj = msg.json()
            if "payload" in obj:
                await ws.send_json({"signal": obj["payload"]})
            elif "error" in obj:
                break
        raise Problem("Android signaling stopped.")

    return peer.send_json, read


async def race(*jobs):
    tasks = [a.create_task(c) for c in jobs]
    try:
        done, _ = await a.wait(tasks, return_when=a.FIRST_COMPLETED)
        for t in done:
            t.result()
    finally:
        for t in tasks:
            t.cancel()
        await a.gather(*tasks, return_exceptions=True)


DPAD = {
    name: "input dpad keyevent KEYCODE_DPAD_" + name
    for name in ("UP", "DOWN", "LEFT", "RIGHT", "CENTER")
}


DPAD.update(
    {
        "NEXT": "input keyevent KEYCODE_TAB",
        "PREV": "input keycombination KEYCODE_SHIFT_LEFT KEYCODE_TAB",
        "ENTER": "input keyevent KEYCODE_ENTER",
    }
)


async def command_ok(command):
    # Legacy adb shell merges output into a single stream. Check the exit status
    # instead of treating harmless output as failure.
    out = await android.shell(command + " && echo RELAY_INPUT_OK", 3)
    return out.strip().endswith("RELAY_INPUT_OK")


class GuestTouch:
    def __init__(self):
        self.size = None
        self.last = None

    async def swipe(self, data):
        if self.last:
            return False
        start = await self.position(data.get("u"), data.get("v"))
        end = await self.position(data.get("endU"), data.get("endV"))
        if not start or not end:
            return False
        return await command_ok(
            f"input touchscreen swipe {start[0]} {start[1]} {end[0]} {end[1]} 220"
        )

    async def position(self, u, v):
        if not all(type(n) is int and 0 <= n <= 65535 for n in (u, v)):
            return None
        if not self.size:
            sizes = re.findall(
                r"(?:Physical|Override) size: (\d+)x(\d+)",
                await android.shell("wm size", 3),
            )
            if not sizes:
                return None
            self.size = tuple(map(int, sizes[-1]))
        w, h = self.size
        return u * w // 65536, v * h // 65536

    async def perform(self, data):
        action = data.get("action")
        if action not in ("tap", "down", "move", "up", "cancel"):
            return False
        if action in ("up", "cancel"):
            if not self.last:
                return False
            x, y = self.last
        else:
            if (action == "move") != bool(self.last):
                return False
            point = await self.position(data.get("u"), data.get("v"))
            if not point:
                return False
            x, y = point
        if action == "tap":
            return await command_ok(f"input touchscreen tap {x} {y}")
        if action in ("down", "move"):
            self.last = x, y
        ok = await command_ok(f"input touchscreen motionevent {action.upper()} {x} {y}")
        if action in ("up", "cancel") or not ok:
            self.last = None
        return ok

    async def release(self):
        if self.last:
            try:
                await self.perform({"action": "cancel"})
            except (TimeoutError, OSError, Problem, a.IncompleteReadError):
                pass


async def navigate(key):
    # Only these fixed navigation commands can reach ADB.
    if isinstance(key, str) and key in DPAD:
        return await command_ok(DPAD[key])
    return False


async def signal_loop(ws):
    async def notify(text):
        await ws.send_json({"stage": text})

    await a.wait_for(android.prepare(notify), 60)
    if ws.closed:
        return
    await notify("Linking display and audio")
    # Cuttlefish's self-signed HTTPS endpoint is fixed to loopback in its network namespace.
    async with ClientSession(
        connector=TCPConnector(ssl=False), trust_env=False
    ) as http:
        send, read = await connect_cvd(http, ws)
        touch = GuestTouch()
        await ws.send_json({"ready": True, "dpad": True, "pointer": True})

        async def receive():
            async for m in ws:
                if m.type != WSMsgType.TEXT:
                    break
                data = m.json()
                kind = data.get("type")
                if kind in ("offer", "answer"):
                    await send(dict(type=kind, sdp=data["sdp"]))
                elif kind == "ice-candidate":
                    await send(dict(type=kind, candidate=data["candidate"]))
                elif kind == "request-offer":
                    await send({"type": kind, "ice_servers": []})
                elif kind == "pointer":
                    try:
                        ok = await touch.perform(data)
                    except (TimeoutError, OSError, Problem, a.IncompleteReadError):
                        ok = False
                    await ws.send_json({"pointerOK": ok})
                elif kind == "dpad":
                    try:
                        ok = await navigate(data.get("key"))
                    except (TimeoutError, OSError, Problem, a.IncompleteReadError):
                        ok = False
                    await ws.send_json({"padOK": ok})
                elif kind == "back":
                    await android.shell("input keyevent KEYCODE_BACK")
                elif kind == "stop":
                    break

        try:
            await race(receive(), read())
        finally:
            await touch.release()


# The local station tab owns WebRTC. The remote browser can exchange only
# fixed-size audio frames, never SDP, ICE candidates or arbitrary control.
bridge = None
voice = None
PROFILE_TOKEN = web.ResponseKey("profile_token", str) if hasattr(web, "ResponseKey") else "profile_token"
SAVE_REQUESTED = web.ResponseKey("save_requested", bool) if hasattr(web, "ResponseKey") else "save_requested"
SAVE_ENABLED = HEADLESS is None and os.getenv("RELAY_OVERLAYS") == "1"
AUTO_AUDIO = os.getenv("RELAY_AUTO_AUDIO") == "1"
DISPLAY = os.getenv("RELAY_DISPLAY", "png")
# Width, JPEG quality, max active FPS, target image payload bytes/second.
PROFILES = {
    "economy": (360, 0.62, 4, 48000),
    "balanced": (540, 0.76, 10, 100000),
    "fast": (480, 0.65, 15, 200000),
    "turbo": (480, 0.60, 20, 350000),
}
# Idle wait and time spent at active speed following an input, in seconds.
DISPLAY_TIMING = {"fast": (0.25, 2.5), "turbo": (0.15, 3.0)}
audio_phase = "waiting"
audio_levels = {}
last_beat = 0.0


def bridge_online():
    return (bridge is not None and not bridge.closed and
            (not AUTO_AUDIO or time.monotonic() - last_beat < 10))


async def audio_status(req):
    if via_tunnel(req) or req.host not in ("localhost:9443", "127.0.0.1:9443"):
        raise web.HTTPForbidden()
    if HEADLESS:
        snapshot = HEADLESS.snapshot
        return web.json_response({"automatic": True, "online": HEADLESS.ready,
                                  "phase": "connected" if HEADLESS.ready else audio_phase,
                                  "operator": HEADLESS.operator is not None,
                                  "display": snapshot.get("frames", {}),
                                  "levels": snapshot.get("levels", {})})
    online = bridge_online()
    return web.json_response({"automatic": AUTO_AUDIO, "online": online,
                              "phase": audio_phase if online else "offline",
                              "display": voice.stats if voice else {},
                              "operator": bool(voice and voice.client is not None and
                                               not voice.client.closed),
                              "levels": audio_levels if online and voice else {}})


class Voice:
    def __init__(self, owner):
        self.owner = owner
        self.key = secrets.token_urlsafe(32)
        self.client = None
        self.ready = False
        self.video = False
        self.pending = None
        self.retry = 0
        self.stats = dict(source="starting", frames=0, bytes=0, samples=0, misses=0)

    def picture(self, data):
        # A fresh challenge per pull prevents late responses crossing sessions.
        if not self.pending or len(data) > 98304 + 17:
            return
        token, future = self.pending
        if not future.done() and data.startswith(token):
            jpeg = data[len(token):]
            valid = jpeg.startswith(b"\xff\xd8\xff") and jpeg.endswith(b"\xff\xd9")
            future.set_result(jpeg if valid else None)

    async def pull(self, profile):
        if (voice is not self or not self.video or self.owner.closed
                or time.monotonic() < self.retry):
            return None
        token = b"\x00" + secrets.token_bytes(16)
        future = a.get_running_loop().create_future()
        self.pending = token, future
        try:
            async with a.timeout(0.35):
                await self.owner.send_json({"session": self.key, "pull": token.hex(),
                                            "width": profile[0], "quality": profile[1]})
                jpeg = await future
                if jpeg and voice is self:
                    return jpeg
        except (TimeoutError, ConnectionError):
            pass
        finally:
            self.pending = None
        self.retry = time.monotonic() + 3
        self.stats["misses"] += 1
        return None

    async def close(self):
        global voice
        if voice is self:
            voice = None
        if self.pending and not self.pending[1].done():
            self.pending[1].set_result(None)
        if self.client:
            await self.client.close()
        if not self.owner.closed:
            await self.owner.send_json({"end": self.key})


async def operator_voice(req):
    if HEADLESS:
        if not via_tunnel(req) or req.headers.get("Origin") != "http://" + req.host:
            raise web.HTTPForbidden()
        return await HEADLESS.voice(req)
    current = voice
    if (not via_tunnel(req) or req.headers.get("Origin") != "http://" + req.host
            or not current or current.client):
        raise web.HTTPForbidden()
    ws = web.WebSocketResponse(heartbeat=15, max_msg_size=512, compress=False)
    await ws.prepare(req)
    try:
        try:
            msg = await ws.receive(timeout=5)
        except TimeoutError:
            return ws
        if (msg.type != WSMsgType.TEXT or current is not voice or current.client
                or msg.data != current.key):
            return ws
        current.client = ws
        if current.ready:
            await ws.send_str("ready")
        async for message in ws:
            if current is not voice or message.type != WSMsgType.BINARY or len(message.data) != 320:
                break
            if current.ready:
                await current.owner.send_bytes(message.data)
    finally:
        if current.client is ws:
            current.client = None
        await ws.close()
    return ws


async def station_bridge(req):
    if HEADLESS:
        raise web.HTTPForbidden()
    global bridge, last_beat, audio_phase, audio_levels
    automatic = req.headers.get("X-Relay-Port") == "9443"
    if (automatic != AUTO_AUDIO or via_tunnel(req) or req.host not in ("localhost:9443", "127.0.0.1:9443")
            or req.headers.get("Origin") != "http://" + req.host or bridge is not None):
        raise web.HTTPForbidden()
    ws = web.WebSocketResponse(heartbeat=20, compress=False, max_msg_size=131072)
    bridge = ws
    last_beat = float("-inf")
    try:
        await ws.prepare(req)
        async for message in ws:
            if message.type == WSMsgType.TEXT:
                data = message.json()
                if data.get("heartbeat") is True:
                    last_beat = time.monotonic()
                    continue
            current = voice
            if not current or current.owner is not ws:
                continue
            if message.type == WSMsgType.BINARY:
                if message.data.startswith(b"\x00"):
                    current.picture(message.data)
                    continue
                if (len(message.data) == 363 and message.data.startswith(current.key.encode())
                        and current.ready and current.client):
                    try:
                        await current.client.send_bytes(message.data[43:])
                    except ConnectionError:
                        pass
                continue
            if message.type != WSMsgType.TEXT:
                break
            if data.get("session") != current.key:
                continue
            if data.get("video") is True and DISPLAY in PROFILES:
                current.video = True
            elif isinstance(data.get("levels"), dict):
                audio_levels = {k: v for k, v in data["levels"].items()
                                if k in ("mic", "output", "micPeak", "outputPeak", "tx", "rx", "videoBytes", "decoded")
                                and type(v) is int and 0 <= v < 2**53}
            elif data.get("ready"):
                audio_phase = "connected"
                current.ready = True
                if current.client:
                    await current.client.send_str("ready")
            elif data.get("failed"):
                audio_phase = "webrtc_failed"
                await current.close()
            elif "signal" in data and hasattr(current, "forward"):
                await current.forward(data["signal"])
    finally:
        bridge = None
        if voice and voice.owner is ws:
            await voice.close()
    return ws


async def voice_peer(current):
    global audio_phase
    class Signals:
        async def send_json(self, data):
            if current is voice:
                await current.owner.send_json({"session": current.key, **data})

    try:
        async with ClientSession(connector=TCPConnector(ssl=False), trust_env=False) as http:
            current.forward, read = await a.wait_for(connect_cvd(http, Signals()), 20)
            if current is voice:
                audio_phase = "negotiating"
                await current.owner.send_json({"start": current.key, **(
                    {"display": DISPLAY} if DISPLAY in PROFILES else {})})
                await read()
    except Exception as exc:
        if current is voice:
            audio_phase = "signaling_failed"
        logging.warning("Audio bridge ended (%s)", type(exc).__name__)
    finally:
        if current is voice:
            await current.close()


# Physical and mobile keyboard input on the approved HAMNET display only.
DISPLAY_KEYS = {
    "Backspace": "KEYCODE_DEL", "Delete": "KEYCODE_FORWARD_DEL",
    "Enter": "KEYCODE_ENTER", "Tab": "KEYCODE_TAB", "Escape": "KEYCODE_ESCAPE",
    "Home": "KEYCODE_MOVE_HOME", "End": "KEYCODE_MOVE_END",
    **{"Arrow" + d.title(): "KEYCODE_DPAD_" + d for d in ("UP", "DOWN", "LEFT", "RIGHT")},
}


async def display_keyboard(data):
    key, text = data.get("key"), data.get("text")
    try:
        if isinstance(key, str) and text is None:
            if key == "Previous":
                return await navigate("PREV")
            if key == "SelectAll":
                return await command_ok("input keycombination KEYCODE_CTRL_LEFT KEYCODE_A")
            if key in DISPLAY_KEYS:
                return await command_ok("input keyevent " + DISPLAY_KEYS[key])
        if key is None and isinstance(text, str) and re.fullmatch(r"[ -~]{1,128}", text):
            # Android input text treats %s as a space. Keep literal %s in separate
            # arguments. Only octal digits from the browser reach the shell.
            parts = re.split(r"(?<=%)(?=s)", text)
            if len(parts) > 8:
                return False
            for part in parts:
                encoded = "".join("\\%03o" % ord(ch) for ch in part)
                if not await command_ok("input text \"$(printf '" + encoded + "')\""):
                    return False
            return True
    except (TimeoutError, OSError, Problem, a.IncompleteReadError):
        pass
    return False


AUTO_LOGIN = (os.getenv("RELAY_AUTO_LOGIN") == "1" and not SAVE_ENABLED
              and os.getenv("RELAY_DIALOG_PROBE") != "1")
REQUIRE_OTP = os.getenv("RELAY_REQUIRE_OTP") == "1"
LOGIN_TOKEN = web.ResponseKey("login_token", tuple) if hasattr(web, "ResponseKey") else "login_token"
ONBOARDING = web.ResponseKey("onboarding", str) if hasattr(web, "ResponseKey") else "onboarding"


# Static messages only. Never relay exception details, Android XML or typed text.
LOGIN_ERRORS = {
    "Unexpected login screen": "The expected login form did not appear. Check for a popup or app update.",
    "Field not empty": "A login field was already filled. Input stopped.",
    "Email focus": "Android could not confirm focus on the email field.",
    "Password focus": "Android could not confirm focus on the password field.",
    "Window transition": "Android had no focused window after submission.",
    "Permission controller": "An Android permission prompt remained open.",
    "Credential window": "An Android credential or autofill window remained open.",
    "System window": "Android System UI or the launcher took focus.",
    "Other window": "Another window remained in front of QSO One.",
    "Unverified permission window": "Android permission dialog ownership could not be verified.",
    "Obscured screen": "The Android screen could not be verified as QSO One.",
    "Screen unavailable": "Android did not return a readable screen.",
    "Screen unstable": "QSO One returned too late to verify the screen twice.",
    "App lost focus": "QSO One lost focus.",
    "Email input": "Android could not type the email.",
    "Password input": "Android could not type the password.",
    "Email readback": "The login form or email could not be verified after entering the email.",
    "Password readback": "The login form or email could not be verified after entering the password.",
    "Email mismatch": "The email changed before password entry.",
    "Unavailable control": "A required login control was disabled or unavailable.",
    "Invisible control": "A required login control was off screen.",
    "Sign-in not confirmed": "Submitted once. Android could not confirm the login form closed.",
    "Enrollment changed": "Enrollment changed. Refresh and check your saved login.",
}


def login_failure(exc, stage):
    if isinstance(exc, TimeoutError):
        reason = "Timed out"
    elif isinstance(exc, Problem):
        reason = LOGIN_ERRORS.get(str(exc), "Android or enrollment check failed")
    else:
        reason = "Android connection interrupted"
    logging.warning("QSO One auto login [%s] %s", stage, reason)
    return Problem(f"Auto login stopped ({stage}). {reason}")


async def screen_loop(ws):
    """Attach audio only for the lifetime of an approved screen session."""
    async def notify(text):
        await ws.send_json({"stage": text})

    if os.getenv("RELAY_NOTIFICATIONS") == "1":
        await android.shell("pm grant com.qsoone.qso_one android.permission.POST_NOTIFICATIONS")
    choices = ws.get(ONBOARDING, "")
    # Older clients sent "both" to opt OUT. Only the new explicit value opts in.
    licensed = choices in ("licensed", "both", "exclude", "include")
    await a.wait_for(android.prepare(notify, licensed=licensed,
                                     private=(choices != "include") if licensed else None), 60)
    login = ws.get(LOGIN_TOKEN)
    if AUTO_LOGIN and isinstance(login, tuple) and licensed:
        stage = "checking form"

        async def progress(message):
            nonlocal stage
            stage = {"Entering QSO One email": "email",
                     "Entering QSO One password": "password",
                     "Waiting for the QSO One login form to close": "after submit"}.get(message, stage)
            await notify(message)

        await notify("Checking the QSO One sign-in screen")
        try:
            async with a.timeout(85):
                await android.sign_in(lambda: enrollment.credentials(ACCESS, *login),
                                      display_keyboard, progress)
        except (Problem, TimeoutError, OSError, a.IncompleteReadError) as exc:
            raise login_failure(exc, stage) from None
    if os.getenv("RELAY_FAST_UI") == "1":
        try:
            await android.shell("settings put global window_animation_scale 0 && "
                                "settings put global transition_animation_scale 0 && "
                                "settings put global animator_duration_scale 0", 4)
        except (Problem, TimeoutError, OSError, a.IncompleteReadError):
            logging.warning("Could not disable guest animations")
    await notify("Loading Android display")
    slot = ws.get(RESUME)
    if not slot:
        return await attached_screen(ws)
    await slot.run(ws)


RESUME = web.ResponseKey("operator_resume", object) if hasattr(web, "ResponseKey") else "operator_resume"
ENDED = web.ResponseKey("operator_ended", bool) if hasattr(web, "ResponseKey") else "operator_ended"
GRACE = 120
reserved = None  # The station lock permits exactly one Android lease.


class Reservation:
    def __init__(self, owner, origin, revision):
        self.owner = owner
        self.origin = origin
        self.revision = revision
        self.key = secrets.token_urlsafe(32)
        self.waiting = None

    def accepts(self, token, origin, key):
        if (origin != self.origin or token != self.owner or not key.isascii()
                or not secrets.compare_digest(key, self.key)):
            return False
        if not ACCESS.remember or ACCESS.state(token)["status"] != "approved":
            return False
        if self.revision is not None:
            return enrollment.current_revision(ACCESS, token) == self.revision
        return not REQUIRE_OTP

    async def run(self, ws):
        global reserved
        reserved = self
        done = None
        try:
            while True:
                ws[RESUME] = self
                try:
                    await attached_screen(ws)
                except ConnectionError:
                    pass
                if ws.get(ENDED):
                    return
                # Input and voice have been released. Only the VM stays alive.
                if done:
                    done.set()
                self.waiting = a.get_running_loop().create_future()
                try:
                    if not ws.closed:
                        await ws.close(drain=False)
                    ws, done = await a.wait_for(self.waiting, GRACE)
                except TimeoutError:
                    return
                finally:
                    self.waiting = None
        finally:
            reserved = None
            if done:
                done.set()


async def resume_screen(request):
    origin = request.headers.get("Origin", "")
    if (not via_tunnel(request) or origin not in tunnel_origins()
            or origin != "http://" + request.host):
        raise web.HTTPForbidden()
    ws = web.WebSocketResponse(heartbeat=50, max_msg_size=131072, compress=False)
    await ws.prepare(request)
    try:
        msg = await ws.receive(timeout=10)
        slot = reserved
        if (msg.type != WSMsgType.TEXT or not slot or not slot.accepts(
                request.cookies.get(access.COOKIE, ""), origin, msg.data)):
            await ws.send_json({"error": "Session unavailable. Request a new session."})
        elif not slot.waiting or slot.waiting.done():
            await ws.send_json({"retry": True})
        else:
            done = a.Event()
            slot.waiting.set_result((ws, done))
            await done.wait()
    except (TimeoutError, ConnectionError):
        pass
    finally:
        await ws.close()
    return ws


async def attached_screen(ws):
    global voice, audio_phase, audio_levels
    if AUTO_AUDIO and not bridge_online():
        await notify("Waiting for station audio")
        for _ in range(50):
            if bridge_online():
                break
            await a.sleep(0.2)
    current = Voice(bridge) if bridge_online() else None
    audio_levels = {}
    audio_phase = "signaling" if current else "reconnect"
    voice = current
    task = a.create_task(voice_peer(current)) if current else None
    touch = GuestTouch()
    try:
        info = {"display": "png", "voice": current.key if current else None}
        if ws.get(RESUME):
            info["resume"] = ws[RESUME].key
        await ws.send_json(info)
        await screen_commands(ws, touch)
    finally:
        if task:
            task.cancel()
        try:
            await touch.release()
        finally:
            if task:
                await a.gather(task, return_exceptions=True)
                if voice is current:
                    await current.close()


async def screen_commands(ws, touch):
    # Keep release events responsive even when ADB capture or RF is slow.
    frame_requested = a.Event()
    clock = a.get_running_loop()

    current = voice
    profile = PROFILES.get(DISPLAY)
    idle_wait, active_time = DISPLAY_TIMING.get(DISPLAY, (0.45, 1.5))
    activity = a.Event()
    active_until = 0

    async def frames():
        previous = None
        earliest = 0
        while True:
            await frame_requested.wait()
            frame_requested.clear()
            await a.sleep(max(0, earliest - clock.time()))
            if (profile and current and current is voice and current.video
                    and time.monotonic() >= current.retry and clock.time() >= active_until):
                # A new command wakes idle polling without bypassing the RF budget.
                activity.clear()
                try:
                    await a.wait_for(activity.wait(), idle_wait)
                except TimeoutError:
                    pass
            start = clock.time()
            frame = await current.pull(profile) if profile and current else None
            fast = frame is not None
            if not fast:
                frame = await android.screen_png()
            digest = hashlib.sha256(frame).digest()
            interval = 1.0
            if fast:
                interval = max(1 / profile[2], len(frame) / profile[3] if digest != previous else 0)
            earliest = start + interval
            if current:
                stats = current.stats
                stats.update(source="jpeg" if fast else "png",
                             captureMs=round((clock.time() - start) * 1000))
                stats["samples"] += 1
                if digest != previous:
                    stats["frames"] += 1
                    stats["bytes"] += len(frame)
            if digest == previous:
                await ws.send_json({"unchanged": True})
            else:
                await ws.send_bytes(frame)
                previous = digest

    async def commands():
        nonlocal active_until
        deadline = 0
        hidden = False
        while True:
            if touch.last and clock.time() >= deadline:
                await touch.release()
            try:
                # Hidden tabs pause image polling. WebSocket heartbeats still
                # detect broken links and the held-touch deadline always wins.
                timeout = None if hidden else 45
                if touch.last:
                    timeout = max(0.01, deadline - clock.time())
                message = await ws.receive(timeout=timeout)
            except TimeoutError:
                if not touch.last:
                    return
                await touch.release()
                continue
            if message.type != WSMsgType.TEXT:
                return
            data = message.json()
            kind = data.get("type")
            if kind == "visibility" and ws.get(RESUME):
                hidden = data.get("hidden") is True
                if hidden:
                    await touch.release()
                continue
            if kind == "stop":
                ws[ENDED] = True
                if data.get("save") is True:
                    ws[SAVE_REQUESTED] = True
                return
            if kind == "frame":
                frame_requested.set()
            elif kind == "hold":
                if touch.last:
                    deadline = clock.time() + 4
            elif kind == "pointer" and data.get("action") in ("tap", "down", "move", "up", "cancel", "swipe"):
                if data["action"] == "swipe":
                    ok = await touch.swipe(data)
                else:
                    ok = await touch.perform(data)
                if ok and data["action"] in ("down", "move"):
                    deadline = clock.time() + 4
                await ws.send_json({"pointerOK": ok})
            elif kind == "keyboard":
                await ws.send_json({"keyboardOK": await display_keyboard(data)})
            elif kind == "back":
                await android.shell("input keyevent KEYCODE_BACK")
            else:
                raise Problem("Unsupported display command. Reload the page.")
            if kind in ("pointer", "keyboard", "back"):
                active_until = clock.time() + active_time
                activity.set()

    await race(commands(), frames())


async def fresh_session(ws, *, remote=False):
    global audio_phase
    audio_phase = "starting_android" if remote else "local_session"
    try:
        if HEADLESS:
            if ws.get(PROFILE_TOKEN):
                raise Problem("Saved disks are unavailable on this station.")
            choice = ws.get(ONBOARDING)
            options = {}
            if choice in ("licensed", "both", "exclude", "include"):
                options.update(licensed=True, private=choice != "include")
            if ws.get(LOGIN_TOKEN):
                options["login"] = list(enrollment.credentials(ACCESS, *ws[LOGIN_TOKEN]))
            return await HEADLESS.session(ws, remote, options, race)
        await _fresh_session(ws, remote=remote)
    finally:
        audio_phase = "waiting"


async def _fresh_session(ws, *, remote):
    token = ws.get(PROFILE_TOKEN) if remote else None
    fingerprint = None
    stage = "Starting your private Android disk. This can take several minutes." if token else "Starting a fresh Android device"
    await ws.send_json({"stage": stage})
    try:
        reader, writer = await a.open_unix_connection(str(GUEST_SOCKET))
    except OSError as exc:
        raise Problem("Fresh Android is unavailable. Check the guest manager.") from exc

    async def boot():
        nonlocal fingerprint
        if SAVE_ENABLED:
            writer.write(b"P" if token else b"T")
            await writer.drain()
        if token:
            try:
                async with a.timeout(210):
                    fingerprint = await profiles.begin(ACCESS, token, reader, writer)
            except (a.IncompleteReadError, ConnectionError) as exc:
                raise Problem("Private disk unavailable. Check the station manager or connect unchecked.") from exc
        if await a.wait_for(reader.readline(), 410 if token else 240) != b"READY\n":
            if token:
                raise Problem("Private Android boot failed. Saved data unchanged. Check the manager log.")
            raise Problem("Could not start a fresh Android device.")
        return True

    async def keepalive():
        # Consume websocket heartbeats while the disk archive is in transit.
        # No more operator control messages are acted on after Disconnect.
        while True:
            msg = await ws.receive()
            if msg.type in (WSMsgType.CLOSE, WSMsgType.CLOSED, WSMsgType.ERROR, WSMsgType.CLOSING):
                raise Problem("Browser disconnected during save.")

    async def monitor():
        await reader.read(1)
        raise Problem("Android guest manager disconnected.")

    try:
        # Process heartbeat pongs and cancellation while the VM boots. Only
        # one coroutine may read the browser socket at a time.
        startup = a.create_task(boot())
        browser = a.create_task(ws.receive())
        try:
            await a.wait((startup, browser), return_when=a.FIRST_COMPLETED)
        finally:
            browser.cancel()
            startup.cancel()
            await a.gather(browser, startup, return_exceptions=True)
        if browser.cancelled() and startup.result():
            display = screen_loop if remote else signal_loop
            if token:
                profiles.status(ACCESS, token)
            await race(display(ws), monitor())
            if token and ws.get(SAVE_REQUESTED):
                try:
                    async with a.timeout(360):
                        await race(profiles.finish(ACCESS, token, fingerprint, reader, writer), keepalive())
                except Exception as exc:
                    logging.warning("Profile save failed (%s)", type(exc).__name__)
                    raise Problem("Profile save failed. Previous backup unchanged. Check station support.") from None
                await ws.send_json({"saved": True})
    finally:
        writer.close()
        await writer.wait_closed()


def via_tunnel(req):
    return req.headers.get("X-Relay-Port") == "8081"


def approve(code):
    if not re.fullmatch(r"[0-9]{10}", code):
        raise SystemExit("Expected the ten digits shown in the browser")
    try:
        (APPROVALS / ("pending-" + code)).rename(APPROVALS / ("approved-" + code))
    except FileNotFoundError:
        raise SystemExit("Unknown or expired request") from None


async def authorize(ws):
    # Approval belongs to this socket. No HTTP endpoint can grant it.
    if len(list(APPROVALS.glob("pending-*"))) >= 8:
        raise Problem("Too many pending requests. Try again later.")
    code = f"{secrets.randbelow(10**10):010d}"
    pending = APPROVALS / ("pending-" + code)
    approved = APPROVALS / ("approved-" + code)
    if approved.exists():
        raise Problem("Please reconnect for a new code.")
    pending.touch(exist_ok=False)
    try:
        await ws.send_json({"approval": code, "expires": APPROVAL_SECONDS})
        async with a.timeout(APPROVAL_SECONDS):
            while not approved.exists():
                await a.sleep(0.5)
    except TimeoutError:
        raise Problem("Approval expired. Request a new session.") from None
    finally:
        pending.unlink(missing_ok=True)
        approved.unlink(missing_ok=True)


async def remote_session(ws):
    # Read pongs and disconnects while waiting. A pending visitor cannot
    # reserve the station or send input before the local owner approves.
    waiting = a.create_task(authorize(ws))
    browser = a.create_task(ws.receive())
    try:
        await a.wait((waiting, browser), return_when=a.FIRST_COMPLETED)
    finally:
        waiting.cancel()
        browser.cancel()
        await a.gather(waiting, browser, return_exceptions=True)
    if not browser.cancelled():
        return
    waiting.result()
    if busy.locked():
        raise Problem("Station in use. Try again later.")
    async with busy:
        await fresh_session(ws, remote=True)


async def browser_access(req):
    if not via_tunnel(req) or ACCESS is None:
        if req.method == "GET":
            return web.json_response({"enabled": False})
        raise web.HTTPForbidden()
    token = req.cookies.get(access.COOKIE, "")
    if req.method == "GET":
        state = ACCESS.state(token)
        state["requireOtp"] = REQUIRE_OTP
        if AUTO_LOGIN and ACCESS.remember and state["status"] == "approved":
            state["autoLogin"] = True
            state["hasLogin"] = enrollment.status(ACCESS, token)
            state["browserRef"] = access.digest(token)[:16]
            if not state["hasLogin"]:
                state["enrollmentEmail"] = ACCESS.enrollment_email
            with ACCESS.transaction() as db:
                state["legacyLogin"] = bool(db.execute("SELECT 1 FROM qso_login WHERE owner=?",
                                                        (access.digest(token),)).fetchone())
        if SAVE_ENABLED and ACCESS.remember and state["status"] == "approved":
            state["profiles"] = True
            state["saved"] = profiles.status(ACCESS, token)
        return web.json_response({"enabled": True, **ACCESS.public, **state})
    if req.headers.get("Origin") != "http://" + req.host or req.content_type != "application/json":
        raise web.HTTPForbidden()
    if req.path == "/access/remove-login":
        if not ACCESS.remember or ACCESS.state(token)["status"] != "approved":
            raise web.HTTPForbidden()
        enrollment.status(ACCESS, token, delete=True)
        return web.json_response({"ok": True})
    if req.path == "/access/delete-profile":
        if not ACCESS.remember or ACCESS.state(token)["status"] != "approved":
            raise web.HTTPForbidden()
        if busy.locked():
            return web.json_response({"error": "Delete when the station is idle."}, status=400)
        profiles.status(ACCESS, token, delete=True)
        return web.json_response({"saved": False})
    if req.path == "/access/forget":
        ACCESS.forget(token)
        response = web.json_response({"status": "new"})
        response.del_cookie(access.COOKIE)
        return response
    try:
        data = await req.json()
        token, state = ACCESS.request(token, data.get("callsign") if isinstance(data, dict) else None)
    except ValueError as exc:
        return web.json_response({"error": str(exc)}, status=400)
    response = web.json_response(state)
    response.set_cookie(access.COOKIE, token, httponly=True, samesite="Strict",
                        path="/", max_age=400 * 86400)
    return response


async def station(request):
    origin = request.headers.get("Origin", "")
    remote = via_tunnel(request)
    otp_session = request.path == "/otp-session"
    if otp_session and not (remote and AUTO_LOGIN and ACCESS and ACCESS.remember):
        raise web.HTTPForbidden()
    if remote and REQUIRE_OTP and not otp_session:
        raise web.HTTPForbidden()
    if request.path == "/profile-session" and not (
            remote and SAVE_ENABLED and ACCESS and ACCESS.remember):
        raise web.HTTPForbidden()
    allowed = tunnel_origins() if remote else ORIGINS
    if origin not in allowed or origin.split("://")[-1] != request.host:
        raise web.HTTPForbidden()
    ws = web.WebSocketResponse(heartbeat=50, max_msg_size=131072, compress=False)
    if busy.locked():
        await ws.prepare(request)
        await ws.send_json(
            {"error": "Station in use. Close the other Relay tab, then retry."}
        )
        await ws.close()
        return ws
    await ws.prepare(request)
    try:
        if remote and ACCESS is None:
            await remote_session(ws)
        elif busy.locked():
            raise Problem("Station in use. Try again later.")
        else:
            async with busy:
                if remote:
                    state = ACCESS.state(request.cookies.get(access.COOKIE, ""), consume=True)
                    if state["status"] != "approved":
                        raise Problem("Request approval before connecting.")
                    if request.path == "/profile-session":
                        if not SAVE_ENABLED or not ACCESS.remember:
                            raise Problem("Profile saving unavailable.")
                        ws[PROFILE_TOKEN] = request.cookies[access.COOKIE]
                    ws[ONBOARDING] = request.query.get("setup", "")
                    if otp_session:
                        if ws[ONBOARDING] not in ("include", "exclude"):
                            raise Problem("Confirm your licence first.")
                        token = request.cookies[access.COOKIE]
                        message = await ws.receive(timeout=8)
                        if message.type != WSMsgType.TEXT or len(message.data) > 6:
                            raise Problem("Enter a six-digit authenticator code.")
                        revision = enrollment.authorize(ACCESS, token, message.data)
                        ws[LOGIN_TOKEN] = (token, revision)
                    elif request.query.get("login"):
                        raise Problem("Reload WebDV to use authenticator sign-in.")
                    if (not HEADLESS and ACCESS.remember and request.query.get("resume") == "1"
                            and request.path != "/profile-session"):
                        ws[RESUME] = Reservation(request.cookies[access.COOKIE], origin,
                                                 revision if otp_session else None)
                        # A TCP reset cancels aiohttp's handler. Keep the station
                        # lock and guest monitor until the reservation ends.
                        job = a.create_task(fresh_session(ws, remote=True))
                        try:
                            await a.shield(job)
                        except a.CancelledError:
                            await job
                            raise
                    else:
                        await fresh_session(ws, remote=True)
                else:
                    await fresh_session(ws)
    except Exception as exc:
        logging.warning("Session ended (%s)", type(exc).__name__)
        if isinstance(exc, Problem):
            msg = str(exc)
        elif isinstance(exc, TimeoutError):
            msg = "The station took too long to respond. Check Android and retry."
        else:
            msg = "Cannot reach the Android stream. Check Cuttlefish and the device ID."
        if not ws.closed:
            try:
                await ws.send_json({"error": msg})
            except ConnectionError:
                pass
    finally:
        await ws.close()
    return ws


@web.middleware
async def protect(req, handler):
    if via_tunnel(req):
        if "http://" + req.host not in tunnel_origins():
            raise web.HTTPForbidden()
    elif req.host not in {o.split("://")[-1] for o in ORIGINS}:
        raise web.HTTPForbidden()
    response = await handler(req)
    if not response.prepared:
        response.headers.update(
            {
                "Content-Security-Policy": "default-src 'self'; connect-src 'self' ws://"
                + req.host
                + " wss://"
                + req.host
                + "; frame-ancestors 'none'; base-uri 'none'; object-src 'none'; form-action 'none'",
                "Permissions-Policy": "camera=(), microphone=(self), geolocation=()",
                "Cache-Control": "no-store",
                "Referrer-Policy": "no-referrer",
                "X-Content-Type-Options": "nosniff",
            }
        )
    return response


async def index(req):
    return web.FileResponse(ROOT / "index.html")


async def status(req):
    return web.json_response({"busy": busy.locked()})


async def health(req):
    # Opening the lease socket would itself start a guest.
    return web.json_response({"http": "ok", "busy": busy.locked(),
                              "guest_socket": GUEST_SOCKET.is_socket(),
                              "approval_required": via_tunnel(req)})


def build():
    if not re.fullmatch(r"[A-Za-z0-9_-]+", DEVICE):
        raise ValueError("Invalid CVD_ID")
    app = web.Application(middlewares=[protect])
    app.router.add_get("/", index)
    app.router.add_get("/status", status)
    app.router.add_get("/health", health)
    app.router.add_get("/access", browser_access)
    app.router.add_post("/access/request", browser_access)
    app.router.add_post("/access/forget", browser_access)
    app.router.add_get("/audio-status", audio_status)
    app.router.add_get("/bridge", station_bridge)
    app.router.add_get("/voice", operator_voice)
    app.router.add_get("/resume-session", resume_screen)
    app.router.add_get("/otp-session", station)
    app.router.add_post("/access/remove-login", browser_access)
    app.router.add_post("/access/delete-profile", browser_access)
    app.router.add_get("/profile-session", station)
    app.router.add_get("/session", station)
    app.router.add_static("/", ROOT)
    return app


if __name__ == "__main__":
    if len(sys.argv) > 1 and ACCESS is not None:
        try:
            print(ACCESS.command(sys.argv[1:]))
        except ValueError as exc:
            sys.exit(str(exc))
        sys.exit(0)
    if len(sys.argv) == 3 and sys.argv[1] == "approve":
        approve(sys.argv[2])
        print("Approved one WebDV request")
        sys.exit(0)
    if len(sys.argv) > 1:
        sys.exit("Start the HAMNET profile to manage authorizations")
    os.umask(0o007)
    for pattern in ("pending-*", "approved-*"):
        for stale in APPROVALS.glob(pattern):
            stale.unlink(missing_ok=True)
    web.run_app(
        build(),
        path="/run/relay/owned/app.sock",
        access_log=None,
        handler_cancellation=True,
    )

"""Relay-owned telephone session. SIP has no direct access to station credentials."""
import asyncio
from array import array
import logging
import math
from pathlib import Path
import time

import enrollment
from voip import gateway
from voip.audio_demo import waiting_second, tone
from voip.prompts import LINES

FRAME = 320
SOCKET = Path("/run/phone/owned/ivr.sock")
CLICK = waiting_second()
EXPAND = [max(-32768, min(32767, round(math.copysign(
    (256 ** (min(127, abs(x))/127)-1)*32768/255, x)))) for x in range(-128, 128)]


def decode(packet):
    if len(packet) != 320:
        raise ValueError("Invalid radio audio")
    return array("h", (EXPAND[x+128] for x in array("b", packet))).tobytes()


def encode(pcm):
    if len(pcm) != 640:
        raise ValueError("Invalid caller audio")
    return array("b", (math.floor(.5 + math.copysign(
        127 * math.log1p(255*abs(x)/32768)/math.log(256), x))
        for x in array("h", pcm))).tobytes()


async def cancel(task):
    if task:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


class Line:
    def __init__(self, writer, prompts):
        self.writer = writer
        self.prompts = prompts
        self.keys = asyncio.Queue(32)
        self.capture = self.waiting = None
        self.gesture = False
        self.approval = None
        self.stop = asyncio.Event()

    async def read(self, reader):
        while True:
            kind = await reader.readexactly(1)
            if kind == b"D":
                key = (await reader.readexactly(1)).decode("ascii")
                if key not in "0123456789*#":
                    raise ValueError("Bad digit")
                if self.gesture and key == "#":
                    self.stop.set()
                else:
                    self.keys.put_nowait((time.monotonic(), key))
            elif kind == b"A":
                frame = await reader.readexactly(FRAME)
                if self.capture is not None and not self.stop.is_set():
                    self.capture.put_nowait((time.monotonic(), frame))
            else:
                raise ValueError("Bad telephone frame")

    async def play(self, pcm, interrupt=True):
        due = time.monotonic()
        for start in range(0, len(pcm), FRAME):
            if interrupt and (not self.keys.empty() or self.stop.is_set()):
                return
            self.writer.write(pcm[start:start+FRAME].ljust(FRAME, b"\0"))
            await self.writer.drain()
            due = max(due + .02, time.monotonic())
            await asyncio.sleep(max(0, due-time.monotonic()))

    async def say(self, event, interrupt=True):
        await self.play(self.prompts.get(event, self.prompts["unavailable"]), interrupt)

    async def wait_sound(self):
        await self.say("connecting", False)
        await asyncio.sleep(.5)
        while True:
            await self.play(CLICK, False)

    async def stop_wait(self):
        await cancel(self.waiting)
        self.waiting = None
        while not self.keys.empty():
            self.keys.get_nowait()

    async def menu(self, call):
        event = call.phase
        while call.phase != "closed" and not call.tick():
            if event:
                if event == "destination" and call.network == "dmr":
                    event = "talkgroup"
                await self.say(event)
            async with asyncio.timeout_at(min(call.deadline, call.session_end)):
                _, key = await self.keys.get()
            event = call.digit(key)
            if event == "connecting":
                self.waiting = asyncio.create_task(self.wait_sound())
                return
            if call.phase == "closed":
                return

    async def media(self, call, radio):
        await self.stop_wait()
        await self.say("receiving")
        while call.phase == "receiving":
            if call.tick():
                return
            if self.keys.empty():
                await self.play(decode(await asyncio.wait_for(radio.receive(), 6)))
                continue
            _, key = self.keys.get_nowait()
            event = call.digit(key)
            if event == "preparing_ptt":
                await self.transmit(call, radio)
            elif event == "disconnecting":
                await self.say(event, False)
                return
            elif event in ("help", "status"):
                await self.say("help" if event == "help" else "released")

    async def transmit(self, call, radio):
        self.gesture = True
        self.down = False
        self.stop.clear()
        try:
            async with radio.ptt() as ws:
                job = asyncio.create_task(self.press(call, radio, ws))
                release = asyncio.create_task(self.stop.wait())
                try:
                    done, _ = await asyncio.wait((job, release), return_when=asyncio.FIRST_COMPLETED)
                    if job in done:
                        job.result()
                finally:
                    await cancel(job)
                    await cancel(release)
                    if self.down:
                        # Release even when SIP drops, approval expires or capture fails.
                        self.capture = None
                        await ws.send_str("up")
                        async with asyncio.timeout(3):
                            while True:
                                result = await ws.receive_json()
                                if result == {"result": "released"}:
                                    break
                                if result not in ({"pressed": True}, {"capture": True}):
                                    raise RuntimeError("Release unconfirmed")
                if self.down:
                    event = "released"
                else:
                    # Closing a preflight socket cannot authorize TX.
                    event = "blocked"
        finally:
            self.gesture = False
            self.stop.clear()
            self.capture = None
            while not self.keys.empty():
                self.keys.get_nowait()
        if call.phase == "closed":
            return
        call.armed_until = 0
        call._enter("releasing", 3)
        call.released()
        await self.say(event)

    async def press(self, call, radio, ws):
        ready = await ws.receive_json(timeout=44)
        nonce = ready.get("ready")
        target = ({"talkgroup": call.group} if call.network == "dmr" else radio.route.payload())
        if not isinstance(nonce, str) or not nonce or ready != {"ready": nonce, **target}:
            return
        if call.prepared(radio.group) != "ready_ptt":
            return
        # Discard any keys dialled before the station issued its nonce.
        while not self.keys.empty():
            if self.keys.get_nowait()[1] == "#":
                return
        await self.say("ready_ptt", False)
        try:
            async with asyncio.timeout_at(call.armed_until):
                _, digit = await self.keys.get()
        except TimeoutError:
            return
        if digit != "9" or self.stop.is_set() or not self.keys.empty() or call.digit(digit) != "pressing":
            return
        self.approval()
        self.down = True
        await ws.send_json({"down": nonce})
        if await ws.receive_json(timeout=2) != {"capture": True}:
            raise RuntimeError("Capture unavailable")
        self.capture = asyncio.Queue(6)

        async def packet():
            async with asyncio.timeout(.45):
                stamp, first = await self.capture.get()
                _, second = await self.capture.get()
            if time.monotonic() - stamp > .15:
                raise RuntimeError("Stale microphone audio")
            if not self.stop.is_set():
                await ws.send_bytes(encode(first + second))

        await packet()
        # Do not accumulate microphone samples during Android input acknowledgement.
        self.capture = None
        if await ws.receive_json(timeout=1) != {"pressed": True} or call.pressed() != "transmitting":
            raise RuntimeError("Transmit unconfirmed")
        # No synthesized speech, prompt or DTMF ever enters this socket.
        # Caller-only start indication. Never inject this into the uplink.
        self.capture = asyncio.Queue(6)
        self.writer.write(tone(880))
        while time.monotonic() < min(call.deadline, call.session_end) - .2:
            await packet()

    async def run(self, number, registry, busy, overview, serve):
        if busy.locked():
            return await self.say("STATION_BUSY", False)
        caps = await overview()
        if caps.get("busy") or caps.get("standby", {}).get("state") != "ready":
            return await self.say("STATION_NOT_READY", False)
        if not caps.get("network_api") or not caps.get("bridge_online"):
            return await self.say("unavailable", False)
        call = gateway.incoming(registry, caps, trusted_number=number)
        try:
            await self.say("welcome")
            await self.menu(call)
            if call.phase != "connecting":
                return
            async def monitor():
                while True:
                    await asyncio.sleep(2)
                    enrollment.check_phone(registry, call.identifier, call.revision)

            async def media(active, radio):
                self.approval = lambda: enrollment.check_phone(registry, active.identifier, active.revision)
                await self.media(active, radio)

            watch = asyncio.create_task(monitor())
            runner = asyncio.create_task(gateway.connect(call, registry, busy, serve, media, menu=self.menu))
            try:
                done, _ = await asyncio.wait((watch, runner), return_when=asyncio.FIRST_COMPLETED)
                if watch in done:
                    watch.result()
                result = runner.result()
            finally:
                await cancel(runner)
                await cancel(watch)
        finally:
            call.close()
            await self.stop_wait()
        await self.say(result, False)


async def handle(reader, writer, prompts, *args):
    line = Line(writer, prompts)
    receiver = session = None
    try:
        number = (await asyncio.wait_for(reader.readline(), 3)).decode("ascii").strip()
        receiver = asyncio.create_task(line.read(reader))
        session = asyncio.create_task(line.run(number, *args))
        done, _ = await asyncio.wait((session, receiver), return_when=asyncio.FIRST_COMPLETED)
        if session in done:
            session.result()
    except Exception as exc:
        logging.warning("Telephone session stopped (%s)", type(exc).__name__)
        if receiver and not receiver.done():
            try:
                await asyncio.wait_for(line.say("unavailable", False), 6)
            except Exception:
                pass
    finally:
        await cancel(receiver)
        await cancel(session)
        await line.stop_wait()
        writer.close()


def lifecycle(registry, busy, base, token):
    from qso_headless import standby
    serve = gateway.bind_sdk(base, token)
    prompts = {name: (Path("/app/prompts") / name).read_bytes() for name in LINES}

    async def start(app):
        tasks = set()

        async def accept(reader, writer):
            if tasks:
                writer.close()
                return
            task = asyncio.current_task()
            tasks.add(task)
            try:
                await handle(reader, writer, prompts, registry, busy, lambda: standby(base, token), serve)
            finally:
                tasks.discard(task)

        SOCKET.unlink(missing_ok=True)
        async with await asyncio.start_unix_server(accept, SOCKET, limit=4096):
            try:
                yield
            finally:
                for task in list(tasks):
                    await cancel(task)
                SOCKET.unlink(missing_ok=True)
    return start

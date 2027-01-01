"""Loopback PBX smoke test. No registrar, credentials or RF required."""
import asyncio
import re
import socket
import struct
import sys
import tempfile
from pathlib import Path


def udp():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))
    sock.setblocking(False)
    return sock


async def exercise_ivr(reader, writer, sip_audio, receive):
    """Use actual phone frames and IVR with synthetic enrollment and a fake station."""
    from unittest.mock import AsyncMock, Mock, patch
    from voip import runtime
    from voip.ivr import Call

    reached = asyncio.Event()
    released = asyncio.Event()
    busy = asyncio.Lock()
    routes = [dict(network="dmr", provider="brandmeister", destination="visible_group", ptt=True)]
    caps = dict(radio_routes=routes, network_api=True, bridge_online=True, standby=dict(state="ready"))
    prompts = {key: (Path("prompts") / key).read_bytes() for key in runtime.LINES}

    def incoming(registry, capabilities, trusted_number):
        assert trusted_number == "237370235232"
        return Call(lambda i, c: b"dummy" if c == "123456" else None,
                    routes, trusted_number=trusted_number)

    async def serve(**options):
        assert busy.locked() and options["network"] == "dmr" and options["destination"] == "9"
        reached.set()
        try:
            async def silence():
                await asyncio.sleep(.04)
                return bytes(320)
            await options["handler"](Mock(group=9, route=Mock(network="dmr"), receive=silence))
        finally:
            released.set()

    with patch.object(runtime.gateway, "incoming", incoming), patch("enrollment.check_phone"):
        task = asyncio.create_task(runtime.handle(reader, writer, prompts, None, busy,
                                                 AsyncMock(return_value=caps), serve))
        try:
            await asyncio.gather(sip_audio("123456119#"), receive())
            await asyncio.wait_for(reached.wait(), 2)
        except BaseException:
            await runtime.cancel(task)
            raise
    return task, released, busy


async def test(path, proxy=False, ivr=False):
    loop = asyncio.get_running_loop()
    with udp() as sip, udp() as rtp, udp() as spare:
        port = sip.getsockname()[1]
        local = spare.getsockname()[1]
        spare.close()
        target = ("127.0.0.1", local)
        cfg = dict(number="12345", username="test", registrar="127.0.0.1",
                   port=port, local_port=local, bind="127.0.0.1",
                   rtp_port=42100, trust_caller_id=True)
        if proxy:
            cfg.update(proxy_port=port, port=5060)
        async def message():
            raw, _ = await loop.sock_recvfrom(sip, 8192)
            return raw.decode()

        def send(lines, body=""):
            text = "\r\n".join(lines) + f"\r\nContent-Length: {len(body)}\r\n\r\n" + body
            sip.sendto(text.encode(), target)

        accepted = loop.create_future()
        async def accept(reader, writer):
            accepted.set_result((reader, writer))

        try:
            server = await asyncio.start_unix_server(accept, path)
        except PermissionError:
            print("Unix sockets restricted, using ephemeral loopback for the test only")
            server = await asyncio.start_server(accept, "127.0.0.1", 0)
            path = server.sockets[0].getsockname()
        proc = await asyncio.create_subprocess_exec(sys.executable, "-c",
            f"from voip.sip import run; run({cfg!r}, 'dummy', {path!r})")
        try:
            request = await message()
            assert request.startswith("REGISTER ")
            challenge = [s for s in request.splitlines() if s.startswith(
                ("Via:", "From:", "To:", "Call-ID:", "CSeq:"))]
            send(["SIP/2.0 401 Unauthorized"] + [s + ";tag=fake" if s.startswith("To:") else s
                                                 for s in challenge] +
                 ['WWW-Authenticate: Digest realm="loopback", nonce="relay-test", algorithm=MD5'])
            request = await message()
            assert request.startswith("REGISTER ") and 'Authorization: Digest' in request
            headers = [s for s in request.splitlines() if s.startswith(
                ("Via:", "From:", "To:", "Call-ID:", "CSeq:", "Contact:"))]
            send(["SIP/2.0 200 OK"] + [s + ";tag=fake" if s.startswith("To:") else s
                                        for s in headers] + ["Expires: 300"])
            await asyncio.sleep(.2)
            addr = f"127.0.0.1:{port}"
            uri = f"sip:12345@127.0.0.1:{local}"
            def command(method, to, body=""):
                send([f"{method} {uri} SIP/2.0",
                      f"Via: SIP/2.0/UDP {addr};branch=z9hG4bK{method}",
                      "Max-Forwards: 70", "Call-ID: relay-test@localhost",
                      f"From: <sip:237370235232@{addr}>;tag=test", to,
                      f"Contact: <sip:test@{addr}>",
                      f"CSeq: {2 if method == 'BYE' else 1} {method}",
                      "Content-Type: application/sdp"], body)

            command("INVITE", f"To: <{uri}>", "\r\n".join([
                "v=0", "o=test 123 123 IN IP4 127.0.0.1", "s=demo",
                "c=IN IP4 127.0.0.1", "t=0 0",
                f"m=audio {rtp.getsockname()[1]} RTP/AVP 0 101",
                "a=rtpmap:0 PCMU/8000", "a=rtpmap:101 telephone-event/8000",
                "a=fmtp:101 0-16", "a=sendrecv", ""]))
            while True:
                answer = await message()
                if answer.startswith("SIP/2.0 1"):
                    continue
                assert answer.startswith("SIP/2.0 200"), answer[:40]
                break
            peer = ("127.0.0.1", int(re.search(r"m=audio (\d+)", answer)[1]))
            to = next(s for s in answer.splitlines() if s.startswith("To:"))
            command("ACK", to)
            reader, writer = await accepted
            if not ivr:
                assert await reader.readline() == b"237370235232\n"
            async def audio(keys="5"):
                for seq in range(75 + 15*len(keys)):
                    digit, offset = divmod(seq-32, 15)
                    event = 0 <= digit < len(keys) and offset < 7
                    payload = (struct.pack("!BBH", "0123456789*#".index(keys[digit]),
                               10 | (128 if offset >= 4 else 0), min(800, (offset+1)*160))
                               if event else bytes([0x99])*160)
                    packet = struct.pack("!BBHII", 128, (101 if event else 0) |
                        (128 if not seq or (event and not offset) else 0), seq,
                        (seq-offset if event else seq)*160, 12345)
                    rtp.sendto(packet + payload, peer)
                    if not ivr:
                        writer.write(b"\x00\x10"*160)
                        await writer.drain()
                    await asyncio.sleep(.02)
            async def receive():
                while True:
                    packet, _ = await loop.sock_recvfrom(rtp, 2048)
                    if len(packet) >= 172 and any(b != 255 for b in packet[12:]):
                        return
            async def frames():
                keys = b""
                sound = False
                for _ in range(70):
                    kind = await reader.readexactly(1)
                    if kind == b"D":
                        keys += await reader.readexactly(1)
                    else:
                        assert kind == b"A"
                        sound |= any(await reader.readexactly(320))
                assert keys == b"5" and sound, (keys, sound)
            if ivr:
                session, released, busy = await exercise_ivr(reader, writer, audio, receive)
            else:
                await asyncio.gather(audio(), frames(), receive())
            command("BYE", to)
            if ivr:
                await session
                assert released.is_set() and not busy.locked()
                print("Verified IVR prompts, dummy code, consent, DMR group 9 and cleanup")
            else:
                await reader.read()
            writer.close()
            print("Passed REGISTER, INVITE, PCMU, RFC 4733 and BYE")
        finally:
            server.close()
            if proc.returncode is None:
                proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), 4)
            except TimeoutError:
                proc.kill()
                await proc.wait()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        for proxy in (False, True):
            print("Local proxy" if proxy else "Direct")
            asyncio.run(asyncio.wait_for(test(str(Path(folder)/"ivr.sock"), proxy, "--ivr" in sys.argv), 20))

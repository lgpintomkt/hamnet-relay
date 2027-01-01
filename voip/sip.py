"""One inbound SIP call. The private socket carries only caller ID, keys and PCM."""
import collections
import logging
from pathlib import Path
import re
import signal
import socket
import time

import pjsua2 as pj

from voip.settings import settings

SOCKET = "/run/phone/owned/ivr.sock"
FRAME = 320  # 20 ms, signed little-endian 8 kHz mono
SILENCE = bytes(FRAME)


class Port(pj.AudioMediaPort):
    def __init__(self):
        super().__init__()
        self.rx = collections.deque(maxlen=5)
        self.tx = collections.deque(maxlen=8)
        fmt = pj.MediaFormatAudio()
        fmt.type = pj.PJMEDIA_TYPE_AUDIO
        fmt.clockRate, fmt.bitsPerSample, fmt.channelCount = 8000, 16, 1
        fmt.frameTimeUsec = 20000
        self.createPort("relay", fmt)

    def onFrameRequested(self, frame):
        pcm = self.tx.popleft() if self.tx else SILENCE
        frame.type = pj.PJMEDIA_FRAME_TYPE_AUDIO
        frame.buf = pj.ByteVector(pcm)
        frame.size = FRAME

    def onFrameReceived(self, frame):
        if frame.type == pj.PJMEDIA_FRAME_TYPE_AUDIO and frame.size == FRAME:
            self.rx.append(bytes(frame.buf))


class Phone(pj.Call):
    def __init__(self, account, call_id):
        super().__init__(account, call_id)
        self.port = self.link = None
        self.closed = self.confirmed = self.failed = False
        self.pending = bytearray()
        self.last_rx = time.monotonic()
        self.last_count = -1
        self.number = ""

    def finish(self):
        if self.link:
            self.link.close()
            self.link = None
        self.closed = True

    def onCallState(self, prm):
        state = self.getInfo().state
        if state == pj.PJSIP_INV_STATE_DISCONNECTED:
            self.finish()
        elif state == pj.PJSIP_INV_STATE_CONFIRMED:
            self.confirmed = True

    def onCallMediaState(self, prm):
        try:
            audio = self.getAudioMedia(-1)
            if self.port:
                self.failed = True  # never carry TX over a renegotiation
                return
            self.port = Port()
            audio.startTransmit(self.port)
            self.port.startTransmit(audio)
        except Exception:
            self.failed = True

    def onDtmfDigit(self, prm):
        if (self.link and prm.method == pj.PJSUA_DTMF_METHOD_RFC2833
                and re.fullmatch("[0-9*#]", prm.digit)):
            try:
                self.link.sendall(b"D" + prm.digit.encode())
            except OSError:
                self.failed = True

    def onCallTransferRequest(self, prm):
        prm.statusCode = 403

    def pump(self, path):
        now = time.monotonic()
        if self.failed or now - self.last_rx > 12:
            raise ConnectionError
        if not self.confirmed or not self.port:
            return
        if self.link is None:
            self.link = socket.socket(socket.AF_UNIX if isinstance(path, str) else socket.AF_INET)
            self.link.settimeout(1)
            self.link.connect(path)
            self.link.sendall(self.number.encode() + b"\n")
            self.link.setblocking(False)
        # A null audio device clocks silence even on RTP loss.
        count = self.getStreamStat(0).rtcp.rxStat.pkt
        if count != self.last_count:
            self.last_count = count
            self.last_rx = now
        while self.port.rx:
            pcm = self.port.rx.popleft()
            if now - self.last_rx < .35:
                self.link.sendall(b"A" + pcm)
        try:
            data = self.link.recv(FRAME * 8)
        except BlockingIOError:
            return
        if not data:
            raise ConnectionError
        self.pending.extend(data)
        while len(self.pending) >= FRAME:
            self.port.tx.append(bytes(self.pending[:FRAME]))
            del self.pending[:FRAME]


class Account(pj.Account):
    active = None
    registered = False

    def onRegState(self, prm):
        self.registered = self.getInfo().regIsActive
        if self.marker:
            if self.registered:
                self.marker.touch()
            else:
                self.marker.unlink(missing_ok=True)
        logging.info("SIP registration status %s", prm.code)

    def onIncomingCall(self, prm):
        phone = Phone(self, prm.callId)
        answer = pj.CallOpParam()
        info = phone.getInfo()
        target = re.search(r"sip:([^@;>]+)@", info.localUri)
        uri = info.remoteUri.rsplit("<", 1)[-1]
        caller = re.match(r"sip:([0-9]{6,32})@", uri)
        if (not self.registered or prm.rdata.srcAddress != self.peer
                or not target or target[1] not in (self.cfg["number"], self.cfg["username"])):
            answer.statusCode = 403
        elif self.active:
            answer.statusCode = 486
        else:
            self.active = phone
            if caller and self.cfg["trust_caller_id"]:
                phone.number = caller[1]
            answer.statusCode = 200
        phone.answer(answer)


def run(cfg, secret, path=SOCKET):
    peer = socket.gethostbyname(cfg["registrar"])
    endpoint = pj.Endpoint()
    endpoint.libCreate()
    opts = pj.EpConfig()
    opts.uaConfig.threadCnt = 0
    opts.uaConfig.mainThreadOnly = True
    opts.logConfig.level = opts.logConfig.consoleLevel = 0
    opts.medConfig.clockRate = opts.medConfig.sndClockRate = 8000
    opts.medConfig.audioFramePtime = 20
    opts.medConfig.noVad = True
    endpoint.libInit(opts)
    transport = pj.TransportConfig()
    transport.boundAddress, transport.port = cfg["bind"], cfg["local_port"]
    udp = endpoint.transportCreate(pj.PJSIP_TRANSPORT_UDP, transport)
    endpoint.libStart()
    endpoint.audDevManager().setNullDev()
    for codec in endpoint.codecEnum2():
        endpoint.codecSetPriority(codec.codecId, 200 if codec.codecId.startswith(("PCMU/", "PCMA/")) else 0)
    account = Account()
    account.cfg = cfg
    account.marker = Path("/tmp/registered") if path == SOCKET else None
    if account.marker:
        account.marker.unlink(missing_ok=True)
    account.peer = f"{peer}:{cfg['port']}"
    config = pj.AccountConfig()
    config.sipConfig.transportId = udp
    config.idUri = f"sip:{cfg['number']}@{cfg['registrar']}:{cfg['port']}"
    config.regConfig.registrarUri = "sip:" + account.peer
    config.sipConfig.authCreds.append(pj.AuthCredInfo("digest", "*", cfg["username"], 0, secret))
    config.mediaConfig.transportConfig.port = cfg["rtp_port"]
    config.mediaConfig.transportConfig.boundAddress = cfg["bind"]
    if "proxy_port" in cfg:
        # Match the loopback client used by HAMNET-HOIP's gateway command.
        account.peer = f"127.0.0.1:{cfg['proxy_port']}"
        config.sipConfig.proxies.append("sip:" + account.peer + ";lr")
        config.regConfig.proxyUse = 2
        config.natConfig.contactRewriteUse = 1
        config.mediaConfig.transportConfig.publicAddress = "127.0.0.1"
    account.create(config)
    phone = None
    stop = []
    signal.signal(signal.SIGTERM, lambda *_: stop.append(True))
    try:
        while not stop:
            endpoint.libHandleEvents(10)
            phone = account.active
            if phone is None:
                continue
            if phone.closed:
                account.active = None
                continue
            try:
                phone.pump(path)
            except Exception:
                logging.info("Ending telephone session")
                phone.finish()
                if phone.isActive():
                    phone.hangup(pj.CallOpParam())
    finally:
        if account.active:
            account.active.finish()
        endpoint.hangupAllCalls()
        account.shutdown()
        account.active = None
        phone = None
        endpoint.libDestroy()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    cfg = settings("/app/station.toml")
    secret = Path("/run/secrets/voip_password").read_text().rstrip("\r\n")
    if not secret or "\n" in secret or "\r" in secret:
        raise SystemExit("Check SIP password file")
    run(cfg, secret)

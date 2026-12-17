"""Station-managed Winlink routes with fixed destinations."""
import os
from pathlib import Path
import select
import socket
import socketserver
import threading
import time

from .alerts import settings

PATH = Path("/run/relay-winlink/gateway.sock")
PROXY = ("127.0.0.1", 11080)
CMS = ("cms.winlink.org", 8772)
CMS_ID = b"CMS!"


def read(sock, count):
    data = b""
    while len(data) < count:
        part = sock.recv(count - len(data))
        if not part:
            raise ConnectionError("closed")
        data += part
    return data


def connect(sock, address):
    sock.sendall(b"\x05\x01\x00")
    if read(sock, 2) != b"\x05\x00":
        raise ConnectionError("SOCKS unavailable")
    sock.sendall(b"\x05\x01\x00\x01" + address + (8772).to_bytes(2, "big"))
    head = read(sock, 4)
    if head[:3] != b"\x05\x00\x00" or head[3] not in (1, 3, 4):
        raise ConnectionError("Gateway unavailable")
    size = {1: 4, 4: 16}.get(head[3]) or read(sock, 1)[0]
    read(sock, size + 2)


class Forward(socketserver.BaseRequestHandler):
    def handle(self):
        client = self.request
        client.settimeout(8)
        try:
            address = read(client, 4)
            if address not in self.server.allowed:
                return
            direct = address == CMS_ID
            with socket.create_connection(CMS if direct else PROXY, timeout=10) as tunnel:
                if not direct:
                    connect(tunnel, address)
                end = time.monotonic() + 105
                while time.monotonic() < end:
                    ready, _, _ = select.select([client, tunnel], [], [], 40)
                    if not ready:
                        return
                    for src in ready:
                        data = src.recv(16384)
                        if not data:
                            return
                        (tunnel if src is client else client).sendall(data)
        except OSError:
            return


def start():
    cfg = settings(Path("station.toml"))
    PATH.unlink(missing_ok=True)
    server = socketserver.UnixStreamServer(str(PATH), Forward)
    server.allowed = {CMS_ID if host == "cms" else socket.inet_aton(host)
                      for _, host in cfg["gateways"]}
    os.chown(PATH, 0, 10001)
    PATH.chmod(0o660)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server

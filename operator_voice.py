"""Loopback-only operator client. Python 3.9+, standard library only."""
import argparse
import base64
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
from pathlib import Path
import re
import select
import socket
import struct

ROOT = Path(__file__).parent / "web"
ASSETS = {"index.html", "style.css", "192.png", "512.png", "manifest.webmanifest",
          "app.js", "access.js", "install.js", "codec.js", "voice.js", "mic-check.html", "mic-check.js"}
TYPES = {"html": "text/html; charset=utf-8", "css": "text/css", "js": "text/javascript",
         "webmanifest": "application/manifest+json", "png": "image/png"}
HOST = "cr7cke-2.wg.hamnet.cloud"
ADDRESS = "44.148.209.191"
LOCAL = "127.0.0.1:18765"


def connect(socks):
    if not socks:
        return socket.create_connection((ADDRESS, 80), timeout=12)
    sock = socket.create_connection(("127.0.0.1", socks), timeout=12)
    try:
        # Fixed IPv4 destination, no remote DNS or operator credentials.
        sock.sendall(b"\x05\x01\x00")
        with sock.makefile("rb", buffering=0) as raw:
            def read(n):
                result = b""
                while len(result) < n:
                    chunk = raw.read(n - len(result))
                    if not chunk:
                        raise ConnectionError("SOCKS closed")
                    result += chunk
                return result
            if read(2) != b"\x05\x00":
                raise ConnectionError("SOCKS authentication unsupported")
            sock.sendall(b"\x05\x01\x00\x01" + socket.inet_aton(ADDRESS) + struct.pack(">H", 80))
            header = read(4)
            if header[:3] != b"\x05\x00\x00" or header[3] not in (1, 3, 4):
                raise ConnectionError("SOCKS connection failed")
            read(({1: 4, 4: 16}.get(header[3]) or read(1)[0]) + 2)
        return sock
    except Exception:
        sock.close()
        raise


def tunnel(client, station):
    # Both sockets are unbuffered. Never reinterpret upgraded bytes as HTTP.
    client.settimeout(12)
    while True:
        ready, _, _ = select.select([client, station], [], [], 90)
        if not ready:
            return
        for src in ready:
            chunk = src.recv(65536)
            if not chunk:
                return
            (station if src is client else client).sendall(chunk)


class Client(BaseHTTPRequestHandler):
    rbufsize = 0
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def reply(self, body, content_type, status=200, cookie=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Permissions-Policy", "microphone=(self), camera=()")
        self.send_header("Content-Security-Policy", "default-src 'self'; connect-src 'self' ws://" +
                         LOCAL + "; frame-ancestors 'none'; base-uri 'none'; object-src 'none'")
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.close_connection = True
        if self.headers.get("Host") != LOCAL:
            return self.send_error(403)
        if self.headers.get("Origin", "http://" + LOCAL) != "http://" + LOCAL:
            return self.send_error(403)
        name = "index.html" if self.path == "/" else self.path[1:]
        if self.command == "GET" and name in ASSETS:
            data = (ROOT / name).read_bytes()
            if name == "index.html":
                data = data.replace(b'<div id="idle" hidden>', b'<div id="idle" hidden><a href="/mic-check.html">Test microphone</a>')
                data = data.replace(b'<html lang="en">', b'<html lang="en" data-operator="voice">')
            return self.reply(data, TYPES[name.split(".")[-1]])
        upgrade = self.path == "/voice" or self.path in (
            "/session?setup=include", "/session?setup=exclude",
            "/otp-session?setup=include", "/otp-session?setup=exclude")
        post = self.command == "POST"
        if post or upgrade:
            if self.headers.get("Origin") != "http://" + LOCAL:
                return self.send_error(403)
        if post:
            if (self.path not in ("/access/request", "/access/forget", "/access/remove-login")
                    or self.headers.get_content_type() != "application/json"):
                return self.send_error(403)
        elif not upgrade and self.path not in ("/access", "/health"):
            return self.send_error(404)
        headers = {"Host": HOST, "Origin": "http://" + HOST, "Connection": "close"}
        match = re.search(r"(?:^|; *)relay_voice=([\w-]{43})(?:;|$)", self.headers.get("Cookie", ""), re.ASCII)
        if match:
            headers["Cookie"] = "relay_browser=" + match[1]
        conn = http.client.HTTPConnection(HOST, timeout=12)
        try:
            body = None
            if post:
                length = int(self.headers.get("Content-Length", "-1"))
                if not 0 <= length <= 1024:
                    return self.send_error(400)
                body = b""
                while len(body) < length:
                    chunk = self.rfile.read(length - len(body))
                    if not chunk:
                        return self.send_error(400)
                    body += chunk
                headers["Content-Type"] = "application/json"
            if upgrade:
                key = self.headers.get("Sec-WebSocket-Key", "")
                if not re.fullmatch(r"[a-zA-Z0-9+/]{22}==", key):
                    return self.send_error(400)
                headers.update({"Upgrade": "websocket", "Connection": "Upgrade",
                                "Sec-WebSocket-Version": "13", "Sec-WebSocket-Key": key})
            conn.sock = connect(self.server.socks)
            conn.request(self.command, self.path, body, headers)
            if upgrade:
                return self.websocket(conn.sock, key)
            response = conn.getresponse()
            data = json.loads(response.read(65536))
            cookie = None
            value = re.match(r"relay_browser=([\w-]{43});", response.getheader("Set-Cookie", ""), re.ASCII)
            if response.status == 200 and self.path == "/access/request" and value:
                cookie = "relay_voice=" + value[1] + "; Max-Age=34560000; Path=/; HttpOnly; SameSite=Strict"
            elif response.status == 200 and self.path == "/access/forget":
                cookie = "relay_voice=; Max-Age=0; Path=/; HttpOnly; SameSite=Strict"
            self.reply(json.dumps(data).encode(), "application/json",
                       response.status if response.status in (200, 400, 403) else 502, cookie)
        except (ValueError, http.client.HTTPException, OSError):
            self.send_error(502, "Cannot reach HAMNET station")
        finally:
            conn.close()

    do_POST = do_GET

    def websocket(self, sock, key):
        # Read exactly through the handshake. A first frame may follow immediately.
        head = bytearray()
        while not head.endswith(b"\r\n\r\n"):
            part = sock.recv(1)
            if not part or len(head) > 8192:
                return self.send_error(502)
            head.extend(part)
        accept = base64.b64encode(hashlib.sha1(
            (key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
        fields = http.client.parse_headers(io.BytesIO(head.split(b"\r\n", 1)[1]))
        if (not head.startswith(b"HTTP/1.1 101 ") or fields.get("Sec-WebSocket-Accept") != accept
                or fields.get("Upgrade", "").lower() != "websocket" or fields.get("Sec-WebSocket-Extensions")):
            return self.send_error(502)
        self.send_response(101)
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", accept)
        self.end_headers()
        try:
            tunnel(self.connection, sock)
        except OSError:
            pass


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socks", type=int, help="Local SOCKS5 port for HAMNET")
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", 18765), Client) as server:
        server.socks = args.socks
        print("Open http://" + LOCAL + "/ in your browser. Press Ctrl+C to stop.", flush=True)
        server.serve_forever()

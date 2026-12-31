"""Local WSL administration console. No routes on the public station."""
import http.server
import json
from pathlib import Path
import secrets
import subprocess

HERE = Path(__file__).resolve().parent
ADDRESS = ("127.0.0.1", 9460)
HOST = "%s:%d" % ADDRESS
TOKEN = secrets.token_urlsafe(32)
ACTIONS = (HERE / "backoffice_actions.py").read_text(encoding="utf-8")
PAGE = (HERE / "backoffice.html").read_bytes()


def backend(payload):
    result = subprocess.run(
        ["docker", "compose", "-f", str(HERE.parent / "compose.yaml"), "exec", "-T",
         "backend", "python", "-c", ACTIONS],
        input=payload, capture_output=True, timeout=30, check=True)
    return json.loads(result.stdout)


class Console(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def respond(self, status, data, mime="application/json"):
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self'; "
                         "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.headers.get("Host") != HOST:
            return self.respond(403, {})
        if self.path == "/":
            return self.respond(200, PAGE, "text/html")
        if self.path in ("/office.js", "/office.css"):
            mime = "text/javascript" if self.path.endswith(".js") else "text/css"
            return self.respond(200, (HERE / self.path[1:]).read_bytes(), mime)
        self.respond(404, {})

    def do_POST(self):
        if (self.path != "/api" or self.headers.get("Host") != HOST
                or self.headers.get("Origin") != "http://" + HOST
                or self.headers.get("Content-Type") != "application/json"
                or not secrets.compare_digest(self.headers.get("Authorization", "").encode(),
                                              ("Bearer " + TOKEN).encode())):
            return self.respond(403, {"error": "Open the private link printed in the WSL terminal."})
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= 16384:
                return self.respond(413, {"error": "Invalid request size."})
            payload = self.rfile.read(length)
            if not isinstance(json.loads(payload), dict):
                raise ValueError()
            result = backend(payload)
        except (ValueError, OSError, subprocess.SubprocessError):
            return self.respond(503, {"error": "Check the HAMNET backend and Docker access. Refresh before retrying."})
        self.respond(200, result)


if __name__ == "__main__":
    with http.server.ThreadingHTTPServer(ADDRESS, Console) as server:
        print("WebDV station administration · Keep this link private. Ctrl+C to stop.")
        print(f"http://{HOST}/#{TOKEN}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass

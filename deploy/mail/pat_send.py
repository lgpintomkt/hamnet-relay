"""One real Pat CLI session, using only the WSL manager's selected gateway."""
import ipaddress
import json
import os
from pathlib import Path
import re
import select
import socket
import subprocess
import sys
import tempfile
import time


class Failure(Exception):
    """Only fixed local descriptions may leave this process."""


def prepare(root, request, password):
    call = request.get("Login", request["From"])
    sender = request["From"]
    auxiliary = []
    if sender != call:
        if not re.fullmatch(r"[A-Z]{3,}(?:-[A-Z0-9]+)?", sender) or len(sender) > 24:
            raise Failure("Invalid tactical address")
        secret = read_password(Path("/credentials") / ("tactical-" + sender))
        if not secret:
            raise Failure("Tactical password missing")
        auxiliary.append(sender + ":" + secret)
    mid = request["MID"]
    if not re.fullmatch("[A-Z2-7]{12}", mid):
        raise Failure("invalid MID")
    env = dict(PATH=os.environ["PATH"], HOME=str(root), TMPDIR=str(root),
               XDG_CONFIG_HOME=str(root), XDG_STATE_HOME=str(root), XDG_DATA_HOME=str(root))
    result = subprocess.run(["relay-outbox"], input=json.dumps(request), text=True,
                            cwd=root, env=env, capture_output=True, timeout=12)
    if result.returncode:
        raise Failure({2: "invalid alert address or MID", 3: "invalid Winlink message",
                       4: "Pat mailbox write failed", 5: "Pat mailbox verification failed"}
                      .get(result.returncode, "outbox helper failed"))
    box = root / "mail" / call
    filename = mid + ".b2f"
    if not (box / "out" / filename).is_file():
        raise Failure("Pat outbox file missing")
    config = root / "config.json"
    config.write_text(json.dumps(dict(mycall=call, secure_login_password=password,
                                      auxiliary_addresses=auxiliary, version_reporting_disabled=True)))
    command = ["pat", "--config", str(config), "--mbox", str(root / "mail")]
    return command, env, box / "sent" / filename


def read_password(path=Path("/credentials/password")):
    try:
        return path.read_text().rstrip("\r\n")
    except FileNotFoundError:
        return ""
    except (OSError, UnicodeError):
        raise Failure("Winlink password file unreadable") from None


class Reply:
    def __init__(self):
        self.buffer = b""
        self.status = "no proposal response"

    def feed(self, chunk):
        lines = (self.buffer + chunk).replace(b"\n", b"\r").split(b"\r")
        self.buffer = lines.pop()[:4096]
        for line in lines:
            value = line.strip().lower()
            if value.startswith(b"***"):
                if b"unknown client" in value:
                    raise Failure("CMS refused client type")
                # A password reminder is not proof of an authentication failure.
                # Never echo the original notice or protocol challenge to logs.
                if any(term in value for term in (b"locked out", b"too many attempts",
                                                   b"too many failed", b"temporarily blocked")):
                    raise Failure("Winlink login temporarily blocked")
                if any(term in value for term in (b"password expired", b"password has expired")):
                    raise Failure("Winlink password expired")
                if any(term in value for term in (b"secure login failed", b"incorrect password",
                                                   b"invalid password", b"authentication failed",
                                                   b"login rejected", b"wrong password")):
                    raise Failure("Winlink server rejected secure login")
                if b"secure login" in value or b"password" in value:
                    self.status = "login notice without proposal response"
            elif value.startswith(b";pq:"):
                self.status = "challenge received without proposal response"
            elif value.startswith(b"fs "):
                flag = value[3:4]
                if flag in (b"-", b"n", b"r"):
                    raise Failure("already known or rejected")
                if flag in (b"=", b"l", b"h"):
                    raise Failure("gateway deferred message")
                if flag in (b"+", b"y", b"a", b"!"):
                    self.status = "accepted"


def bridge(client, link, reply):
    deadline = time.monotonic() + 75
    client.settimeout(10)
    link.settimeout(10)
    while time.monotonic() < deadline:
        for src in select.select([client, link], [], [], 5)[0]:
            data = src.recv(16384)
            if not data:
                return
            if src is link:
                reply.feed(data)
                client.sendall(data)
            else:
                link.sendall(data)
    raise Failure("session timed out")


def send(request, password, gateway="/link/gateway.sock"):
    host = request["Host"]
    selector = b"CMS!" if host == "cms" else ipaddress.IPv4Address(host).packed
    if host == "cms" and not password:
        raise Failure("Winlink password missing or empty")
    with tempfile.TemporaryDirectory() as folder, socket.socket() as listener:
        root = Path(folder)
        command, env, sent = prepare(root, request, password)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(10)
        login = request.get("Login", request["From"])
        url = f"telnet://{login}:CMSTelnet@127.0.0.1:{listener.getsockname()[1]}/wl2k"
        reply = Reply()
        with subprocess.Popen(command + ["--send-only", "connect", url], env=env, cwd=root,
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL) as proc:
            try:
                with listener.accept()[0] as client, socket.socket(socket.AF_UNIX) as link:
                    link.connect(gateway)
                    link.sendall(selector)
                    bridge(client, link, reply)
                proc.wait(timeout=5)
            finally:
                if proc.poll() is None:
                    proc.kill()
        # Pat moves rejected mail to sent too. Require both a positive FS and the move.
        if reply.status != "accepted":
            raise Failure(reply.status)
        if not sent.is_file():
            raise Failure("no final transfer acknowledgment")


if __name__ == "__main__":
    os.umask(0o077)
    try:
        send(json.load(sys.stdin), read_password())
    except Failure as exc:
        sys.exit(str(exc))
    except (TimeoutError, subprocess.TimeoutExpired):
        sys.exit("Pat timed out")
    except OSError:
        sys.exit("Pat or station socket unavailable")
    print("accepted")

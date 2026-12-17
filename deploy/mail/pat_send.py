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
    call = request["From"]
    env = dict(PATH=os.environ["PATH"], HOME=str(root), TMPDIR=str(root))
    config = root / "config.json"
    config.write_text(json.dumps(dict(mycall=call, secure_login_password=password,
                                      version_reporting_disabled=True)))
    command = ["pat", "--config", str(config), "--mbox", str(root / "mail")]
    result = subprocess.run(command + ["compose", "--subject", request["Subject"], request["To"]],
                            input=request["Body"] + "\n", text=True, cwd=root, env=env,
                            capture_output=True, timeout=12)
    box = root / "mail" / call
    files = list((box / "out").glob("*.b2f"))
    if result.returncode or len(files) != 1:
        raise Failure("Pat compose failed")
    # Keep one MID across retries, even when switching post offices.
    src = files[0]
    mid = request["MID"]
    if not re.fullmatch("[A-Z2-7]{12}", mid):
        raise Failure("invalid MID")
    data, count = re.subn(rb"(?im)^mid:[ \t]*[^\r\n]+", b"Mid: " + mid.encode(),
                          src.read_bytes(), count=1)
    if count != 1:
        raise Failure("missing MID")
    src.write_bytes(data)
    filename = mid + ".b2f"
    src.rename(src.with_name(filename))
    return command, env, box / "sent" / filename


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
                if b"secure login" in value or b"password" in value:
                    raise Failure("check Winlink secure login")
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
        raise Failure("check Winlink secure login")
    with tempfile.TemporaryDirectory() as folder, socket.socket() as listener:
        root = Path(folder)
        command, env, sent = prepare(root, request, password)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(10)
        url = f"telnet://{request['From']}:CMSTelnet@127.0.0.1:{listener.getsockname()[1]}/wl2k"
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
        path = Path("/credentials/password")
        send(json.load(sys.stdin), path.read_text().rstrip("\r\n") if path.exists() else "")
    except Failure as exc:
        sys.exit(str(exc))
    except (TimeoutError, subprocess.TimeoutExpired):
        sys.exit("Pat timed out")
    except OSError:
        sys.exit("Pat or station socket unavailable")
    print("accepted")

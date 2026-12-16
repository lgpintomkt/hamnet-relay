"""Host-only, single-station supervisor. Each socket owns one disposable VM."""
import logging
import os
import re
import select
import socketserver
import subprocess
import time
import sys
from pathlib import Path

SOCKET = Path("/run/hamnet-relay/guest.sock")
NAME = "hamnet-relay-disposable"
LABEL = "org.hamnet-relay.disposable=true"
ADB = "/android/bin/adb"
SERIAL = "127.0.0.1:6520"


def run(*args, timeout=30):
    return subprocess.run(
        ["docker", *args], check=True, timeout=timeout,
        stdout=subprocess.PIPE, text=True,
    ).stdout.strip()


def discard():
    # Never delete the operator's legacy container or an unrelated name collision.
    ids = run("ps", "-aq", "--no-trunc", "--filter", "label=" + LABEL,
              "--filter", f"name=^/{NAME}$")
    if ids:
        run("rm", "-fv", ids)


def launch(image):
    backend = run("compose", "ps", "-q", "backend")
    if not re.fullmatch("[a-f0-9]{12,64}", backend):
        raise RuntimeError("Expected one running Relay backend")
    return run("run", "-d", "--pull=never", "--name", NAME, "--label", LABEL,
               "--network", "container:" + backend, "--device", "/dev/kvm",
               "--device", "/dev/net/tun", "--cap-add", "NET_ADMIN",
               "--log-driver", "none", image, timeout=60)


def ready(cid, device):
    if run("inspect", "-f", "{{.State.Running}}", cid) != "true":
        raise RuntimeError("Guest exited")
    try:
        run("exec", cid, ADB, "connect", SERIAL, timeout=5)
        def adb(*args):
            return run("exec", cid, ADB, "-s", SERIAL, "shell", *args, timeout=5)
        if adb("getprop", "sys.boot_completed") != "1":
            return False
        if not adb("pm", "path", "com.qsoone.qso_one").startswith("package:"):
            return False
        fleet = run("exec", cid, "cvd", "fleet", timeout=5)
        return re.findall(r'"webrtc_device_id"\s*:\s*"([^"]+)"', fleet) == [device]
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return False


class Lease(socketserver.BaseRequestHandler):
    def handle(self):
        sock = self.request
        if select.select([sock], [], [], 0)[0]:
            return
        discard()
        try:
            cid = launch(self.server.image)
            deadline = time.monotonic() + 180
            while time.monotonic() < deadline:
                if select.select([sock], [], [], 1)[0]:
                    return
                if ready(cid, self.server.device):
                    sock.sendall(b"READY\n")
                    sock.recv(1)  # EOF, even if the backend crashed
                    return
            logging.error("Disposable Android boot timed out")
        finally:
            discard()


if __name__ == "__main__":
    # Run as a singleton under systemd in the Compose project directory.
    import fcntl
    SOCKET.parent.mkdir(mode=0o755, exist_ok=True)
    lock = (SOCKET.parent / "manager.lock").open("w")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    discard()
    if sys.argv[1:] == ["--cleanup"]:
        sys.exit(0)
    image = run("image", "inspect", "-f", "{{.Id}}", os.environ["ANDROID_IMAGE"])
    SOCKET.unlink(missing_ok=True)
    with socketserver.UnixStreamServer(str(SOCKET), Lease) as server:
        os.chown(SOCKET, 0, 10001)
        SOCKET.chmod(0o660)
        server.image = image
        server.device = os.environ.get("CVD_ID", "cvd_1-1-1")
        server.serve_forever()

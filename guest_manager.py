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


def launch(image, apk=None):
    backend = run("compose", "ps", "-q", "backend")
    if not re.fullmatch("[a-f0-9]{12,64}", backend):
        raise RuntimeError("Expected one running Relay backend")
    options = []
    if apk:
        options = ["--device", "/dev/vhost-net", "--device", "/dev/vhost-vsock",
                   "--mount", f"type=bind,src={apk},dst=/relay.apk,readonly"]
    return run("run", "-d", "--pull=never", "--name", NAME, "--label", LABEL,
               "--network", "container:" + backend, "--device", "/dev/kvm",
               "--device", "/dev/net/tun", "--cap-add", "NET_ADMIN",
               "--log-driver", "none", *options, image, timeout=60)


def ready(cid, device, apk=None):
    if run("inspect", "-f", "{{.State.Running}}", cid) != "true":
        raise RuntimeError("Guest exited")
    try:
        if apk:
            run("exec", cid, "test", "-f", "/run/relay-installed", timeout=5)
        binary = "/relay-base/bin/adb" if apk else ADB
        run("exec", cid, binary, "connect", SERIAL, timeout=5)
        def adb(*args):
            return run("exec", cid, binary, "-s", SERIAL, "shell", *args, timeout=5)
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
            apk = getattr(self.server, "apk", None)
            cid = launch(self.server.image, apk)
            deadline = time.monotonic() + 180
            last_step = None
            while time.monotonic() < deadline:
                if select.select([sock], [], [], 1)[0]:
                    return
                if apk:
                    try:
                        step = run("exec", cid, "cat", "/run/relay-step", timeout=5)
                    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
                        step = "starting"
                    if step != last_step and step in {"starting", "services", "create", "android", "install", "ready"}:
                        print("WSL guest stage:", step, flush=True)
                        last_step = step
                if ready(cid, self.server.device, apk):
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
        server.apk = os.environ.get("RELAY_APK")
        if server.apk:
            path = Path(server.apk).resolve(strict=True)
            if not path.is_file() or "," in str(path):
                raise ValueError("Invalid RELAY_APK file")
            server.apk = str(path)
        server.image = image
        server.device = os.environ.get("CVD_ID", "cvd_1-1-1")
        if os.getenv("RELAY_WINLINK") == "1":
            from deploy.mail.gateway import start
            gateway = start()
        server.serve_forever()

"""One private Cuttlefish home per disposable Docker lease, never unpacked on the host."""
import hashlib
import secrets
import select
import subprocess
import time

CHUNK = 1024 * 1024
MAX = 1024 * CHUNK
HOME = "/relay-home"
ADB = ["/relay-base/bin/adb", "-s", "127.0.0.1:6520"]
BOOT = r"""
set -euo pipefail
/root/run_services.sh &
services=$!
for i in {1..60}; do
    kill -0 "$services"
    if (echo >/dev/tcp/127.0.0.1/1443) 2>/dev/null; then break; fi
    sleep 1
done
mkdir -p /relay-home
cd /relay-home
while [[ ! -f /run/start-overlay ]]; do sleep .25; done
export HOME=/relay-home ANDROID_HOST_OUT=/relay-base ANDROID_PRODUCT_OUT=/relay-base
export CUTTLEFISH_INSTANCE=1
/relay-base/bin/launch_cvd --daemon --resume=true --use_overlay=true \
    --system_image_dir=/relay-base --start_webrtc=true --report_anonymous_usage_stats=n
touch /run/overlay-started
wait "$services"
"""
STOP = """set -eu
cd /relay-home
export HOME=/relay-home ANDROID_HOST_OUT=/relay-base ANDROID_PRODUCT_OUT=/relay-base
export CUTTLEFISH_INSTANCE=1
/relay-base/bin/stop_cvd
test -s cuttlefish/instances/cvd-1/overlay.img
"""
PACK = """set -eo pipefail
cd /relay-home
tar --sparse --exclude=logs --exclude='*.log' --exclude='*.sock' \
    --exclude='*.fifo' -cf - . | gzip -1
"""


def exact(sock, length):
    data = bytearray()
    while len(data) < length:
        part = sock.recv(length - len(data))
        if not part:
            raise EOFError("Guest lease lost")
        data.extend(part)
    return bytes(data)


def receive(sock, sink):
    total = 0
    while True:
        n = int.from_bytes(exact(sock, 4), "big")
        if not n:
            return total
        total += n
        if n > CHUNK or total > MAX:
            raise ValueError("Invalid overlay size")
        sink.write(exact(sock, n))


def stream(sock, cid, restore):
    args = (["-i", cid, "tar", "-xzf", "-", "-C", HOME] if restore else
            [cid, "bash", "-c", PACK])
    with subprocess.Popen(["docker", "exec", *args],
                          stdin=subprocess.PIPE if restore else subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL if restore else subprocess.PIPE) as proc:
        try:
            if restore:
                if not receive(sock, proc.stdin):
                    raise ValueError("Empty profile")
                proc.stdin.close()
            else:
                size = 0
                while part := proc.stdout.read(CHUNK):
                    size += len(part)
                    if size > MAX:
                        raise ValueError("Overlay over limit")
                    sock.sendall(len(part).to_bytes(4, "big") + part)
                if not size:
                    raise ValueError("Empty archive")
            if proc.wait(timeout=45):
                raise RuntimeError("Cuttlefish archive transfer failed")
            if not restore:
                print(f"Compressed Android disk {size / CHUNK:.1f} MiB", flush=True)
                sock.sendall(bytes(4))  # Commit only after tar and gzip succeed.
        finally:
            if proc.poll() is None:
                proc.kill()


def fingerprint(image, apk):
    with open(apk, "rb") as f:
        digest = hashlib.file_digest(f, "sha256").digest()
    return hashlib.sha256(b"overlay-1" + image.encode() + digest + BOOT.encode()).digest()


def lease(sock, server, launch, run):
    if not server.apk:
        raise RuntimeError("Overlay sessions require the WSL APK")
    started = time.monotonic()
    sock.settimeout(180)
    sock.sendall(fingerprint(server.image, server.apk))
    mode = exact(sock, 1)
    if mode not in (b"N", b"R"):
        raise ValueError("Unknown overlay mode")
    print("Starting private disk", "restore" if mode == b"R" else "new", flush=True)
    cid = launch(server.image, server.apk, overlay=True)

    def call(*args, timeout=15):
        return run("exec", cid, *args, timeout=timeout)

    def shell(*args):
        return call(*ADB, "shell", *args)

    call("mkdir", "-p", HOME)
    call("bash", "-ec", "test -x /relay-base/bin/launch_cvd && test -x /relay-base/bin/stop_cvd && "
         "tar --version | grep -q GNU && command -v gzip >/dev/null")
    if mode == b"R":
        stream(sock, cid, True)
    call("touch", "/run/start-overlay")
    deadline = time.monotonic() + 300
    while time.monotonic() < deadline:
        if select.select([sock], [], [], 1)[0]:
            return
        if run("inspect", "-f", "{{.State.Running}}", cid) != "true":
            raise RuntimeError("Overlay guest stopped during boot")
        try:
            call("test", "-f", "/run/overlay-started")
            call(ADB[0], "connect", ADB[2])
            if shell("getprop", "sys.boot_completed") == "1":
                break
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            continue
    else:
        raise TimeoutError("Overlay guest boot timed out")

    call("test", "-s", HOME + "/cuttlefish/instances/cvd-1/overlay.img")
    marker = "/data/local/tmp/relay-generation"
    if mode == b"N":
        if "Success" not in call(*ADB, "install", "/relay.apk", timeout=90):
            raise RuntimeError("QSO One install failed")
        call(*ADB, "shell", "pm", "grant", "com.qsoone.qso_one", "android.permission.RECORD_AUDIO")
    else:
        # A Cuttlefish reset must never silently replace a saved disk.
        expected = call("cat", HOME + "/generation")
        if len(expected) != 64 or shell("cat", marker) != expected:
            raise RuntimeError("Restored Android disk did not match generation")
    if not shell("pm", "path", "com.qsoone.qso_one").startswith("package:"):
        raise RuntimeError("QSO One missing")
    print(f"Private Android ready in {time.monotonic() - started:.1f}s", flush=True)
    sock.sendall(b"READY\n")
    sock.settimeout(None)
    if sock.recv(1) != b"S":
        return
    sock.settimeout(180)
    shell("am", "force-stop", "com.qsoone.qso_one")
    generation = secrets.token_hex(32)
    call("bash", "-c", f"echo {generation} > {HOME}/generation")
    shell(f"echo {generation} > {marker}")
    if shell("cat", marker) != generation:
        raise RuntimeError("Could not verify disk marker")
    shell("sync")
    call("bash", "-c", STOP, timeout=90)
    stream(sock, cid, False)

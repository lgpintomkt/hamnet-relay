"""Run locally with the WSL manager running and all browser clients closed."""
import re
import socket
import time
import uuid
from contextlib import contextmanager

from guest_manager import NAME, SERIAL, SOCKET, run

ADB = "/relay-base/bin/adb"


def shell(*args):
    return run("exec", NAME, ADB, "-s", SERIAL, "shell", *args)


@contextmanager
def session():
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(240)
        sock.connect(str(SOCKET))
        with sock.makefile("rb") as stream:
            if stream.readline() != b"READY\n":
                raise RuntimeError("Cold boot failed. Check the manager terminal.")
            boot = shell("cat", "/proc/sys/kernel/random/boot_id")
            if not re.fullmatch(r"[a-f0-9-]{36}", boot):
                raise RuntimeError("Cannot read Android boot ID")
            yield boot
    for _ in range(60):
        if not run("ps", "-aq", "--filter", f"name=^/{NAME}$"):
            return
        time.sleep(1)
    raise RuntimeError("Guest was not removed")


def check():
    marker = "/data/local/tmp/relay-" + uuid.uuid4().hex
    print("Starting first guest", flush=True)
    with session() as first:
        if shell(f"echo test > {marker} && cat {marker}") != "test":
            raise RuntimeError("Could not verify test file")
    print("Starting second guest", flush=True)
    with session() as second:
        if first == second:
            raise RuntimeError("Android boot ID was reused")
        if shell(f"cd /data/local/tmp && test ! -e {marker} && echo clean") != "clean":
            raise RuntimeError("Guest storage isolation failed")
    print("PASS: two boot IDs, test file absent, both containers removed")


if __name__ == "__main__":
    check()

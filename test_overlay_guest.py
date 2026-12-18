"""Exercise the manager protocol without using a live Android instance."""
from io import BytesIO
from pathlib import Path
import socket
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import guest_manager
import overlay_guest as overlay


class Overlay(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.apk = self.root / "app"
        self.apk.write_bytes(b"synthetic APK")
        self.server = SimpleNamespace(image="immutable", apk=self.apk,
                                      standby="public", prepared=True, overlays=True)

    def test_disconnect_always_discards_private_guest(self):
        client, host = socket.socketpair()
        with (client, host, patch.object(overlay, "lease", side_effect=EOFError),
              patch.object(guest_manager, "discard") as discard, self.assertRaises(EOFError)):
            client.sendall(b"P")
            guest_manager.Lease(host, None, self.server)
        self.assertIsNone(self.server.standby)
        self.assertFalse(self.server.prepared)
        self.assertEqual(discard.call_count, 2)

    def test_oversize_and_short_streams(self):
        for data, error in [(bytes.fromhex("ffffffff"), ValueError),
                            (bytes.fromhex("0000000301"), EOFError)]:
            client, host = socket.socketpair()
            with client, host, self.assertRaises(error):
                client.sendall(data)
                client.shutdown(socket.SHUT_WR)
                overlay.receive(host, BytesIO())

    def test_marker_mismatch_blocks_ready(self):
        def run(*args, **kwargs):
            if args[0] == "inspect":
                return "true"
            if "getprop" in args:
                return "1"
            if "cat" in args:
                return "a"*64 if args[-1].endswith("/generation") else "b"*64
            return ""
        client, host = socket.socketpair()
        with (client, host, patch.object(overlay, "stream"),
              patch.object(overlay.select, "select", return_value=([], [], []))):
            client.sendall(b"R")
            with self.assertRaisesRegex(RuntimeError, "generation"):
                overlay.lease(host, self.server, lambda *a, **k: "guest", run)
            host.shutdown(socket.SHUT_WR)
            self.assertEqual(client.recv(100), overlay.fingerprint("immutable", self.apk))

    def test_sparse_archive_roundtrip(self):
        src, dst = self.root / "source", self.root / "target"
        src.mkdir()
        dst.mkdir()
        disk = src / "overlay.img"
        with disk.open("wb") as file:
            file.write(b"header")
            file.seek(128 * 1024 * 1024)
            file.write(b"last")
        (src / "logs").mkdir()
        (src / "logs" / "test").write_text("excluded")
        with patch.object(overlay, "HOME", str(src)):
            command = overlay.PACK.replace("/relay-home", str(src))
            packed = subprocess.check_output(["bash", "-c", command])
        self.assertLess(len(packed), 100000)
        subprocess.run(["tar", "-xzf", "-", "-C", dst], input=packed, check=True)
        self.assertFalse((dst / "logs").exists())
        with (dst / "overlay.img").open("rb") as file:
            self.assertEqual(file.read(6), b"header")
            file.seek(128 * 1024 * 1024)
            self.assertEqual(file.read(), b"last")

    def test_synthetic_guest_saved_only_on_explicit_request(self):
        for command in [b"", b"S"]:
            client, host = socket.socketpair()
            marker = []
            def run(*args, **kwargs):
                if args[0] == "inspect":
                    return "true"
                if "getprop" in args:
                    return "1"
                if "install" in args:
                    return "Success"
                if "path" in args:
                    return "package:test"
                if args[-1].startswith("echo ") and "shell" in args:
                    marker.append(args[-1].split()[1])
                if args[-1] == "/data/local/tmp/relay-generation":
                    return marker[0]
                return ""
            with client, host, patch.object(overlay, "stream") as stream, \
                    patch.object(overlay.select, "select", return_value=([], [], [])):
                client.sendall(b"N" + command)
                client.shutdown(socket.SHUT_WR)
                overlay.lease(host, self.server, lambda *a, **k: "guest", run)
                self.assertEqual(overlay.exact(client, 38)[32:], b"READY\n")
                self.assertEqual(stream.call_count, int(bool(command)))

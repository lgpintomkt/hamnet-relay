import socket
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import guest_manager as manager


class TestManager(unittest.TestCase):
    def test_disconnect_and_retry(self):
        server = SimpleNamespace(image="clean", device="cvd_1")
        events = []
        with (
            patch.object(manager, "discard", side_effect=lambda: events.append("discard")),
            patch.object(manager, "launch", side_effect=lambda image, apk: events.append(image)),
            patch.object(manager, "ready", return_value=True),
            patch.object(manager.select, "select", return_value=([], [], [])),
        ):
            for _ in range(2):
                client, host = socket.socketpair()
                with client, host:
                    client.shutdown(socket.SHUT_WR)
                    manager.Lease(host, None, server)
                    self.assertEqual(client.recv(100), b"READY\n")
        self.assertEqual(events, ["discard", "clean", "discard"] * 2)

    def test_launch_failure_cleans_up(self):
        client, host = socket.socketpair()
        with (
            client, host,
            patch.object(manager, "discard") as discard,
            patch.object(manager, "launch", side_effect=RuntimeError),
            self.assertRaises(RuntimeError),
        ):
            manager.Lease(host, None, SimpleNamespace(image="clean"))
        self.assertEqual(discard.call_count, 2)

    def test_no_persistent_mount_or_legacy_guest(self):
        with patch.object(manager, "run", side_effect=["a" * 64, "new"]) as run:
            self.assertEqual(manager.launch("clean"), "new")
            args = run.call_args.args
            self.assertEqual(args[0], "run")
            self.assertEqual(args[-1], "clean")
            self.assertFalse({"--mount", "-v", "--volumes-from", "relay-android"} & set(args))

    def test_wsl_mounts_only_the_apk(self):
        with patch.object(manager, "run", side_effect=["b" * 64, "new"]) as run:
            manager.launch("clean", "/opt/qsoone.apk")
            args = run.call_args.args
            self.assertEqual(args.count("--mount"), 1)
            self.assertIn("type=bind,src=/opt/qsoone.apk,dst=/relay.apk,readonly", args)
            self.assertEqual(args.count("--device"), 4)
            self.assertNotIn("--privileged", args)

    def test_install_required(self):
        from subprocess import CalledProcessError
        with patch.object(manager, "run", side_effect=["true", CalledProcessError(1, "test")]):
            self.assertFalse(manager.ready("id", "cvd_1-1-1", "/opt/qsoone.apk"))

    def test_wsl_readiness(self):
        responses = ["true", "", "connected", "1", "package:/data/app/base.apk",
                     '{"webrtc_device_id":"cvd_1-1-1"}']
        with patch.object(manager, "run", side_effect=responses) as run:
            self.assertTrue(manager.ready("id", "cvd_1-1-1", "/opt/qsoone.apk"))
            self.assertIn("/run/relay-installed", run.call_args_list[1].args)
            self.assertIn("/relay-base/bin/adb", run.call_args_list[2].args)

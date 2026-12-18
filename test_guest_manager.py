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


class TestStandby(unittest.TestCase):
    def setUp(self):
        self.server = object.__new__(manager.GuestServer)  # No listening socket needed.
        self.server.image = "clean"
        self.server.device = "cvd_1"
        self.server.apk = None
        self.server.prewarm = True
        self.launch = self.enterContext(patch.object(manager, "launch", side_effect=["one", "two"]))
        self.ready = self.enterContext(patch.object(manager, "ready", return_value=True))
        self.discard = self.enterContext(patch.object(manager, "discard"))
        self.run = self.enterContext(patch.object(manager, "run",
                                                  side_effect=["backend", "container:backend"]))

    def prepare(self):
        self.server.service_actions()
        self.server.poll_at = 0
        self.server.service_actions()
        self.assertTrue(self.server.prepared)

    def lease(self):
        client, host = socket.socketpair()
        with client, host, patch.object(manager.select, "select", return_value=([], [], [])):
            client.shutdown(socket.SHUT_WR)
            manager.Lease(host, None, self.server)
            self.assertEqual(client.recv(100), b"READY\n")

    def test_default_no_idle_launch(self):
        self.server.prewarm = False
        self.server.service_actions()
        self.launch.assert_not_called()

    def test_standby_revalidated_and_never_reused(self):
        self.prepare()
        self.server.service_actions()
        self.lease()
        self.launch.assert_called_once()
        self.assertEqual(self.ready.call_count, 2)
        self.assertIsNone(self.server.standby)
        self.assertEqual(self.discard.call_count, 2)
        self.server.service_actions()
        self.assertEqual(self.server.standby, "two")

    def test_in_progress_boot_is_adopted(self):
        self.server.service_actions()
        self.lease()
        self.launch.assert_called_once()
        self.ready.assert_called_once_with("one", "cvd_1", None)

    def test_changed_network_forces_new_guest(self):
        self.prepare()
        self.run.side_effect = ["new", "container:old"]
        self.lease()
        self.assertEqual(self.launch.call_count, 2)
        self.ready.assert_called_with("two", "cvd_1", None)

    def test_unhealthy_standby_is_replaced(self):
        self.prepare()
        self.ready.side_effect = [False, True]
        self.lease()
        self.ready.assert_called_with("two", "cvd_1", None)

    def test_failed_boot_backs_off_and_allows_cold_start(self):
        self.launch.side_effect = [RuntimeError(), "two"]
        self.server.service_actions()
        self.server.service_actions()
        self.launch.assert_called_once()
        self.lease()
        self.ready.assert_called_once_with("two", "cvd_1", None)

    def test_cancel_during_boot_discards_claimed_guest(self):
        self.server.service_actions()
        client, host = socket.socketpair()
        with client, host, patch.object(manager.select, "select",
                                        side_effect=[([], [], []), ([host], [], [])]):
            manager.Lease(host, None, self.server)
        self.assertIsNone(self.server.standby)
        self.assertEqual(self.discard.call_count, 2)
        self.ready.assert_not_called()

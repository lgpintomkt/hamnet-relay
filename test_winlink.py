import json
import socket
import threading
import subprocess
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import access
from deploy.mail import alerts, gateway


class TestWinlink(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.requests, self.state = base / "access.db", base / "mail.db"
        self.path = base / "station.toml"
        example = Path("station.toml.example").read_text().replace('route = "cms"', 'route = "hamnet"')
        example += "\n" + Path("docs/gateways.toml").read_text()
        self.path.write_text(example.replace("[notifications]\nenabled = false", "[notifications]\nenabled = true")
                             .replace('mycall = ""', 'mycall = "CT1XYZ"'))
        self.store = access.Registry(self.path, self.requests)
        self.cfg = alerts.settings(self.path)
        self.send = self.enterContext(patch.object(alerts.subprocess, "run"))
        self.send.return_value = subprocess.CompletedProcess([], 0, "accepted", "")
        self.clock = self.enterContext(patch("time.time", return_value=1800000000))

    def scan(self):
        return alerts.scan(self.cfg, self.requests, self.state)

    def test_same_account_echo_only_for_test(self):
        for target in ("CR7CKE", "TEST"):
            cfg = dict(self.cfg, sender="CR7CKE", recipient=target)
            alerts.submit(cfg, [])
            msg = json.loads(self.send.call_args.kwargs["input"])
            self.assertEqual(msg["To"], "TEST")
            self.assertNotIn("approve CODE", msg["Body"])
            self.send.reset_mock()
            with self.assertRaisesRegex(ConnectionError, "separate Winlink mailbox"):
                alerts.submit(cfg, [("CT1ABC", "12345678", 1800000100, 1800000000)])
            self.send.assert_not_called()

    def test_private_recipient(self):
        self.path.write_text(self.path.read_text().replace(
            "[notifications]", '[notifications]\nrecipient = "webdv-cr7cke@winlink.org"'))
        self.cfg = alerts.settings(self.path)
        self.store = access.Registry(self.path, self.requests)
        self.assertNotIn("webdv-cr7cke", str(self.store.public).lower())
        self.store.request("", "CT1ABC")
        self.assertEqual(self.scan(), 1)
        self.assertEqual(json.loads(self.send.call_args.kwargs["input"])["To"], "WEBDV-CR7CKE")

    def test_tactical_from_to_personal_mailbox(self):
        self.path.write_text(self.path.read_text().replace(
            'mycall = "CT1XYZ"', 'mycall = "CR7CKE"\ntactical_from = "webdv-cr7cke"'))
        self.cfg = alerts.settings(self.path)
        self.store = access.Registry(self.path, self.requests)
        self.assertTrue(self.store.public["automatic_alerts"])
        self.assertNotIn("webdv-cr7cke", str(self.store.public).lower())
        alerts.submit(self.cfg, [])
        self.store.request("", "CT1ABC")
        self.assertEqual(self.scan(), 1)
        self.assertEqual(self.send.call_count, 2)
        for attempt in self.send.call_args_list:
            q = json.loads(attempt.kwargs["input"])
            self.assertEqual((q["Login"], q["From"], q["To"]),
                             ("CR7CKE", "WEBDV-CR7CKE", "CR7CKE"))

    def test_delivery(self):
        token, req = self.store.request("", "CT1ABC")
        self.assertEqual(self.scan(), 1)
        self.assertEqual(self.scan(), 0)
        self.assertEqual(self.store.state(token)["status"], "pending")
        self.assertTrue(self.store.public["automatic_alerts"])
        self.assertNotIn("CT1XYZ", str(self.store.public))
        self.assertNotIn("gateways", self.store.public["contact"]["winlink"])
        args, kwargs = self.send.call_args
        self.assertEqual(args[0], ["python3", "/pat_send.py"])
        msg = json.loads(kwargs["input"])
        self.assertEqual(msg["To"], "CR7CKE")
        self.assertEqual(msg["From"], "CT1XYZ")
        self.assertEqual(msg["Host"], "44.149.130.136")
        self.assertIn("CT1ABC", msg["Body"])
        self.assertIn(req["code"], msg["Body"])
        for secret in (token, access.digest(token)):
            self.assertNotIn(secret, str(msg))
        self.send.assert_called_once()

    def test_cancellation_rejection_approval_and_expiry(self):
        token, _ = self.store.request("", "CT1ABC")
        self.store.forget(token)
        for action in ("reject", "approve"):
            _, data = self.store.request("", "CT1ABC")
            self.store.command([action, data["code"]])
        self.assertEqual(self.scan(), 0)
        self.store.request("", "CT1ABC")
        self.clock.return_value += 86400
        self.assertEqual(self.scan(), 0)
        self.send.assert_not_called()

    def test_failure_retry_batch_and_restart(self):
        self.store.request("", "CT1AAA")
        self.send.side_effect = OSError("test failure")
        with self.assertRaises(OSError):
            self.scan()
        self.send.side_effect = None
        self.assertEqual(self.scan(), 1)
        for call in ("CT1BBB", "CT1CCC"):
            self.store.request("", call)
        self.assertEqual(self.scan(), 0)
        self.clock.return_value += 180
        self.assertEqual(self.scan(), 2)
        self.clock.return_value += 180
        self.assertEqual(self.scan(), 0)
        self.assertEqual(self.send.call_count, 3)

    def test_configuration(self):
        self.assertIsNone(alerts.settings(Path("station.toml.example")))
        original = self.path.read_text()
        for source, target in (("CR7CKE@winlink.org", "other@example.org"),
                               ("CT1XYZ", "-option@example.com"),
                               ("44.149.130.136", "44.225.81.188"),
                               ("44.149.130.136", "cms.winlink.org"),
                               ("44.149.130.136", "127.0.0.1"),
                               ("8772", "25")):
            self.path.write_text(original.replace(source, target))
            with self.assertRaises(ValueError):
                alerts.settings(self.path)
        self.send.assert_not_called()

    def test_gateway_failover_and_retry(self):
        self.store.request("", "CT1ABC")
        ok = self.send.return_value
        failed = subprocess.CompletedProcess([], 1, "", "gateway not available")
        self.send.side_effect = [failed] * 4 + [ok]
        with self.assertRaises(ConnectionError):
            self.scan()
        self.assertEqual(self.scan(), 1)
        batch = [json.loads(c.kwargs["input"]) for c in self.send.call_args_list]
        self.assertEqual([m["Host"] for m in batch], ["44.149.130.136", "44.149.130.40",
                         "44.149.130.164", "44.149.177.226", "44.149.130.136"])
        self.assertEqual(len({m["MID"] for m in batch}), 1)

    def test_login_failure_stops_failover(self):
        self.send.return_value = subprocess.CompletedProcess([], 1, "", "check Winlink secure login")
        with self.assertRaises(ConnectionError):
            alerts.submit(self.cfg, [])
        self.send.assert_called_once()

    def test_wsl_relay(self):
        client, local = socket.socketpair()
        proxy, remote = socket.socketpair()
        with client, local, proxy, remote:
            client.settimeout(2)
            remote.settimeout(2)
            server = type("Server", (), {"allowed": {socket.inet_aton("44.149.130.136")}})()
            with patch.object(socket, "create_connection", return_value=proxy) as dial:
                worker = threading.Thread(target=gateway.Forward, args=(local, None, server), daemon=True)
                worker.start()
                client.sendall(socket.inet_aton("44.149.130.136"))
                self.assertEqual(gateway.read(remote, 3), bytes.fromhex("050100"))
                remote.sendall(bytes.fromhex("0500"))
                self.assertEqual(gateway.read(remote, 10), bytes.fromhex("05010001") +
                                 socket.inet_aton("44.149.130.136") + (8772).to_bytes(2, "big"))
                remote.sendall(bytes.fromhex("05000001000000000000") + b"Callsign:\r")
                self.assertEqual(gateway.read(client, 10), b"Callsign:\r")
                client.sendall(b"CT1XYZ\r")
                self.assertEqual(gateway.read(remote, 7), b"CT1XYZ\r")
                client.shutdown(socket.SHUT_WR)
                worker.join(2)
                self.assertFalse(worker.is_alive())
                dial.assert_called_once_with(("127.0.0.1", 11080), timeout=10)

    def test_unlisted_gateway_is_denied(self):
        client, local = socket.socketpair()
        with client, local, patch.object(socket, "create_connection") as dial:
            client.sendall(socket.inet_aton("44.149.130.1"))
            gateway.Forward(local, None, type("Server", (), {"allowed": set()})())
            dial.assert_not_called()

    def test_explicit_cms_routes(self):
        original = self.path.read_text()
        for route, count in (("cms", 1), ("hamnet-first", 5)):
            self.path.write_text(original.replace('route = "hamnet"', f'route = "{route}"'))
            cfg = alerts.settings(self.path)
            self.assertEqual(len(cfg["gateways"]), count)
            self.assertEqual(cfg["gateways"][-1], ("Winlink CMS", "cms"))
        self.path.write_text(original.replace('route = "hamnet"', 'route = "external"'))
        with self.assertRaises(ValueError):
            alerts.settings(self.path)

    def test_cms_connects_only_when_enabled(self):
        for allowed in (False, True):
            client, local = socket.socketpair()
            proxy, remote = socket.socketpair()
            with client, local, proxy, remote, patch.object(socket, "create_connection", return_value=proxy) as dial:
                client.sendall(b"CMS!")
                client.shutdown(socket.SHUT_WR)
                server = type("Server", (), {"allowed": {b"CMS!"} if allowed else set()})()
                gateway.Forward(local, None, server)
                if allowed:
                    dial.assert_called_once_with(("cms.winlink.org", 8772), timeout=10)
                else:
                    dial.assert_not_called()

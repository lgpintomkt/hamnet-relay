from email import policy
from email.parser import BytesParser
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import access
from deploy.mail import alerts


class TestWinlink(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.requests, self.state = base / "access.db", base / "mail.db"
        self.path = base / "station.toml"
        example = Path("station.toml.example").read_text()
        self.path.write_text(example.replace("enabled = false", "enabled = true")
                             .replace('sender = ""', 'sender = "relay@operator.example"')
                             .replace('hostname = ""', 'hostname = "mail.operator.example"'))
        self.store = access.Registry(self.path, self.requests)
        self.cfg = alerts.settings(self.path)
        self.send = self.enterContext(patch.object(alerts.subprocess, "run"))
        self.clock = self.enterContext(patch("time.time", return_value=1800000000))

    def scan(self):
        return alerts.scan(self.cfg, self.requests, self.state)

    def test_delivery(self):
        token, req = self.store.request("", "CT1ABC")
        self.assertEqual(self.scan(), 1)
        self.assertEqual(self.scan(), 0)
        self.assertEqual(self.store.state(token)["status"], "pending")
        self.assertTrue(self.store.public["automatic_alerts"])
        self.assertNotIn("operator.example", str(self.store.public))
        args, kwargs = self.send.call_args
        self.assertEqual(args[0][-1], "CR7CKE@winlink.org")
        msg = BytesParser(policy=policy.default).parsebytes(kwargs["input"])
        self.assertTrue(msg["Subject"].startswith("//WL2K "))
        self.assertIn("CT1ABC", msg.get_content())
        self.assertIn(req["code"], msg.get_content())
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
                               ("relay@operator.example", "-option@example.com"),
                               ("mail.operator.example", "bad host")):
            self.path.write_text(original.replace(source, target))
            with self.assertRaises(ValueError):
                alerts.settings(self.path)
        self.send.assert_not_called()

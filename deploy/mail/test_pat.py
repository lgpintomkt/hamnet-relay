"""Offline checks. Docker also exercises the actual Pat compose command."""
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
if __package__:
    from . import pat_send as sender
else:
    import pat_send as sender

REQUEST = dict(Host="cms", From="CR7CKE", To="CR7CKE", Subject="Relay test",
               Body="Local test only", MID="ABCDEF234567")


class PatTests(unittest.TestCase):
    def test_fragmented_reply(self):
        r = sender.Reply()
        r.feed(b";PQ: 12345678\rCMS>\rF")
        self.assertNotEqual(r.status, "accepted")
        r.feed(b"S +\r")
        self.assertEqual(r.status, "accepted")

    def test_refusals(self):
        for line, expected in [(b"*** Unknown client types are not allowed", "refused client"),
                               (b"*** Secure login failed", "secure login"),
                               (b"FS -", "rejected"), (b"FS =", "deferred")]:
            with self.assertRaisesRegex(sender.Failure, expected):
                sender.Reply().feed(line + b"\r")

    def test_no_password(self):
        with self.assertRaisesRegex(sender.Failure, "secure login"):
            sender.send(REQUEST, "")

    def test_stable_id(self):
        def fake_compose(args, **kw):
            self.assertNotIn("secret", str(args))
            self.assertNotIn("secret", str(kw["env"]))
            out = kw["cwd"] / "mail/CR7CKE/out"
            out.mkdir(parents=True)
            (out / "old.b2f").write_bytes(b"Mid: old\r\n\r\nMid: body")
            return sender.subprocess.CompletedProcess(args, 0)
        with tempfile.TemporaryDirectory() as d, patch.object(sender.subprocess, "run", fake_compose):
            _, _, sent = sender.prepare(Path(d), REQUEST, "secret")
            self.assertEqual(sent.name, "ABCDEF234567.b2f")
            self.assertEqual((sent.parent.parent / "out" / sent.name).read_bytes(),
                             b"Mid: ABCDEF234567\r\n\r\nMid: body")

    @unittest.skipUnless(shutil.which("pat"), "Pat is installed in the alerts image")
    def test_real_offline_compose(self):
        with tempfile.TemporaryDirectory() as d:
            _, _, sent = sender.prepare(Path(d), REQUEST, "dummy")
            self.assertTrue((sent.parent.parent / "out" / sent.name).is_file())
            self.assertFalse(sent.exists())


if __name__ == "__main__":
    unittest.main()

"""Offline checks. Docker also exercises the Pat mailbox writer and reader."""
import os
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
        with self.assertRaisesRegex(sender.Failure, "missing or empty"):
            sender.send(REQUEST, "")

    def test_notice_does_not_abort_exchange(self):
        r = sender.Reply()
        r.feed(b";PQ: 12345678\r*** Password recovery reminder\r")
        self.assertEqual(r.status, "login notice without proposal response")
        r.feed(b"FS +\r")
        self.assertEqual(r.status, "accepted")

    def test_rejection_does_not_leak_server_text(self):
        r = sender.Reply()
        r.feed(b"*** Secure log")
        with self.assertRaisesRegex(sender.Failure, "^Winlink server rejected secure login$"):
            r.feed(b"in failed for PRIVATE DETAILS\r")

    def test_password_sources(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "password"
            self.assertEqual(sender.read_password(path), "")
            path.write_bytes(b"MixedCase\r\n")
            self.assertEqual(sender.read_password(path), "MixedCase")
            with self.assertRaisesRegex(sender.Failure, "unreadable"):
                sender.read_password(Path(d))

    def test_stable_id(self):
        def fake_compose(args, **kw):
            self.assertNotIn("secret", str(args))
            self.assertNotIn("secret", str(kw["env"]))
            out = kw["cwd"] / "mail/CR7CKE/out"
            out.mkdir(parents=True)
            self.assertEqual(args, ["relay-outbox"])
            self.assertNotIn("secret", kw["input"])
            self.assertFalse((kw["cwd"] / "config.json").exists())
            (out / "ABCDEF234567.b2f").write_bytes(b"Mid: ABCDEF234567\r\n\r\nMid: body")
            return sender.subprocess.CompletedProcess(args, 0)
        with tempfile.TemporaryDirectory() as d, patch.object(sender.subprocess, "run", fake_compose):
            _, _, sent = sender.prepare(Path(d), REQUEST, "secret")
            self.assertEqual(sent.name, "ABCDEF234567.b2f")
            self.assertEqual((sent.parent.parent / "out" / sent.name).read_bytes(),
                             b"Mid: ABCDEF234567\r\n\r\nMid: body")

    def test_tactical_credentials(self):
        q = dict(REQUEST, Login="CR7CKE", From="WEBDV-CR7CKE")
        with tempfile.TemporaryDirectory() as d, patch.object(sender, "read_password") as read:
            root = Path(d)
            read.return_value = ""
            with self.assertRaisesRegex(sender.Failure, "Tactical password missing"):
                sender.prepare(root, q, "primary")
            read.assert_called_once_with(Path("/credentials/tactical-WEBDV-CR7CKE"))
            read.return_value = "separate"
            out = root / "mail/CR7CKE/out"
            out.mkdir(parents=True)
            (out / (q["MID"] + ".b2f")).touch()
            with patch.object(sender.subprocess, "run") as run:
                run.return_value.returncode = 0
                cmd, env, sent = sender.prepare(root, q, "primary")
                self.assertNotIn("separate", str((cmd, env, run.call_args)))
                cfg = sender.json.loads((root / "config.json").read_text())
                self.assertEqual(cfg["mycall"], "CR7CKE")
                self.assertEqual(cfg["auxiliary_addresses"], ["WEBDV-CR7CKE:separate"])
                self.assertEqual(sent.parent.parent.name, "CR7CKE")

    def test_outbox_errors(self):
        for code, reason in [(2, "address"), (3, "message"), (4, "write"), (5, "verification"),
                             (0, "missing")]:
            with tempfile.TemporaryDirectory() as d, patch.object(sender.subprocess, "run") as run:
                run.return_value.returncode = code
                with self.assertRaisesRegex(sender.Failure, reason):
                    sender.prepare(Path(d), REQUEST, "secret")

    @unittest.skipUnless(os.getenv("RELAY_IMAGE_TEST") or shutil.which("relay-outbox"),
                         "Requires the alerts image")
    def test_real_offline_compose(self):
        with tempfile.TemporaryDirectory() as d:
            q = dict(REQUEST, Login="CR7CKE", From="WEBDV-CR7CKE")
            with patch.object(sender, "read_password", return_value="dummy-aux"):
                cmd, env, sent = sender.prepare(Path(d), q, "dummy")
            # Verify that real Pat loads this isolated configuration without dialing.
            probe = sender.subprocess.run(cmd + ["--send-only", "env"], cwd=d, env=env,
                                          capture_output=True, text=True, timeout=12)
            self.assertEqual(probe.returncode, 0, probe.stderr + probe.stdout)
            self.assertIn('PAT_MYCALL="CR7CKE"', probe.stdout)
            self.assertIn(f'PAT_MAILBOX_PATH="{d}/mail"', probe.stdout)
            self.assertTrue((sent.parent.parent / "out" / sent.name).is_file())
            self.assertFalse(sent.exists())


if __name__ == "__main__":
    unittest.main()

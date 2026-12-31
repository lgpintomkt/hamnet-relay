import base64
import hashlib
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import shutil
import tempfile
import threading
import unittest
from unittest.mock import patch

import access
import enrollment
from tools import backoffice as ui, backoffice_actions as actions


class Backoffice(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.enterContext(patch.object(enrollment, "KEY", root / "master"))
        self.enterContext(patch.dict(os.environ, RELAY_AUTO_LOGIN="1",
                                     RELAY_OVERLAYS="0", RELAY_DIALOG_PROBE="0"))
        self.store = access.Registry("station.toml.example", root / "access.db")
        token, state = self.store.request("", "CT1ABC")
        self.request = dict(ref=access.digest(token)[:16], call="CT1ABC", code=state["code"])

    def act(self, action, **kwargs):
        return actions.run(self.store, {**self.request, "action": action, **kwargs})

    def test_browser_binding(self):
        self.assertEqual(self.act("list")["rows"][0]["code"], self.request["code"])
        with self.assertRaises(ValueError):
            self.act("approve", call="CT2ABC")
        with self.assertRaises(ValueError):
            self.act("issue")
        self.act("approve")
        with self.assertRaises(ValueError):
            self.act("issue", call="CT2ABC")
        with patch.dict(os.environ, RELAY_AUTO_LOGIN="0"):
            with self.assertRaises(ValueError):
                self.act("issue")
        self.assertNotIn("token", self.act("list")["rows"][0])

    @unittest.skipUnless(shutil.which("node"), "requires Node for the offline form")
    def test_reply(self):
        from test_auto_login import browser_reply
        self.act("approve")
        issued = self.act("issue")
        doc = base64.b64decode(issued["html"])
        self.assertEqual(hashlib.sha256(doc).hexdigest(), issued["sha"])
        raw = browser_reply(doc)
        reply = base64.b64encode(raw).decode()
        fp = hashlib.sha256(raw).hexdigest()[:32]
        with self.assertRaises(ValueError):
            self.act("import", reply=reply, fingerprint="0" * 32)
        self.act("import", reply=reply, fingerprint=fp)
        self.assertTrue(self.act("list")["rows"][0]["enrolled"])
        with self.assertRaises(ValueError):
            self.act("import", reply=reply, fingerprint=fp)
        self.act("remove")
        self.assertFalse(self.act("list")["rows"][0]["enrolled"])

    def test_local_api(self):
        server = ui.http.server.ThreadingHTTPServer(("127.0.0.1", 0), ui.Console)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        def post(**extra):
            headers = {"Host": ui.HOST, "Origin": "http://" + ui.HOST,
                       "Content-Type": "application/json", "Authorization": "Bearer " + ui.TOKEN}
            headers.update(extra)
            c = HTTPConnection(*server.server_address, timeout=3)
            try:
                c.request("POST", "/api", json.dumps({"action": "list"}), headers)
                return c.getresponse().status
            finally:
                c.close()
        with patch.object(ui, "backend", return_value={}) as backend:
            self.assertEqual(post(Origin="http://example.invalid"), 403)
            self.assertEqual(post(Host="example.invalid"), 403)
            self.assertEqual(post(Authorization=""), 403)
            backend.assert_not_called()
            self.assertEqual(post(), 200)

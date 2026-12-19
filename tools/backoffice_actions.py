"""Fixed entry point run inside the existing backend by tools/backoffice.py."""
import base64
import hashlib
import json
import os
import re
import sys

import access
import enrollment


def run(store, data):
    action = data["action"]
    enabled = (store.remember and os.getenv("RELAY_AUTO_LOGIN") == "1"
               and os.getenv("RELAY_OVERLAYS") != "1" and os.getenv("RELAY_DIALOG_PROBE") != "1")
    if action == "list":
        with store.transaction() as db:
            rows = db.execute("""
                SELECT b.call, substr(b.token,1,16) AS ref, b.code, b.expires,
                       e.until_ts AS deadline, e.record IS NOT NULL AS enrolled
                FROM browsers b LEFT JOIN enrollments e ON b.token=e.owner
                ORDER BY b.code IS NULL, e.pending IS NULL, b.created DESC, b.call
            """)
            return dict(station=store.public["station"]["name"], enabled=enabled,
                        duration=store.default, rows=[dict(row) for row in rows])
    ref = data["ref"]
    call = access.callsign(data["call"])
    if not re.fullmatch("[0-9a-f]{16}", ref):
        raise ValueError()
    if action in ("approve", "reject"):
        code = data["code"]
        with store.transaction() as db:
            if not db.execute("SELECT 1 FROM browsers WHERE code=? AND call=? AND substr(token,1,16)=?",
                              (code, call, ref)).fetchone():
                raise ValueError()
        store.command([action, code])
        return {}
    with store.transaction() as db:
        owner, actual = enrollment.identify(db, ref)
        if actual != call:
            raise ValueError()
        if action == "remove":
            db.execute("DELETE FROM enrollments WHERE owner=?", (owner,))
            db.execute("DELETE FROM qso_login WHERE owner=?", (owner,))
            return {}
    if not enabled:
        raise ValueError()
    if action == "issue":
        html = enrollment.issue(store, ref, call)
        with store.transaction() as db:
            deadline = db.execute("SELECT until_ts FROM enrollments WHERE owner=?", (owner,)).fetchone()[0]
        return dict(deadline=deadline, html=base64.b64encode(html).decode(), sha=hashlib.sha256(html).hexdigest())
    if action == "import":
        fp = data["fingerprint"]
        if not re.fullmatch("[a-fA-F0-9]{32}", fp):
            raise ValueError()
        raw = base64.b64decode(data["reply"], validate=True)
        if not 0 < len(raw) <= 8192:
            raise ValueError()
        enrollment.accept(store, ref, raw, fp)
        return {}
    raise ValueError()


if __name__ == "__main__":
    try:
        registry = access.Registry(os.environ["STATION_CONFIG"], "/var/lib/relay/owned/access.db")
        print(json.dumps(run(registry, json.load(sys.stdin))))
    except ValueError as exc:
        known = {"Fingerprint mismatch", "Expired or consumed", "Browser limit reached for this callsign",
                 "Restore the original station vault key", "Expected one approved browser"}
        print(json.dumps({"error": str(exc) if str(exc) in known else
                          "Request rejected. Check the browser, reply and expiry, then refresh."}))

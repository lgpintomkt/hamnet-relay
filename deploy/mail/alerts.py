"""Outbound Winlink notifications for pending browser approvals."""
from contextlib import closing
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path
import logging
import re
import signal
import sqlite3
import subprocess
import sys
import time
import tomllib

CONFIG = Path("/etc/relay.toml")
REQUESTS = Path("/requests/owned/access.db")
STATE = Path("/var/lib/relay-mail/sent.db")
DOMAIN = r"(?=.{1,253}$)(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}"


def settings(path=CONFIG):
    config = tomllib.loads(path.read_text(encoding="utf-8"))
    mail = config.get("notifications", {})
    if mail.get("enabled", False) is not True:
        return None
    sender = mail.get("sender", "")
    host = mail.get("hostname", "")
    recipient = config.get("contact", {}).get("winlink", {}).get("address", "")
    name = config["station"]["name"]
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._+-]{0,63}@" + DOMAIN, sender):
        raise ValueError("Set notifications.sender to an address you control")
    if not re.fullmatch(DOMAIN, host):
        raise ValueError("Set notifications.hostname to the public mail hostname")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,15}@winlink\.org", recipient, re.I):
        raise ValueError("Check contact.winlink.address")
    if not re.fullmatch(r"[A-Za-z0-9 ._/-]{1,45}", name):
        raise ValueError("Use a short station name without special characters")
    return host, sender, recipient, name


def submit(cfg, rows):
    host, sender, recipient, name = cfg
    msg = EmailMessage()
    msg["From"], msg["To"] = sender, recipient
    msg["Date"] = formatdate(usegmt=True)
    msg["Message-ID"] = make_msgid(domain=host)
    if rows:
        title = rows[0][0] if len(rows) == 1 else f"{len(rows)} requests"
        msg["Subject"] = f"//WL2K Relay {name} - {title}"
        lines = [f"Browser access requested at {name}.", ""]
        for call, code, expires, _ in rows:
            until = datetime.fromtimestamp(expires, timezone.utc)
            lines.append(f"{call}  {code}  expires {until:%d %b %H:%M} UTC")
        lines.extend(["", "Verify the callsign independently. Check the code is still pending.",
                      "On the station: sudo bash wsl.sh pending", "Then: sudo bash wsl.sh approve CODE",
                      "Replies do not grant access."])
    else:
        msg["Subject"] = f"//WL2K Relay {name} - mail test"
        lines = ["Test from HAMNET Relay. No approval requested."]
    msg.set_content("\n".join(lines))
    subprocess.run(["/usr/sbin/sendmail", "-i", "-f", sender, "--", recipient],
                   input=msg.as_bytes(), check=True, timeout=20)


def scan(cfg, requests=REQUESTS, state=STATE, now=None):
    now = int(time.time()) if now is None else now
    with closing(sqlite3.connect(state)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS sent (
            code TEXT, created INTEGER, expires INTEGER, queued INTEGER,
            PRIMARY KEY(code, created))""")
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM sent WHERE expires <= ? AND queued <= ?", (now, now - 3600))
        # Batch bursts, with at most one mail every three minutes.
        if db.execute("SELECT 1 FROM sent WHERE queued > ?", (now - 180,)).fetchone():
            return 0
        with closing(sqlite3.connect(requests.as_uri() + "?mode=ro", uri=True)) as src:
            pending = src.execute("""SELECT call, code, expires, created FROM browsers
                WHERE code IS NOT NULL AND expires > ? ORDER BY created""", (now,)).fetchall()
        rows = [r for r in pending if not db.execute(
            "SELECT 1 FROM sent WHERE code=? AND created=?", (r[1], r[3])).fetchone()][:16]
        if rows:
            submit(cfg, rows)
            db.executemany("INSERT INTO sent VALUES (?,?,?,?)",
                           [(code, created, expires, now) for _, code, expires, created in rows])
            print(f"Queued Winlink alert for {len(rows)} pending request(s)", flush=True)
        return len(rows)


def run(cfg):
    subprocess.run(["postconf", "-e", "myhostname=" + cfg[0]], check=True)
    server = subprocess.Popen(["postfix", "start-fg"])
    def stop(*_):
        raise SystemExit(0)
    signal.signal(signal.SIGTERM, stop)
    try:
        while server.poll() is None:
            try:
                if REQUESTS.exists():
                    scan(cfg)
            except (OSError, sqlite3.Error, subprocess.SubprocessError) as exc:
                logging.warning("Notification pending, retrying (%s)", type(exc).__name__)
            time.sleep(10)
        raise SystemExit("Postfix stopped")
    finally:
        if server.poll() is None:
            server.terminate()
            server.wait(timeout=8)


if __name__ == "__main__":
    if sys.argv[1:] == ["check"]:
        print("on" if settings(Path("station.toml")) else "off")
    else:
        cfg = settings()
        if not cfg:
            sys.exit("Notifications disabled")
        if sys.argv[1:] == ["test"]:
            submit(cfg, [])
            print("Test queued locally. Inspect mail logs and confirm receipt in Winlink.")
        elif sys.argv[1:] == ["run"]:
            run(cfg)
        else:
            sys.exit("Use check, run or test")

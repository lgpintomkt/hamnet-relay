"""Send approval requests via HAMNET or the selected Winlink CMS route."""
import base64
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import ipaddress
import json
import logging
from pathlib import Path
import re
import secrets
import sqlite3
import subprocess
import sys
import time
import tomllib

CONFIG = Path("/etc/relay.toml")
REQUESTS = Path("/requests/owned/access.db")
STATE = Path("/var/lib/relay-mail/sent.db")
HAMNET = ipaddress.ip_network("44.128.0.0/10")


def settings(path=CONFIG):
    config = tomllib.loads(path.read_text(encoding="utf-8"))
    mail = config.get("notifications", {})
    if mail.get("enabled", False) is not True:
        return None
    login = mail.get("mycall", "").upper()
    sender = mail.get("tactical_from", login).strip().upper()
    contact = config["contact"]["winlink"]
    recipient = mail.get("recipient", contact["address"]).strip().upper()
    name = config["station"]["name"]
    if not re.fullmatch(r"[A-Z0-9]{3,10}(-[0-9]{1,2})?", login):
        raise ValueError("Set notifications.mycall to your Winlink login callsign")
    if sender != login and (sender in ("TEST", "SYSTEM") or len(sender) > 24 or
                            not re.fullmatch(r"[A-Z]{3,}(?:-[A-Z0-9]+)?", sender)):
        raise ValueError("Set tactical_from to your registered tactical name without @winlink.org")
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9-]{2,23}@WINLINK[.]ORG", recipient):
        raise ValueError("Use a Winlink mailbox for the alert recipient")
    if not re.fullmatch(r"[A-Za-z0-9 ._/-]{1,45}", name):
        raise ValueError("Invalid station name")
    route = mail.get("route", "hamnet")
    if route not in ("hamnet", "hamnet-first", "cms"):
        raise ValueError("Choose hamnet, hamnet-first or cms")
    gateways = []
    for entry in ([] if route == "cms" else contact.get("gateways", [])):
        host = ipaddress.IPv4Address(entry["host"])
        if (host not in HAMNET or entry["port"] != 8772
                or not re.fullmatch(r"[A-Z0-9-]{3,15}", entry["callsign"])):
            raise ValueError("Only HAMNET IPv4 Winlink gateways on TCP 8772 are permitted")
        gateways.append((entry["callsign"], str(host)))
    if route != "cms" and not 1 <= len(gateways) <= 12:
        raise ValueError("Configure 1 to 12 Winlink gateways")
    if route in ("hamnet-first", "cms"):
        gateways.append(("Winlink CMS", "cms"))
    return dict(login=login, sender=sender, recipient=recipient.split("@")[0], name=name, gateways=gateways)


def submit(cfg, rows):
    name = cfg["name"]
    recipient = cfg["recipient"]
    if recipient in (cfg["sender"], "TEST"):
        if rows:
            raise ConnectionError("Set notifications.recipient to a separate Winlink mailbox")
        recipient = "TEST"
        print("Self-test via TEST@winlink.org. Check the sender inbox in one minute.", flush=True)
    if rows:
        title = rows[0][0] if len(rows) == 1 else f"{len(rows)} requests"
        lines = [f"Browser access requested at {name}.", ""]
        for call, code, expires, _ in rows:
            until = datetime.fromtimestamp(expires, timezone.utc)
            lines.append(f"{call}  {code}  expires {until:%d %b %H:%M} UTC")
        lines.extend(["", "Verify the callsign independently and check the request is pending.",
                      "sudo bash wsl.sh pending", "sudo bash wsl.sh approve CODE",
                      "Replies do not grant access."])
    else:
        title = "test"
        lines = ["Test from HAMNET Relay. No approval requested."]
    # The same request batch keeps its MID across gateway changes and retries.
    identity = [name, cfg["login"], cfg["sender"], recipient, rows or secrets.token_hex(16)]
    mid = base64.b32encode(hashlib.sha256(json.dumps(identity).encode()).digest())[:12].decode()
    for call, host in cfg["gateways"]:
        request = dict(Host=host, Login=cfg["login"], From=cfg["sender"], To=recipient, MID=mid,
                       Subject=f"Relay {name} - {title}", Body="\n".join(lines))
        try:
            result = subprocess.run(["python3", "/pat_send.py"], input=json.dumps(request),
                                    text=True, capture_output=True, timeout=105)
        except subprocess.TimeoutExpired:
            logging.warning("%s timed out", call)
            continue
        if result.returncode == 0:
            print(f"{call}: {mid} {result.stdout.strip()}", flush=True)
            return
        reason = result.stderr.strip()
        if reason in {"Tactical password missing", "check Winlink secure login", "Winlink password missing or empty",
                      "Winlink password file unreadable", "Winlink login temporarily blocked",
                      "Winlink password expired", "Winlink server rejected secure login"}:
            raise ConnectionError(f"{call} — {reason}")
        if not re.fullmatch(r"[a-zA-Z ]{1,60}", reason):
            reason = "sender failed"
        logging.warning("%s did not acknowledge the alert (%s)", call, reason)
    raise ConnectionError("No configured Winlink route acknowledged the alert")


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
            print(f"Processed Winlink alert for {len(rows)} pending request(s)", flush=True)
        return len(rows)


def run(cfg):
    if cfg["recipient"] in (cfg["sender"], "TEST"):
        logging.warning("Approval mail paused. Set notifications.recipient to a separate Winlink mailbox.")
        while True:
            time.sleep(3600)
    delay = 10
    while True:
        try:
            if REQUESTS.exists() and Path("/link/gateway.sock").is_socket():
                scan(cfg)
            delay = 10
        except (OSError, sqlite3.Error, subprocess.SubprocessError) as exc:
            delay = min(max(delay * 2, 60), 900)
            logging.warning("Alert pending (%s). Retrying in %ds", exc, delay)
        time.sleep(delay)


if __name__ == "__main__":
    if sys.argv[1:] == ["check"]:
        print("on" if settings(Path("station.toml")) else "off")
    else:
        cfg = settings()
        if not cfg:
            sys.exit("Notifications disabled")
        if sys.argv[1:] == ["test"]:
            try:
                submit(cfg, [])
            except ConnectionError as exc:
                sys.exit(str(exc))
        elif sys.argv[1:] == ["run"]:
            run(cfg)
        else:
            sys.exit("Use check, run or test")

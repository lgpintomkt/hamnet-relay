"""Owner-managed HAMNET browser grants. Only token digests reach disk."""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import re
import secrets
import sqlite3
import time
import tomllib

COOKIE = "relay_browser"


def duration(value):
    if value == "permanent":
        return None
    match = re.fullmatch(r"([1-9]\d{0,3})([mhd])", value)
    if not match:
        raise ValueError("Use a positive duration such as 30m, 24h, 7d or permanent")
    return int(match[1]) * {"m": 60, "h": 3600, "d": 86400}[match[2]]


def digest(token):
    return sha256(token.encode()).hexdigest()


def callsign(value):
    if not isinstance(value, str):
        raise ValueError("Enter your callsign")
    value = value.strip().upper()
    if not (3 <= len(value) <= 16 and re.fullmatch(r"[A-Z0-9]+(?:/[A-Z0-9]+)*", value)
            and re.search("[A-Z]", value) and re.search("[0-9]", value)):
        raise ValueError("Enter a callsign with letters and digits")
    return value


class Registry:
    def __init__(self, path, database):
        with open(path, "rb") as file:
            config = tomllib.load(file)
        phone = config.get("voip", {})
        self.voip_number = None
        self.voip_destinations = {}
        if phone.get("enabled") is True:
            number = phone.get("number")
            if not isinstance(number, str) or not re.fullmatch("[0-9]{2,32}", number):
                raise ValueError("Set the VoIP station number as a digit string")
            from voip.routes import aliases
            self.voip_destinations = aliases(phone.get("destinations", {}))
            self.voip_number = number
        # Keep personal email out of the public contact response.
        address = config.get("enrollment", {}).get("email", "")
        self.enrollment_email = address if isinstance(address, str) and re.fullmatch(
            r"[A-Za-z0-9._+-]+@[A-Za-z0-9.-]+[.][A-Za-z]{2,}", address) else ""
        self.public = {"station": config["station"], "contact": config.get("contact", {})}
        # Gateways are backend delivery routes, not instructions for applicants.
        self.public["contact"].get("winlink", {}).pop("gateways", None)
        mail = config.get("notifications", {})
        contact = self.public["contact"].get("winlink", {})
        target = mail.get("recipient", contact.get("address", "")).strip().upper().split("@")[0]
        self.public["automatic_alerts"] = (mail.get("enabled") is True and
                                           target not in ("", "TEST", mail.get("tactical_from", mail.get("mycall", "")).strip().upper()))
        settings = config["authorization"]
        if settings["mode"] != "manual" or settings["require_callsign"] is not True:
            raise ValueError("Only manual approval with a callsign is supported")
        self.remember = settings["remember_browser"]
        self.limit = settings["max_devices"]
        self.ttl = duration(settings["request_expiry"])
        self.default = settings["default_duration"]
        duration(self.default)
        if (not self.ttl or type(self.limit) is not int or self.limit < 1
                or type(self.remember) is not bool):
            raise ValueError("Check request_expiry, remember_browser and max_devices")
        self.database = database
        with closing(sqlite3.connect(database)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS browsers (
                token TEXT PRIMARY KEY, call TEXT NOT NULL, code TEXT UNIQUE,
                expires INTEGER, created INTEGER NOT NULL)""")
            db.execute("CREATE TABLE IF NOT EXISTS profiles (owner TEXT PRIMARY KEY, sealed BLOB NOT NULL)")
            import enrollment
            enrollment.initialize(db)
            db.execute("CREATE TABLE IF NOT EXISTS qso_login (owner TEXT PRIMARY KEY, sealed BLOB NOT NULL)")
            db.execute("""CREATE TRIGGER IF NOT EXISTS clear_login AFTER DELETE ON browsers
                          BEGIN DELETE FROM qso_login WHERE owner=OLD.token; END""")
            db.execute("""CREATE TABLE IF NOT EXISTS overlay_blocks (
                owner TEXT, generation BLOB, part INTEGER, data BLOB,
                PRIMARY KEY(owner,generation,part)) WITHOUT ROWID""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS clear_overlay AFTER DELETE ON browsers
                          BEGIN DELETE FROM overlay_blocks WHERE owner=OLD.token; END""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS delete_overlay AFTER DELETE ON profiles
                          BEGIN DELETE FROM overlay_blocks WHERE owner=OLD.owner; END""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS clear_profile AFTER DELETE ON browsers
                          BEGIN DELETE FROM profiles WHERE owner=OLD.token; END""")

    @contextmanager
    def transaction(self):
        with closing(sqlite3.connect(self.database, timeout=1)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM browsers WHERE expires <= ?", (int(time.time()),))
            db.execute("DELETE FROM enrollments WHERE until_ts <= ? AND record IS NULL", (int(time.time()),))
            db.execute("UPDATE enrollments SET pending=NULL,until_ts=NULL WHERE until_ts <= ?", (int(time.time()),))
            yield db

    @staticmethod
    def lookup(db, token):
        row = db.execute("SELECT * FROM browsers WHERE token=?", (digest(token),)).fetchone()
        if not row:
            return {"status": "new"}
        return {"status": "pending" if row["code"] else "approved",
                "callsign": row["call"], "code": row["code"], "expires": row["expires"]}

    def state(self, token, *, consume=False):
        with self.transaction() as db:
            result = self.lookup(db, token)
            if consume and not self.remember and result["status"] == "approved":
                db.execute("DELETE FROM browsers WHERE token=?", (digest(token),))
            return result

    def request(self, token, call):
        call = callsign(call)
        with self.transaction() as db:
            if self.lookup(db, token)["status"] != "new":
                raise ValueError("This browser already has a request. Reload the page.")
            if db.execute("SELECT count(*) FROM browsers WHERE code IS NOT NULL").fetchone()[0] >= 256:
                raise ValueError("Request queue full. Contact the station operator.")
            token = secrets.token_urlsafe(32)
            now = int(time.time())
            while True:
                code = f"{secrets.randbelow(100000000):08d}"
                if not db.execute("SELECT 1 FROM browsers WHERE code=?", (code,)).fetchone():
                    break
            db.execute("INSERT INTO browsers VALUES (?,?,?,?,?)",
                       (digest(token), call, code, now + self.ttl, now))
            return token, self.lookup(db, token)

    def forget(self, token):
        with self.transaction() as db:
            db.execute("DELETE FROM browsers WHERE token=?", (digest(token),))

    def command(self, args):
        with self.transaction() as db:
            match args:
                case ["users" | "pending" as action]:
                    pending = action == "pending"
                    rows = db.execute("""SELECT * FROM browsers
                        WHERE (code IS NOT NULL)=? ORDER BY created""", (pending,))
                    lines = []
                    for row in rows:
                        end = row["expires"]
                        expiry = (datetime.fromtimestamp(end, timezone.utc).isoformat()
                                  if end else "permanent")
                        lines.append(f"{row['call']} {row['code'] or 'approved'} {expiry}")
                    return "\n".join(lines) or "No entries"
                case ["approve", code, *options] if len(options) <= 1:
                    row = db.execute("SELECT call FROM browsers WHERE code=?", (code,)).fetchone()
                    if not row:
                        raise ValueError("Unknown or expired request")
                    count = db.execute("SELECT count(*) FROM browsers WHERE call=? AND code IS NULL",
                                       (row["call"],)).fetchone()[0]
                    if count >= self.limit:
                        raise ValueError("Browser limit reached for this callsign")
                    ttl = duration(options[0] if options else self.default)
                    end = int(time.time()) + ttl if ttl else None
                    db.execute("UPDATE browsers SET expires=?, code=NULL WHERE code=?", (end, code))
                    return "Approved " + row["call"]
                case ["reject", code]:
                    result = db.execute("DELETE FROM browsers WHERE code=?", (code,))
                case ["revoke", call]:
                    result = db.execute("DELETE FROM browsers WHERE call=?", (callsign(call),))
                case ["extend", call, period]:
                    ttl = duration(period)
                    result = db.execute("""UPDATE browsers SET expires=expires + ?
                        WHERE call=? AND code IS NULL AND expires IS NOT NULL""", (ttl, callsign(call)))
                case _:
                    raise ValueError("Use pending, users, approve CODE [duration], reject CODE, "
                                     "revoke CALL or extend CALL duration")
            if not result.rowcount:
                raise ValueError("No matching entries")
            return f"Updated {result.rowcount} browser(s)"

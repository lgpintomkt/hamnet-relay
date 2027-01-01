"""One-use, browser-bound enrollment. Only the local CLI can import records."""
import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import time

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.twofactor.totp import TOTP

import access
from voip import identity
from headless import Problem

ROOT = Path(__file__).parent
KEY = Path("/app/vault/master")
HEADER = b'{"alg":"RSA-OAEP-256","enc":"A256GCM"}'


def initialize(db):
    # Old HTTP registrations have no verified second factor. Never upgrade them silently.
    db.execute("""CREATE TABLE IF NOT EXISTS enrollments (
        owner TEXT PRIMARY KEY, pending BLOB, until_ts INTEGER, record BLOB,
        last_step INTEGER DEFAULT -1, failures INTEGER DEFAULT 0, lock_until INTEGER DEFAULT 0)""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS clear_enrollment AFTER DELETE ON browsers
                BEGIN DELETE FROM enrollments WHERE owner=OLD.token; END""")

    db.execute("""CREATE TABLE IF NOT EXISTS telephone (
        call TEXT PRIMARY KEY, owner TEXT UNIQUE NOT NULL)""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS unlink_phone AFTER DELETE ON enrollments
                BEGIN DELETE FROM telephone WHERE owner=OLD.owner; END""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS replace_phone AFTER UPDATE OF record ON enrollments
                BEGIN DELETE FROM telephone WHERE owner=OLD.owner; END""")


def master(create=False):
    if create and not KEY.exists():
        with os.fdopen(os.open(KEY, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as out:
            out.write(os.urandom(32))
    key = KEY.read_bytes()
    if len(key) != 32:
        raise ValueError("Invalid vault key")
    return AESGCM(key)


def seal(key, purpose, owner, raw):
    nonce = os.urandom(12)
    return nonce + key.encrypt(nonce, raw, (purpose + owner).encode())


def unseal(blob, purpose, owner):
    return master().decrypt(blob[:12], blob[12:], (purpose + owner).encode())


def identify(db, tag):
    if not re.fullmatch("[0-9a-f]{16}", tag):
        raise ValueError("Invalid browser reference")
    rows = db.execute("SELECT token, call FROM browsers WHERE code IS NULL AND substr(token,1,16)=?",
                      (tag,)).fetchall()
    if len(rows) != 1:
        raise ValueError("Expected one approved browser")
    return rows[0]


def issue(registry, tag, call):
    if not registry.remember:
        raise ValueError("Enable remember_browser")
    with registry.transaction() as db:
        owner, actual = identify(db, tag)
        if access.callsign(call) != actual:
            raise ValueError("Call mismatch")
    private = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    raw = private.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption())
    public = private.public_key().public_bytes(serialization.Encoding.DER,
                                               serialization.PublicFormat.SubjectPublicKeyInfo)
    expires = int(time.time()) + 86400
    with registry.transaction() as db:
        if identify(db, tag)["token"] != owner:
            raise ValueError("Approval changed")
        if not KEY.exists() and db.execute("SELECT 1 FROM enrollments LIMIT 1").fetchone():
            raise ValueError("Restore the original station vault key")
        pending = seal(master(True), "pending:", owner, raw)
        db.execute("""INSERT INTO enrollments(owner,pending,until_ts) VALUES(?,?,?)
                    ON CONFLICT(owner) DO UPDATE SET pending=excluded.pending, until_ts=excluded.until_ts""",
                   (owner, pending, expires))
    config = dict(tag=tag, call=actual, expires=expires, contact=registry.enrollment_email,
                  public=base64.b64encode(public).decode(), station=registry.public["station"]["name"])
    encoded = base64.b64encode(json.dumps(config).encode()).decode()
    script = (ROOT / "form.js").read_text().replace("CONFIG64", encoded)
    return ((ROOT / "form.html").read_text()
            .replace("/*LICENSE*/", (ROOT / "LICENSE.qrcode").read_text())
            .replace("/*QRCODE*/", (ROOT / "qrcode.min.js").read_text())
            .replace("/*SCRIPT*/", script)).encode()


def decode(value):
    if not re.fullmatch(rb"[A-Za-z0-9_-]+", value):
        raise ValueError()
    return base64.urlsafe_b64decode(value + b"=" * (-len(value) % 4))


def accept(registry, tag, attachment, fingerprint):
    if not registry.remember or len(attachment) > 8192:
        raise ValueError()
    actual = hashlib.sha256(attachment).hexdigest()[:32]
    if not hmac.compare_digest(actual, fingerprint.lower()):
        raise ValueError("Fingerprint mismatch")
    header, wrapped, iv, body, mac = attachment.split(b".")
    if decode(header) != HEADER or len(decode(iv)) != 12 or len(decode(mac)) != 16:
        raise ValueError()
    with registry.transaction() as db:
        owner, call = identify(db, tag)
        row = db.execute("SELECT pending,until_ts FROM enrollments WHERE owner=?", (owner,)).fetchone()
        if not row or not row["pending"] or time.time() >= row["until_ts"]:
            raise ValueError("Expired or consumed")
        private = serialization.load_der_private_key(unseal(row["pending"], "pending:", owner), None)
        key = private.decrypt(decode(wrapped), padding.OAEP(padding.MGF1(hashes.SHA256()), hashes.SHA256(), None))
        if len(key) != 32:
            raise ValueError()
        data = json.loads(AESGCM(key).decrypt(decode(iv), decode(body) + decode(mac), header))
        email, password, seed = data["email"], data["password"], data["seed"]
        if (data["tag"] != tag or data["call"] != call or not re.fullmatch("[A-Z2-7]{32}", seed)
                or not all(re.fullmatch(r"[ -~]{1,128}", value) and value.count("%s") < 8
                           for value in (email, password)) or not re.fullmatch("[^ @]+@[^ @]+", email)):
            raise ValueError()
        sealed = seal(master(), "login:", owner, json.dumps([email, password, seed]).encode())
        db.execute("DELETE FROM qso_login WHERE owner=?", (owner,))
        db.execute("""UPDATE enrollments SET pending=NULL,until_ts=NULL,record=?,last_step=?,
                      failures=0,lock_until=0 WHERE owner=?""",
                   (sealed, int(time.time()) // 30, owner))


def status(registry, token, delete=False):
    owner = access.digest(token)
    with registry.transaction() as db:
        if not registry.remember or registry.lookup(db, token)["status"] != "approved":
            raise Problem("Approval expired")
        if delete:
            db.execute("DELETE FROM enrollments WHERE owner=?", (owner,))
            db.execute("DELETE FROM qso_login WHERE owner=?", (owner,))
        return bool(db.execute("SELECT 1 FROM enrollments WHERE owner=? AND record IS NOT NULL",
                               (owner,)).fetchone())


def telephone(registry, token, enabled=None):
    """Only the currently approved browser can link or unlink its enrollment."""
    if not registry.voip_number or not registry.remember:
        return None
    owner = access.digest(token)
    with registry.transaction() as db:
        state = registry.lookup(db, token)
        if state["status"] != "approved":
            return None
        call = state["callsign"]
        try:
            identifier = identity.number(call)
        except ValueError:
            return None
        linked = db.execute("SELECT owner FROM telephone WHERE call=?", (call,)).fetchone()
        if enabled is True:
            if linked and linked["owner"] != owner:
                raise Problem("Disable telephone access on the linked browser first.")
            if not db.execute("SELECT 1 FROM enrollments WHERE owner=? AND record IS NOT NULL",
                              (owner,)).fetchone():
                raise Problem("Complete authenticator enrollment first.")
            db.execute("INSERT OR IGNORE INTO telephone VALUES (?,?)", (call, owner))
        elif enabled is False:
            db.execute("DELETE FROM telephone WHERE owner=?", (owner,))
        return {"number": registry.voip_number, "id": identifier,
                "linked": bool(db.execute("SELECT 1 FROM telephone WHERE owner=?", (owner,)).fetchone())}


def _phone_owner(db, identifier):
    try:
        call = identity.decode(identifier)
    except ValueError:
        raise Problem("Telephone access unavailable") from None
    row = db.execute("""SELECT t.owner FROM telephone t JOIN browsers b
                        ON b.token=t.owner AND b.call=t.call
                        WHERE t.call=? AND b.code IS NULL""", (call,)).fetchone()
    if not row:
        raise Problem("Telephone access unavailable")
    return row["owner"]


def authorize(registry, token, code):
    return _verify(registry, token, code, telephone_id=None)


def authorize_phone(registry, identifier, code):
    """Internal only. Never accept a caller-supplied browser token."""
    if not registry.voip_number or not identifier:
        raise Problem("Telephone access unavailable")
    return _verify(registry, None, code, telephone_id=identifier)


def _phone_record(registry, identifier, revision):
    with registry.transaction() as db:
        owner = _phone_owner(db, identifier)
        row = db.execute("SELECT record FROM enrollments WHERE owner=?", (owner,)).fetchone()
        if (not registry.voip_number or not registry.remember or not row or not row["record"]
                or hashlib.sha256(row["record"]).digest() != revision):
            raise Problem("Enrollment changed")
        return owner, row["record"]


def check_phone(registry, identifier, revision):
    """Check linked approval and expiry without decrypting credentials."""
    _phone_record(registry, identifier, revision)


def phone_credentials(registry, identifier, revision):
    owner, record = _phone_record(registry, identifier, revision)
    return json.loads(unseal(record, "login:", owner))[:2]


def _verify(registry, token, code, *, telephone_id):
    with registry.transaction() as db:
        now = int(time.time())
        if telephone_id is not None:
            owner = _phone_owner(db, telephone_id)
        else:
            if registry.lookup(db, token)["status"] != "approved":
                raise Problem("Enroll this approved browser first.")
            owner = access.digest(token)
        row = db.execute("SELECT * FROM enrollments WHERE owner=?", (owner,)).fetchone()
        if not registry.remember or not row or not row["record"]:
            raise Problem("Enroll this approved browser first.")
        if row["lock_until"] > now:
            raise Problem("Auto login temporarily locked. Try again in five minutes.")
        seed = json.loads(unseal(row["record"], "login:", owner))[2]
        totp = TOTP(base64.b32decode(seed), 6, hashes.SHA1(), 30)
        step = now // 30
        for counter in (step, step - 1):
            if (counter > row["last_step"] and re.fullmatch("[0-9]{6}", code)
                    and hmac.compare_digest(code.encode(), totp.generate(counter * 30))):
                db.execute("UPDATE enrollments SET last_step=?,failures=0,lock_until=0 WHERE owner=?",
                           (counter, owner))
                return hashlib.sha256(row["record"]).digest()
        count = row["failures"] + 1
        db.execute("UPDATE enrollments SET failures=?,lock_until=? WHERE owner=?",
                   (count % 5, now + 300 if count >= 5 else 0, owner))
    # Raise outside transaction so failure counters commit.
    raise Problem("Code invalid or used. Wait for a new code and retry.")


def current_revision(registry, token):
    """Check a live session without decrypting credentials or reusing an OTP."""
    with registry.transaction() as db:
        row = db.execute("SELECT record FROM enrollments WHERE owner=?", (access.digest(token),)).fetchone()
        if row and row["record"]:
            return hashlib.sha256(row["record"]).digest()
    return None


def credentials(registry, token, revision):
    owner = access.digest(token)
    with registry.transaction() as db:
        row = db.execute("SELECT record FROM enrollments WHERE owner=?", (owner,)).fetchone()
        if (not registry.remember or registry.lookup(db, token)["status"] != "approved"
                or not row or not row["record"] or hashlib.sha256(row["record"]).digest() != revision):
            raise Problem("Enrollment changed")
        return json.loads(unseal(row["record"], "login:", owner))[:2]

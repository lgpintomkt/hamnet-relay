"""Opt-in, single-browser QSO One backups. No password or token parsing."""
import asyncio
import hashlib
import hmac
import os
import re
import zlib

import android
from android import Problem, PKG

LIMIT = 25 * 1024 * 1024
TRANSPORT = "com.android.localtransport/.LocalTransport"
# Android's debug LocalTransport full-backup archive. Never handle app-private
# files, key stores, other packages or archives supplied by the browser.
ARCHIVE = "/data/user/0/com.android.localtransport/files/1/_full/" + PKG


def approved(db, registry, token):
    if not registry.remember or registry.lookup(db, token)["status"] != "approved":
        raise Problem("Browser approval expired. Request access again.")


def status(registry, token, *, delete=False):
    import access
    with registry.transaction() as db:
        approved(db, registry, token)
        key = (access.digest(token),)
        if delete:
            db.execute("DELETE FROM profiles WHERE owner=?", key)
        return bool(db.execute("SELECT 1 FROM profiles WHERE owner=?", key).fetchone())


def cipher(token):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    # The 256-bit random approval cookie never goes into the database.
    return AESGCM(hmac.digest(token.encode(), b"Relay QSO backup v1", "sha256"))


def save(registry, token, raw):
    import access
    if not 0 < len(raw) <= LIMIT:
        raise Problem("Empty or oversized Android backup.")
    owner = access.digest(token)
    nonce = os.urandom(12)
    sealed = nonce + cipher(token).encrypt(nonce, zlib.compress(raw, 1), owner.encode())
    with registry.transaction() as db:
        approved(db, registry, token)
        db.execute("INSERT OR REPLACE INTO profiles VALUES (?,?)", (owner, sealed))


def load(registry, token):
    import access
    owner = access.digest(token)
    with registry.transaction() as db:
        approved(db, registry, token)
        row = db.execute("SELECT sealed FROM profiles WHERE owner=?", (owner,)).fetchone()
    if not row:
        return None
    sealed = row[0]
    try:
        packed = cipher(token).decrypt(sealed[:12], sealed[12:], owner.encode())
        decoder = zlib.decompressobj()
        raw = decoder.decompress(packed, LIMIT + 1)
        if decoder.eof and 0 < len(raw) <= LIMIT:
            return raw
    except Exception:
        pass
    raise Problem("Saved profile unreadable. Connect unchecked or delete it.")


async def local():
    lines = (await android.shell("bmgr list transports")).splitlines()
    if [line.strip() for line in lines if line.strip()] != ["* " + TRANSPORT]:
        raise Problem("Profiles require Android LocalTransport only.")
    if "currently disabled" not in await android.shell("bmgr enabled"):
        raise Problem("Use a fresh guest with backup disabled.")


async def backup(package):
    result = await android.shell("bmgr backupnow " + package, 90)
    if f"Package {package} with result: Success" not in result:
        raise Problem("Android did not confirm the requested local backup.")


class TransferUnavailable(Problem):
    """The clean guest failed preflight before any profile was applied."""


async def check_transport():
    await local()
    # Do not let an operator sign in expecting persistence on an unsupported image.
    directory = ARCHIVE.rsplit("/", 1)[0]
    try:
        await android.shell("bmgr enable true")
        await backup("@pm@")
        result = await android.shell(f"test -r {directory} && test -w {directory} && "
                                     f"test -x {directory} && echo READY")
        if result != "READY":
            raise TransferUnavailable("Android backup transfer unavailable on this guest. "
                          "Uncheck Save login info to continue without saving.")
    finally:
        await android.shell("bmgr enable false")


async def transfer(raw=None):
    """Use only the system's opaque full backup on a station-owned debug guest."""
    await local()
    try:
        await android.shell("bmgr enable true")
        if raw is not None:
            # Fresh package metadata must come from this clean installation.
            await backup("@pm@")
        await android.shell("input keyevent KEYCODE_HOME")
        # Also creates a correctly labelled local archive on the restore guest.
        await backup(PKG)
        return await archive(raw)
    finally:
        await android.shell("bmgr enable false")


async def archive(raw):
    # Fail closed on images without access to the LocalTransport test archive.
    size = await android.shell("stat -c %s " + ARCHIVE)
    if not size.isdecimal() or not 0 < int(size) <= LIMIT:
        raise Problem("Guest cannot access its Android test backup. No profile changed.")
    if raw is None:
        data = await android._adb("exec:cat " + ARCHIVE, 60, limit=LIMIT)
        if len(data) != int(size):
            raise Problem("Incomplete Android backup.")
    else:
        data = raw
        await android._adb(f"exec:head -c {len(data)} > {ARCHIVE}", 60, payload=data)
    digest = await android.shell("sha256sum " + ARCHIVE, 30)
    if not digest.startswith(hashlib.sha256(data).hexdigest() + " "):
        raise Problem("Android backup integrity check failed.")
    if raw is None:
        return data
    result = await android.shell("bmgr restore 1 " + PKG, 90)
    if PKG not in result or not re.search(r"restoreFinished:\s*0\b", result):
        raise Problem("Android did not confirm restore. Saved profile unchanged.")


async def restore(registry, token):
    await check_transport()
    raw = await asyncio.to_thread(load, registry, token)
    if raw is not None:
        await transfer(raw)
    # Check again after a potentially slow restore and before opening the display.
    status(registry, token)


async def capture(registry, token):
    status(registry, token)
    raw = await transfer()
    await asyncio.to_thread(save, registry, token, raw)

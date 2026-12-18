"""Opt-in, single-browser QSO One backups and separately encrypted sign-in records."""
import asyncio
import hmac
import shutil
from pathlib import Path
import os
import zlib

import access

from android import Problem

LIMIT = 4096  # encrypted manifest, not the disk content
CHUNK = 1024 * 1024
MAX = 1024 * CHUNK


def approved(db, registry, token):
    if not registry.remember or registry.lookup(db, token)["status"] != "approved":
        raise Problem("Browser approval expired. Request access again.")


def status(registry, token, *, delete=False):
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
    if not 0 < len(raw) <= LIMIT:
        raise Problem("Empty or oversized Android backup.")
    owner = access.digest(token)
    nonce = os.urandom(12)
    sealed = nonce + cipher(token).encrypt(nonce, zlib.compress(raw, 1), owner.encode())
    with registry.transaction() as db:
        approved(db, registry, token)
        db.execute("INSERT INTO profiles VALUES (?,?) ON CONFLICT(owner) DO UPDATE SET sealed=excluded.sealed", (owner, sealed))


def load(registry, token):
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


def block_key(token, generation):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    return AESGCM(hmac.digest(token.encode(), b"Relay disk v1" + generation, "sha256"))


def block(registry, token, generation, index, data=None):
    owner = access.digest(token)
    nonce = index.to_bytes(12, "big")
    key = block_key(token, generation)
    with registry.transaction() as db:
        approved(db, registry, token)
        args = (owner, generation, index)
        if data is not None:
            db.execute("INSERT INTO overlay_blocks VALUES (?,?,?,?)",
                       (*args, key.encrypt(nonce, data, owner.encode())))
            return
        row = db.execute("SELECT data FROM overlay_blocks WHERE owner=? AND generation=? AND part=?", args).fetchone()
    if row is None:
        raise Problem("Profile incomplete. Previous disk kept.")
    return key.decrypt(nonce, row[0], owner.encode())


def prune(registry, token, generation, *, failed=False):
    with registry.transaction() as db:
        owner = access.digest(token)
        if failed:
            db.execute("DELETE FROM overlay_blocks WHERE owner=? AND generation=?", (owner, generation))
        else:
            db.execute("DELETE FROM overlay_blocks WHERE owner=? AND generation!=?", (owner, generation))


async def begin(registry, token, reader, writer):
    fingerprint = await reader.readexactly(32)
    manifest = await asyncio.to_thread(load, registry, token)
    if manifest is None:
        await asyncio.to_thread(prune, registry, token, b"")
        writer.write(b"N")
        await writer.drain()
        return fingerprint
    if len(manifest) != 72 or manifest[:32] != fingerprint:
        raise Problem("Profile image or APK changed. Your saved disk was kept.")
    generation = manifest[32:64]
    count = int.from_bytes(manifest[64:], "big")
    if not 1 <= count <= MAX // CHUNK:
        raise Problem("Invalid disk manifest.")
    await asyncio.to_thread(prune, registry, token, generation)
    writer.write(b"R")
    for index in range(count):
        data = await asyncio.to_thread(block, registry, token, generation, index)
        writer.write(len(data).to_bytes(4, "big") + data)
        await writer.drain()
    writer.write(bytes(4))
    await writer.drain()
    return fingerprint


async def finish(registry, token, fingerprint, reader, writer):
    # Keep a working margin for SQLite journals, cleanup and other services.
    if shutil.disk_usage(Path(registry.database).parent).free < MAX * 3:
        raise Problem("Insufficient station storage.")
    generation = os.urandom(32)
    writer.write(b"S")
    await writer.drain()
    count = 0
    try:
        while True:
            size = int.from_bytes(await reader.readexactly(4), "big")
            if not size:
                break
            if size > CHUNK or count >= MAX // CHUNK:
                raise Problem("Disk exceeds profile quota.")
            data = await reader.readexactly(size)
            await asyncio.to_thread(block, registry, token, generation, count, data)
            count += 1
        if not count:
            raise Problem("Empty disk archive.")
        # One small atomic manifest update makes the new generation visible.
        save(registry, token, fingerprint + generation + count.to_bytes(8, "big"))
    except BaseException:
        await asyncio.to_thread(prune, registry, token, generation, failed=True)
        raise
    await asyncio.to_thread(prune, registry, token, generation)


def login(registry, token, action, data=None):
    """Only Android sign-in consumes decrypted records. Never serialize them to HTTP."""
    import json
    import re
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    owner = access.digest(token)
    with registry.transaction() as db:
        approved(db, registry, token)
        if action == "delete":
            db.execute("DELETE FROM qso_login WHERE owner=?", (owner,))
            return
        if action == "status":
            return bool(db.execute("SELECT 1 FROM qso_login WHERE owner=?", (owner,)).fetchone())
        box = AESGCM(hmac.digest(token.encode(), b"Relay QSO login v1", "sha256"))
        if action == "save":
            if not isinstance(data, dict):
                raise ValueError()
            email, password = data.get("email"), data.get("password")
            if (not all(isinstance(s, str) and re.fullmatch(r"[ -~]{1,128}", s)
                        and s.count("%s") < 8 for s in (email, password))
                    or not re.fullmatch(r"[^ @]+@[^ @]+", email)):
                raise ValueError()
            nonce = os.urandom(12)
            raw = json.dumps([email, password]).encode()
            sealed = nonce + box.encrypt(nonce, raw, owner.encode())
            db.execute("INSERT OR REPLACE INTO qso_login VALUES (?,?)", (owner, sealed))
            return
        if action != "read":
            raise ValueError()
        row = db.execute("SELECT sealed FROM qso_login WHERE owner=?", (owner,)).fetchone()
        if row:
            sealed = row[0]
            try:
                return json.loads(box.decrypt(sealed[:12], sealed[12:], owner.encode()))
            except (ValueError, InvalidTag):
                pass
        raise Problem("Saved sign-in unavailable.")

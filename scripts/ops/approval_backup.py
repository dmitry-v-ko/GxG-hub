#!/usr/bin/env python3
"""Backup and restore of the Approval Service database (OPS-03, OPS-04, RET-04).
Runbook: docs/runbooks/approval-backup.md

    GXG_BACKUP_PUBLIC_KEY=... approval_backup.py backup --dir DIR      # pg_dump -Fc, encrypted, then prune
    GXG_BACKUP_KEY=... approval_backup.py restore --file F --target DB  # into an EMPTY database, then RET-01 purge
    approval_backup.py prune --dir DIR                               # delete backups older than 35 days
    approval_backup.py check --dir DIR                               # exit 1 if one is older than 35 days (AC-M14-02)

The database is reached through the libpq environment (PGHOST, PGUSER, PGDATABASE, PGPASSWORD, ...): nothing secret
goes into argv. The dump never touches the disk unencrypted (pipe: pg_dump | AES-256-GCM | file). The backup side
holds only the X25519 public key (GXG_BACKUP_PUBLIC_KEY): each file gets its own AES key from an ephemeral X25519
exchange, so a compromised backup host cannot read the backups. The private key (GXG_BACKUP_KEY, 32 bytes base64url)
is kept apart and needed only to restore. Files of the older format (GXGBK1, one symmetric key) open with
GXG_BACKUP_LEGACY_KEY.
Backup age is the UTC time in the file name, not the mtime: a copied or synced file keeps its age.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import os
import re
import struct
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import IO

import httpx
import psycopg
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from gxg_approval.sweeper import purge_once

KEEP_DAYS = 35  # RET-04
CHUNK = 16 * 1024 * 1024
MAGIC = b"GXGBK2\n"  # + the 32-byte ephemeral X25519 public key
LEGACY_MAGIC = b"GXGBK1\n"  # symmetric key; shortcut: kept until the last such backup is pruned (2027-01-04), then drop
NAME = re.compile(r"^gxg-approval-(\d{8}T\d{6}Z)\.dump\.enc$")
STAMP = "%Y%m%dT%H%M%SZ"


class BackupError(Exception):
    pass


def key_from_env(name: str = "GXG_BACKUP_KEY") -> bytes:
    raw = os.environ.get(name, "")
    try:
        key = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
    except ValueError:
        key = b""
    if len(key) != 32:
        raise BackupError(f"{name} must be 32 bytes, base64url")
    return key


def restore_key(file: Path) -> bytes:
    """The key that opens this file: the X25519 private key, or the legacy symmetric key for a GXGBK1 file."""
    with file.open("rb") as f:
        legacy = f.read(len(MAGIC)) == LEGACY_MAGIC
    return key_from_env("GXG_BACKUP_LEGACY_KEY" if legacy else "GXG_BACKUP_KEY")


def _file_key(shared: bytes, ephemeral: bytes, recipient: bytes) -> bytes:
    return HKDF(hashes.SHA256(), 32, None, MAGIC + ephemeral + recipient).derive(shared)


def _aad(index: int, last: bool) -> bytes:
    return struct.pack(">QB", index, last)  # a dropped, reordered or truncated chunk fails to authenticate


def encrypt(src: IO[bytes], dst: IO[bytes], public_key: bytes) -> None:
    """To the X25519 public key: only the holder of the private key can open the file."""
    recipient = X25519PublicKey.from_public_bytes(public_key)
    eph = X25519PrivateKey.generate()
    eph_pub = eph.public_key().public_bytes_raw()
    aead, index = AESGCM(_file_key(eph.exchange(recipient), eph_pub, public_key)), 0
    dst.write(MAGIC + eph_pub)
    block = src.read(CHUNK)
    while True:
        following = src.read(CHUNK)
        last = not following
        nonce = os.urandom(12)
        ct = aead.encrypt(nonce, block, _aad(index, last))
        dst.write(struct.pack(">I", len(ct)) + nonce + ct)
        if last:
            return
        block, index = following, index + 1


def decrypt(src: IO[bytes], dst: IO[bytes], key: bytes) -> None:
    """`key`: the X25519 private key, or the legacy symmetric key for a GXGBK1 file."""
    magic = src.read(len(MAGIC))
    if magic == MAGIC:
        eph_pub = src.read(32)
        if len(eph_pub) != 32:
            raise BackupError("backup is truncated")
        private = X25519PrivateKey.from_private_bytes(key)
        try:
            shared = private.exchange(X25519PublicKey.from_public_bytes(eph_pub))
        except ValueError:
            raise BackupError("backup is damaged, truncated or the key is wrong") from None
        key = _file_key(shared, eph_pub, private.public_key().public_bytes_raw())
    elif magic != LEGACY_MAGIC:
        raise BackupError("not a GxG backup")
    aead, index = AESGCM(key), 0
    head = src.read(4)
    while head:
        if len(head) != 4:
            raise BackupError("backup is truncated")
        (size,) = struct.unpack(">I", head)
        nonce, ct = src.read(12), src.read(size)
        head = src.read(4)
        try:
            dst.write(aead.decrypt(nonce, ct, _aad(index, not head)))
        except InvalidTag:
            raise BackupError("backup is damaged, truncated or the key is wrong") from None
        index += 1
    if index == 0:
        raise BackupError("backup is truncated")


def backups(directory: Path) -> list[tuple[datetime, Path]]:
    found = [(m, p) for p in directory.iterdir() if (m := NAME.match(p.name))]
    return sorted((datetime.strptime(m.group(1), STAMP).replace(tzinfo=UTC), p) for m, p in found)


def stale(directory: Path, now: datetime) -> list[Path]:
    return [p for at, p in backups(directory) if now - at > timedelta(days=KEEP_DAYS)]


def prune(directory: Path, now: datetime) -> list[Path]:
    old = stale(directory, now)
    for p in old:
        p.unlink()
    return old


def backup(directory: Path, public_key: bytes, now: datetime) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    final = directory / f"gxg-approval-{now.strftime(STAMP)}.dump.enc"
    tmp = final.with_suffix(".part")
    dump = subprocess.Popen(["pg_dump", "--format=custom", "--no-password"], stdout=subprocess.PIPE)  # noqa: S607
    if dump.stdout is None:
        raise BackupError("pg_dump has no output")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "wb") as out:
            encrypt(dump.stdout, out, public_key)
        if dump.wait() != 0:
            raise BackupError("pg_dump failed")
        tmp.rename(final)  # a half-written file never looks like a backup
    finally:
        dump.kill()
        tmp.unlink(missing_ok=True)
    return final


def restore(file: Path, target: str, key: bytes, retention_days: int) -> dict[str, int]:
    """Into an empty database `target` (created by the owner, roles of approval/deploy/roles.sql present), then the
    RET-01 purge, so that a backup older than the retention window does not bring purged payload back."""
    with psycopg.connect(dbname=target, autocommit=True) as conn:
        if conn.execute("SELECT to_regclass('public.intents')").fetchone() != (None,):
            raise BackupError(f"database {target} is not empty: restore only onto a clean stand")
    cmd = ["pg_restore", "--no-owner", "--role=gxg_owner", "--exit-on-error", "--no-password", f"--dbname={target}"]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)  # noqa: S603
    if proc.stdin is None:
        raise BackupError("pg_restore has no input")
    try:
        with file.open("rb") as src:
            decrypt(src, proc.stdin, key)
    except BrokenPipeError:
        pass  # pg_restore stopped early: its exit code below says why
    except BackupError:
        proc.kill()  # a damaged backup: no orphan pg_restore; the half-restored database must be dropped and recreated
        proc.wait()
        raise
    finally:
        proc.stdin.close()
    if proc.wait() != 0:
        raise BackupError("pg_restore failed")
    with psycopg.connect(dbname=target, autocommit=True) as conn:
        purged = purge_once(conn, retention_days)
        rows = conn.execute("SELECT status, count(*) FROM intents GROUP BY status").fetchall()
    return {"purged": purged, **{str(s): int(n) for s, n in rows}}


def offsite(path: Path, url: str, bucket: str, key: str, client: httpx.Client | None = None) -> list[str]:
    """A copy outside Railway (go-live GL-1): Supabase Storage, a bucket the publishable key may only add backups to
    and see or delete only once they are older than 35 days (RET-04, storage RLS). The file is already encrypted to
    the X25519 public key, so the bucket holds nothing readable. Returns the names of the expired copies it deleted."""
    if not url.startswith("https://") or not bucket or not key:
        raise BackupError("offsite: GXG_BACKUP_OFFSITE_URL (https), _BUCKET and _KEY are needed")
    http = client or httpx.Client(base_url=f"{url.rstrip('/')}/storage/v1/object", headers={"apikey": key}, timeout=120)
    data = path.read_bytes()  # shortcut: one request up to the bucket's 50 MB limit; resumable upload when dumps grow
    r = http.post(f"/{bucket}/{path.name}", content=data, headers={"Content-Type": "application/octet-stream"})
    if r.status_code != 200:
        raise BackupError(f"offsite upload failed: HTTP {r.status_code}")
    print(f"offsite: {path.name} md5={hashlib.md5(data, usedforsecurity=False).hexdigest()}")  # = the storage eTag
    r = http.post(f"/list/{bucket}", json={"prefix": "", "limit": 1000})
    if r.status_code != 200:
        raise BackupError(f"offsite list failed: HTTP {r.status_code}")
    expired = [o["name"] for o in r.json() if NAME.match(str(o.get("name", "")))]  # RLS lists only the expired ones
    if expired:
        r = http.request("DELETE", f"/{bucket}", json={"prefixes": expired})
        if r.status_code != 200:
            raise BackupError(f"offsite prune failed: HTTP {r.status_code}")
    return expired


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("backup", "prune", "check"):
        sub.add_parser(name).add_argument("--dir", type=Path, required=True)
    rs = sub.add_parser("restore")
    rs.add_argument("--file", type=Path, required=True)
    rs.add_argument("--target", required=True, help="name of the empty database")
    rs.add_argument("--retention-days", type=int, default=int(os.environ.get("GXG_RETENTION_DAYS", "30")))
    args = ap.parse_args(argv)
    now = datetime.now(UTC)
    try:
        if args.cmd == "backup":
            path = backup(args.dir, key_from_env("GXG_BACKUP_PUBLIC_KEY"), now)
            print(f"backup: {path.name}")
            for p in prune(args.dir, now):
                print(f"pruned: {p.name}")
            if os.environ.get("GXG_BACKUP_OFFSITE_URL"):
                env = os.environ
                for name in offsite(path, env["GXG_BACKUP_OFFSITE_URL"], env.get("GXG_BACKUP_OFFSITE_BUCKET", ""),
                                    env.get("GXG_BACKUP_OFFSITE_KEY", "")):  # fmt: skip
                    print(f"offsite pruned: {name}")
        elif args.cmd == "prune":
            for p in prune(args.dir, now):
                print(f"pruned: {p.name}")
        elif args.cmd == "check":
            old = stale(args.dir, now)
            for p in old:
                print(f"FAIL older than {KEEP_DAYS} days: {p.name}", file=sys.stderr)
            print(f"{'FAIL' if old else 'PASS'}: {len(backups(args.dir)) - len(old)} backups within {KEEP_DAYS} days")
            return 1 if old else 0
        else:
            summary = restore(args.file, args.target, restore_key(args.file), args.retention_days)
            print("restored: " + ", ".join(f"{k}={v}" for k, v in sorted(summary.items())))
    except BackupError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

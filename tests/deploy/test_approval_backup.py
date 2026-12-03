"""AC-M14-01/02 (OPS-03/04, RET-04), the part without a database: encryption of the dump and the 35-day rule."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import struct
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from scripts.ops import approval_backup as ab

KEY = bytes(range(32))  # X25519 private key
PUB = X25519PrivateKey.from_private_bytes(KEY).public_key().public_bytes_raw()
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def seal(data: bytes) -> bytes:
    out = io.BytesIO()
    ab.encrypt(io.BytesIO(data), out, PUB)
    return out.getvalue()


def open_(blob: bytes, key: bytes = KEY) -> bytes:
    out = io.BytesIO()
    ab.decrypt(io.BytesIO(blob), out, key)
    return out.getvalue()


def test_roundtrip_over_several_chunks_and_nothing_readable_in_the_file(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ab, "CHUNK", 64)
    data = b"payload-MARKER-" * 40  # 600 bytes: ten chunks
    blob = seal(data)
    assert open_(blob) == data and b"MARKER" not in blob


def test_damage_truncation_reordering_and_a_wrong_key_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ab, "CHUNK", 64)
    blob = seal(bytes(300))
    size = 4 + 12 + 64 + 16  # length, nonce, a full chunk, tag
    head = len(ab.MAGIC) + 32  # magic and the ephemeral public key
    chunks = [blob[head + i * size : head + (i + 1) * size] for i in range(5)]
    for bad in (
        blob[:-size],  # the last chunks cut off
        blob[:head] + b"".join([chunks[1], chunks[0], *chunks[2:]]),  # reordered
        blob[:-1] + bytes([blob[-1] ^ 1]),  # flipped bit
        b"nope" + blob,
        blob[: len(ab.MAGIC) + 5],  # cut inside the ephemeral key
    ):
        with pytest.raises(ab.BackupError):
            open_(bad)
    with pytest.raises(ab.BackupError):
        open_(blob, bytes(32))


def test_the_public_key_alone_cannot_open_a_backup_and_each_file_has_its_own_key() -> None:
    a, b = seal(b"same"), seal(b"same")
    assert a != b and open_(a) == open_(b) == b"same"
    with pytest.raises(ab.BackupError):
        open_(a, PUB)  # what a compromised backup host holds
    other = X25519PrivateKey.generate().private_bytes_raw()
    with pytest.raises(ab.BackupError):
        open_(a, other)


def test_a_legacy_symmetric_backup_still_opens_with_the_legacy_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    legacy = bytes(range(32, 64))
    nonce = bytes(12)
    blob = (
        ab.LEGACY_MAGIC + struct.pack(">I", 4 + 16) + nonce + AESGCM(legacy).encrypt(nonce, b"old!", ab._aad(0, True))
    )
    assert open_(blob, legacy) == b"old!"
    (old := tmp_path / "old.enc").write_bytes(blob)
    (new := tmp_path / "new.enc").write_bytes(seal(b"new"))
    monkeypatch.setenv("GXG_BACKUP_LEGACY_KEY", base64.urlsafe_b64encode(legacy).decode())
    monkeypatch.setenv("GXG_BACKUP_KEY", base64.urlsafe_b64encode(KEY).decode())
    assert ab.restore_key(old) == legacy and ab.restore_key(new) == KEY


def test_key_must_be_32_bytes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GXG_BACKUP_KEY", base64.urlsafe_b64encode(b"short").decode())
    with pytest.raises(ab.BackupError):
        ab.key_from_env()
    monkeypatch.setenv("GXG_BACKUP_KEY", base64.urlsafe_b64encode(KEY).decode())
    assert ab.key_from_env() == KEY


def name(at: datetime) -> str:
    return f"gxg-approval-{at.strftime(ab.STAMP)}.dump.enc"


def test_prune_goes_by_the_name_not_the_mtime_and_spares_other_files(tmp_path: Path) -> None:
    old, edge, fresh = (NOW - timedelta(days=d) for d in (36, 35, 1))
    for at in (old, edge, fresh):
        (tmp_path / name(at)).write_bytes(b"x")
    (tmp_path / "notes.txt").write_text("keep")
    (tmp_path / name(old)).touch()  # a fresh mtime does not make an old backup young
    assert [p.name for p in ab.prune(tmp_path, NOW)] == [name(old)]
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted([name(edge), name(fresh), "notes.txt"])


def test_check_fails_on_an_old_backup_and_passes_without(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / name(datetime.now(UTC) - timedelta(days=2))).write_bytes(b"x")
    assert ab.main(["check", "--dir", str(tmp_path)]) == 0
    (tmp_path / name(datetime.now(UTC) - timedelta(days=40))).write_bytes(b"x")
    assert ab.main(["check", "--dir", str(tmp_path)]) == 1
    assert "FAIL older than 35 days" in capsys.readouterr().err


def fake_storage(listed: list[dict[str, str]], upload_status: int = 200) -> tuple[httpx.Client, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handle(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        if req.method == "POST" and "/list/" in req.url.path:
            return httpx.Response(200, json=listed)
        if req.method == "POST":
            return httpx.Response(upload_status, json={"Key": "x"})
        return httpx.Response(200, json=[])

    base = "https://p.supabase.co/storage/v1/object"
    return httpx.Client(base_url=base, headers={"apikey": "pk"}, transport=httpx.MockTransport(handle)), seen


def test_offsite_uploads_the_encrypted_file_and_deletes_only_expired_copies(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    dump = tmp_path / name(NOW)
    dump.write_bytes(seal(b"dump"))
    old = name(NOW - timedelta(days=40))
    client, seen = fake_storage([{"name": old}, {"name": "junk.txt"}])
    assert ab.offsite(dump, "https://p.supabase.co", "gxg-approval-backups", "pk", client) == [old]
    upload, listing, delete = seen
    assert (
        upload.url.path == f"/storage/v1/object/gxg-approval-backups/{dump.name}"
        and upload.content == dump.read_bytes()
    )
    assert upload.headers["apikey"] == "pk" and upload.headers["content-type"] == "application/octet-stream"
    assert listing.url.path == "/storage/v1/object/list/gxg-approval-backups"
    assert delete.method == "DELETE" and json.loads(delete.content) == {"prefixes": [old]}  # never junk, never fresh
    assert hashlib.md5(dump.read_bytes(), usedforsecurity=False).hexdigest() in capsys.readouterr().out


def test_offsite_failure_fails_the_backup_run(tmp_path: Path) -> None:
    dump = tmp_path / name(NOW)
    dump.write_bytes(b"x")
    client, seen = fake_storage([], upload_status=400)
    with pytest.raises(ab.BackupError, match="offsite upload failed: HTTP 400"):
        ab.offsite(dump, "https://p.supabase.co", "b", "pk", client)
    assert len(seen) == 1  # nothing is listed or deleted after a failed upload
    for url, bucket, key in (("http://p.supabase.co", "b", "k"), ("https://p", "", "k"), ("https://p", "b", "")):
        with pytest.raises(ab.BackupError, match="offsite:"):
            ab.offsite(dump, url, bucket, key, client)

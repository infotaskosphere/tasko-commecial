"""The .onx backup container (backend/onx_format.py) and History retention."""
import asyncio
import os
import zipfile

import pytest

from backend import onx_format as onx


def _plain(tmp_path, rows=20000):
    path = tmp_path / "plain.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as z:
        z.writestr("collections/invoices.jsonl", "\n".join(
            '{"id":"inv-%d","client_name":"Client %d","grand_total":{"$numberDouble":"%d.5"}}' % (i, i % 300, i) for i in range(rows)))
    return str(path)


def test_round_trip_is_exact_and_much_smaller(tmp_path):
    plain = _plain(tmp_path)
    out = str(tmp_path / "b.onx")
    info = onx.write_onx(plain, out, "Backup#Pass1")
    assert info["file_bytes"] * 5 < info["plain_bytes"]
    assert onx.is_onx(out) and not zipfile.is_zipfile(out)
    back = onx.read_onx(out, "Backup#Pass1")
    try:
        assert open(back, "rb").read() == open(plain, "rb").read()
    finally:
        os.unlink(back)


@pytest.mark.parametrize("damage", ["password", "header", "body", "truncated"])
def test_wrong_password_or_damage_is_rejected(tmp_path, damage):
    out = str(tmp_path / "b.onx")
    onx.write_onx(_plain(tmp_path, 2000), out, "Backup#Pass1")
    data = open(out, "rb").read()
    if damage == "header":
        data = data.replace(b'"level":12', b'"level":11')
    elif damage == "body":
        data = data[:400] + bytes([data[400] ^ 1]) + data[401:]
    elif damage == "truncated":
        data = data[:-40]
    open(out, "wb").write(data)
    with pytest.raises(onx.OnxError):
        onx.read_onx(out, "WrongPass#1" if damage == "password" else "Backup#Pass1")


def test_history_keeps_only_the_newest_backups(monkeypatch):
    mongomock_motor = pytest.importorskip("mongomock_motor")
    from datetime import datetime, timedelta, timezone
    from bson import ObjectId
    from backend import backup_restore as br

    deleted = []

    class Bucket:
        async def delete(self, fid):
            deleted.append(fid)

    monkeypatch.setattr(br, "_backup_gridfs", lambda raw: Bucket())
    monkeypatch.setattr(br, "BACKUP_HISTORY_KEEP", 5)
    raw = mongomock_motor.AsyncMongoMockClient()["prune"]

    async def go():
        now = datetime.now(timezone.utc)
        rows = [{"_id": ObjectId(), "company_id": "co", "artifact_file_id": ObjectId(), "created_at": now - timedelta(days=i)} for i in range(8)]
        await raw[br.BACKUP_HISTORY_COLLECTION].insert_many(rows + [{"_id": ObjectId(), "company_id": "other", "artifact_file_id": ObjectId(), "created_at": now}])
        removed = await br._prune_backup_history(raw, {"company_id": "co"})
        kept = await raw[br.BACKUP_HISTORY_COLLECTION].find({"company_id": "co"}).to_list(20)
        assert removed == 3 and len(kept) == 5
        assert {r["_id"] for r in kept} == {r["_id"] for r in rows[:5]}  # newest five
        assert set(deleted) == {r["artifact_file_id"] for r in rows[5:]}
        assert await raw[br.BACKUP_HISTORY_COLLECTION].count_documents({"company_id": "other"}) == 1
    asyncio.new_event_loop().run_until_complete(go())

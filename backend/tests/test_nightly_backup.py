"""The nightly backup: everything of the firm is in it, and it restores into an empty database."""
import asyncio
import json
import types
import zipfile

import pytest
from bson import Binary, ObjectId

import backend.server  # noqa: F401  (composes the full app)
from backend import backup_restore as br
from backend import desktop_backup as dbk
from backend.models import User

FIRM = "company-main"
SECOND = "company-second"
STRANGER = "company-stranger"
PASSWORD = "a long backup password"


def _admin():
    return User(id="boss", email="boss@example.test", role="admin", full_name="Boss", company_id=FIRM)


@pytest.fixture
def databases(monkeypatch):
    mongomock_motor = pytest.importorskip("mongomock_motor")
    state = {"client": mongomock_motor.AsyncMongoMockClient()}
    monkeypatch.setattr(br, "_raw_db", lambda: state["client"][br.DB_NAME])
    monkeypatch.setattr(br, "_central_db", lambda: state["client"][br.DB_NAME])
    monkeypatch.setattr(br, "_own_database", lambda: True)

    async def companies(user, company_id):
        return [FIRM, SECOND]

    monkeypatch.setattr(br, "_tenant_company_ids", companies)

    def new_client():
        state["client"] = mongomock_motor.AsyncMongoMockClient()
        return state["client"][br.DB_NAME]

    return state["client"][br.DB_NAME], new_client


async def _seed(raw):
    await raw.companies.insert_one({"id": FIRM, "name": "Main Co"})
    await raw.companies.insert_one({"id": SECOND, "name": "Second Co"})
    await raw.users.insert_one({"id": "boss", "email": "boss@example.test", "role": "admin", "company_id": FIRM, "password": "live"})
    await raw.clients.insert_one({"id": "c1", "company_id": FIRM, "company_name": "Alpha Traders"})
    await raw.invoices.insert_one({"id": "i2", "company_id": SECOND, "grand_total": 500})
    await raw.attendance.insert_one({"id": "old-punch", "user_id": "someone-gone", "date": "2025-01-01"})   # no company
    for n, (owner, name) in enumerate([(FIRM, "photo.jpg"), (STRANGER, "not-ours.jpg")]):
        fid = ObjectId()
        data = bytes([n]) * 700_000                       # more than one chunk
        for part, start in enumerate(range(0, len(data), 255 * 1024)):
            await raw["app_files.chunks"].insert_one({"files_id": fid, "n": part, "data": Binary(data[start:start + 255 * 1024])})
        await raw["app_files.files"].insert_one({"_id": fid, "filename": name, "length": len(data), "chunkSize": 255 * 1024,
                                                 "metadata": {"company_id": owner, "kind": "wa_media"}})


async def _make(raw):
    path, manifest = await br._build_archive(_admin(), PASSWORD, None)
    return path, manifest


async def _restore(path):
    zip_path = br._decrypt(path, PASSWORD)
    manifest, entries = await br._read_archive(zip_path)
    allowed, skipped = br._split_restorable(entries)
    return await br._restore(manifest, allowed, _admin(), zip_path), manifest, zip_path


def test_backup_has_every_record_and_file_and_restores_into_an_empty_database(databases):
    raw, new_client = databases

    async def run():
        await _seed(raw)
        path, manifest = await _make(raw)
        assert manifest["stored_files"] == {"files": 1, "bytes": 700_000}
        empty = new_client()
        await empty.users.insert_one({"id": "boss", "email": "boss@example.test", "role": "admin", "company_id": FIRM, "password": "live"})
        await empty.companies.insert_one({"id": FIRM, "name": "Main Co"})
        result, _, _ = await _restore(path)
        assert result["restored_files"] == 1
        assert (await empty.clients.find_one({"id": "c1"}))["company_name"] == "Alpha Traders"
        assert (await empty.invoices.find_one({"id": "i2"}))["company_id"] == SECOND
        assert await empty.attendance.find_one({"id": "old-punch"}) is not None
        stored = await empty["app_files.files"].find({}).to_list(10)
        assert [f["filename"] for f in stored] == ["photo.jpg"]
        chunks = await empty["app_files.chunks"].find({"files_id": stored[0]["_id"]}).sort("n", 1).to_list(10)
        assert b"".join(bytes(c["data"]) for c in chunks) == bytes([0]) * 700_000
        # restoring again adds nothing and damages nothing
        again, _, _ = await _restore(path)
        assert again["restored_files"] == 0
        assert await empty["app_files.files"].count_documents({}) == 1
        assert await empty.clients.count_documents({}) == 1

    asyncio.run(run())


def test_another_firms_records_and_files_are_not_in_it(databases):
    raw, _ = databases

    async def run():
        await _seed(raw)
        await raw.clients.insert_one({"id": "x", "company_id": STRANGER, "company_name": "Someone Else"})
        path, _ = await _make(raw)
        with zipfile.ZipFile(br._decrypt(path, PASSWORD)) as z:
            assert "Someone Else" not in z.read("collections/clients.jsonl").decode()
            assert "not-ours.jpg" not in z.read("files/index.jsonl").decode()

    asyncio.run(run())


def test_the_computer_gets_the_file_and_the_server_keeps_only_a_note(databases, monkeypatch):
    raw, _ = databases
    notes = {}

    class Status:
        async def update_one(self, q, u, upsert=False):
            notes[q["company_id"]] = u["$set"]

        async def find_one(self, q, p=None):
            return notes.get(q["company_id"])

    async def computer(request, user, agent_id):
        return {"agent_id": agent_id, "machine_name": "OFFICE-PC"}

    monkeypatch.setattr(dbk, "_computer", computer)
    monkeypatch.setattr(dbk, "db", types.SimpleNamespace(desktop_backup_status=Status()))

    async def run():
        await _seed(raw)
        started = await dbk.start_backup(None, dbk.StartIn(agent_id="agent-1", password=PASSWORD), _admin())
        job_id = started["job_id"]
        for _ in range(200):
            job = await dbk.backup_job(None, job_id, "agent-1", _admin())
            if job["phase"] != "running":
                break
            await asyncio.sleep(0.05)
        assert job["phase"] == "ready" and job["size"] > 0
        sent = await dbk.backup_file(None, job_id, "agent-1", _admin())
        assert sent.headers["content-encoding"] == "identity"
        path = sent.path
        await dbk.backup_saved(None, job_id, dbk.SavedIn(agent_id="agent-1", file_name="onenexa-backup-x.onx", size=job["size"]), _admin())
        assert not __import__("os").path.exists(path)
        assert notes[FIRM]["machine_name"] == "OFFICE-PC" and notes[FIRM]["files"] == 1
        assert "password" not in json.dumps(notes[FIRM]).lower()

    asyncio.run(run())


def test_only_the_super_admin_computer_may_ask(monkeypatch):
    async def computer(request, user, agent_id):
        return None

    monkeypatch.setattr(dbk, "_computer", computer)
    out = asyncio.run(dbk.start_backup(None, dbk.StartIn(agent_id="agent-1", password=PASSWORD), _admin()))
    assert out == dbk.NOT_SUPER_ADMIN

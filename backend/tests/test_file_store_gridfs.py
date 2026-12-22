"""file_store against GridFS as it really is: find() yields GridOut objects (attributes), not dictionaries.
The development fallback (a folder) hid this, and WhatsApp files never moved to the office computer."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from backend import file_store
from backend.tests.e2e_env import run


class _Cursor:
    def __init__(self, rows):
        self.rows = list(rows)

    def sort(self, key, direction):
        self.rows.sort(key=lambda r: r.upload_date, reverse=direction < 0)
        return self

    def limit(self, n):
        self.rows = self.rows[:n]
        return self

    def __aiter__(self):
        self._it = iter(self.rows)
        return self

    async def __anext__(self):
        try:
            return next(self._it)
        except StopIteration:
            raise StopAsyncIteration


class _Stream:
    def __init__(self, data):
        self.data = data

    async def read(self):
        return self.data


class _Bucket:
    def __init__(self):
        now = datetime.now(timezone.utc)
        self.files = [SimpleNamespace(_id=i, filename=f"wa_s__M{i}.jpg", length=100 + i, upload_date=now - timedelta(minutes=10 - i),
                                      metadata={"kind": "wa_media", "company_id": "co", "message_id": f"M{i}"}) for i in range(3)]
        self.deleted = []

    def find(self, query, **kw):
        want = query.get("filename")
        names = want.get("$in") if isinstance(want, dict) else ([want] if want else None)
        return _Cursor(f for f in self.files if f.metadata["kind"] == query.get("metadata.kind") and (not names or f.filename in names))

    async def open_download_stream(self, fid):
        return _Stream(b"data-%d" % fid)

    async def delete(self, fid):
        self.deleted.append(fid)


def test_listing_reading_and_deleting_gridfs_files(monkeypatch):
    b = _Bucket()
    monkeypatch.setattr(file_store, "_bucket", lambda: b)
    listed = run(file_store.list_files("wa_media", company_id="co", limit=2))
    assert [f["name"] for f in listed] == ["wa_s__M0.jpg", "wa_s__M1.jpg"]           # oldest first
    assert listed[0]["length"] == 100 and listed[0]["metadata"]["message_id"] == "M0"
    data, meta = run(file_store.get_file("wa_s__M2.jpg", company_id="co", kind="wa_media"))
    assert data.startswith(b"data-") and meta["kind"] == "wa_media"
    run(file_store.delete_files(["wa_s__M1.jpg"], company_id="co", kind="wa_media"))
    assert b.deleted == [1]

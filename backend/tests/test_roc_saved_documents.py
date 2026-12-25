"""Saved ROC documents: the ROC company must not be mistaken for the firm that owns the row."""
import asyncio

from backend import roc_sphere as roc
from backend import tenant_runtime as t


class _Docs:
    def __init__(self):
        self.queries, self.inserted = [], []

    async def delete_many(self, query):
        self.queries.append(query)

    async def insert_one(self, doc):
        self.inserted.append(doc)

    def find(self, query, *_):
        self.queries.append(query)
        return self

    def sort(self, *_):
        return self

    def skip(self, *_):
        return self

    async def to_list(self, *_):
        return []


def test_saved_document_is_accepted_by_the_tenant_rules(monkeypatch):
    docs = _Docs()
    monkeypatch.setattr(roc, "DOCS_LOG", docs)
    monkeypatch.setattr(t, "authenticated_company_id", lambda: "firm-1")
    monkeypatch.setattr(t, "in_platform_owner_context", lambda: False)

    user = type("U", (), {"full_name": "Sample User"})()
    asyncio.run(roc._log_doc("roc-record-1", "checklist", "Checklist.docx", user, b"x"))

    stored = docs.inserted[0]
    assert stored["roc_company_id"] == "roc-record-1" and "company_id" not in stored
    assert t._scope_replacement(stored)["company_id"] == "firm-1"
    for query in docs.queries:
        t._scope_query(query, "roc_documents", reading=True)          # raises 403 for another firm's id

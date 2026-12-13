import types
import backend.live_collection as lc


def test_collection_is_resolved_on_every_use_not_at_import(monkeypatch):
    seen = []
    fake = types.SimpleNamespace()

    class Col:
        def __init__(self, tag): self.tag = tag
        def find(self, q): return (self.tag, q)
    class DB:
        current = "central"
        def __getattr__(self, name):
            seen.append(name); return Col(DB.current)
    monkeypatch.setattr(lc, "db", DB())
    c = lc.LiveCollection("clients")
    assert c.find({}) == ("central", {})
    DB.current = "tenant"            # a different licensee's request: same handle, other database
    assert c.find({"a": 1}) == ("tenant", {"a": 1})
    assert seen == ["clients", "clients"]


def test_roc_modules_use_live_handles():
    import backend.roc_sphere as r, backend.roc_annual as a, backend.roc_forms_dump as f
    for obj in (r.CLIENTS, r.COMPANIES, r.DOCS_LOG, a.COMPANIES, f.COMPANIES):
        assert isinstance(obj, lc.LiveCollection)

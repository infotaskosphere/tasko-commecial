"""Saved ROC details. Every name here is made up."""
import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from backend import roc_drafts as rd


class Fake:
    def __init__(self, rows=None):
        self.rows = rows or []

    def _hit(self, q):
        return [r for r in self.rows if all(r.get(k) == v for k, v in q.items())]

    async def find_one(self, q, *_):
        hit = self._hit(q)
        return dict(hit[0]) if hit else None

    async def update_one(self, q, change, upsert=False):
        hit = self._hit(q)
        if hit:
            hit[0].update(change["$set"])
        else:
            self.rows.append(dict(change["$set"]))

    async def count_documents(self, q):
        return len(self._hit(q))

    async def delete_one(self, q):
        for row in self._hit(q)[:1]:
            self.rows.remove(row)


USER = SimpleNamespace(id="u1", full_name="Asha Sample")


@pytest.fixture(autouse=True)
def fakes(monkeypatch):
    monkeypatch.setattr(rd, "db", SimpleNamespace(roc_drafts=Fake()))
    monkeypatch.setattr(rd.roc_sphere, "COMPANIES", Fake([{"id": "c1"}]))


def run(coro):
    return asyncio.run(coro)


def put(base="", company="c1", **form):
    body = rd.DraftIn(form=form, edited=form.pop("pages", {}) if "pages" in form else {}, base=base)
    return run(rd.save(body, company, "pvt", 2025, USER))


def test_saved_details_come_back_and_can_be_cleared():
    first = put(name="Sample Traders", posh_received="1")
    draft = run(rd.read("c1", "pvt", 2025, USER))["draft"]
    assert draft["form"]["posh_received"] == "1" and draft["saved_at"] == first["saved_at"] and draft["saved_by"] == "Asha Sample"
    assert run(rd.read("c1", "pvt", 2024, USER))["draft"] is None
    run(rd.clear("c1", "pvt", 2025, USER))
    assert run(rd.read("c1", "pvt", 2025, USER))["draft"] is None


def test_newer_work_is_never_overwritten():
    first = put(name="One")
    second = put(base=first["saved_at"], name="Two")
    with pytest.raises(HTTPException) as e:
        put(base=first["saved_at"], name="Old")
    assert e.value.status_code == 409
    assert run(rd.read("c1", "pvt", 2025, USER))["draft"]["saved_at"] == second["saved_at"]


def test_unknown_company_and_size_cap():
    with pytest.raises(HTTPException) as e:
        put(company="nobody", name="x")
    assert e.value.status_code == 404
    import random
    huge = "".join(random.Random(1).choices("abcdefghijklmnopqrstuvwxyz0123456789", k=rd.MAX_BYTES * 3))     # packs badly
    out = run(rd.save(rd.DraftIn(form={"name": "x"}, edited={"a": huge}), "c1", "pvt", 2025, USER))
    assert out["pages_left_out"] and run(rd.read("c1", "pvt", 2025, USER))["draft"]["edited"] == {}


def test_done_is_marked_listed_and_reopened_without_touching_the_details(monkeypatch):
    async def listed():
        return (await rd.done_list("pvt", 2025, USER))["done"]

    class Cursor:
        def __init__(self, rows):
            self.rows = rows

        def limit(self, _):
            return self

        async def to_list(self, _):
            return self.rows

    rd.db.roc_drafts.find = lambda q, *_: Cursor([r for r in rd.db.roc_drafts.rows
                                                  if r["entity"] == q["entity"] and r["fy"] == q["fy"] and r.get("done_at")])
    # marked done before anything was typed: there is still nothing to restore, and the first save is accepted
    mark = run(rd.mark_done(rd.DoneIn(), "c1", "pvt", 2025, USER))
    assert mark["done_by"] == "Asha Sample" and list(run(listed())) == ["c1"]
    assert run(rd.read("c1", "pvt", 2025, USER))["draft"] is None
    first = put(name="Sample Traders")
    assert run(rd.read("c1", "pvt", 2025, USER))["draft"]["saved_at"] == first["saved_at"] and list(run(listed())) == ["c1"]
    run(rd.mark_done(rd.DoneIn(done=False), "c1", "pvt", 2025, USER))
    assert run(listed()) == {} and run(rd.read("c1", "pvt", 2025, USER))["draft"]["form"]["name"] == "Sample Traders"


def test_long_text_is_packed_and_comes_back_whole():
    report = {"opinion": "In our opinion the statements give a true and fair view. " * 100}
    run(rd.save(rd.DraftIn(form={"name": "x", "report": report}, edited={"aoc4_form": "<p>0</p>" * 20000}), "c1", "pvt", 2025, USER))
    row = rd.db.roc_drafts.rows[-1]
    assert row["form"]["report"] == {} and len(row["form"]["report_z"]) < 600 and len(row["edited_z"]) < 2000
    draft = run(rd.read("c1", "pvt", 2025, USER))["draft"]
    assert draft["form"]["report"] == report and "report_z" not in draft["form"]
    assert draft["edited"]["aoc4_form"] == "<p>0</p>" * 20000

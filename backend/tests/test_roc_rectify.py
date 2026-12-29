"""Rectification of documents: a corrected paper changes only what it says differently. The rules are in
frontend/src/components/roc/pvt/rectify.js (run with node); the meeting records are tidied by roc_meeting_link.unread,
and the saved draft keeps what was read. Every name and number here is made up."""
import asyncio
import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend import roc_compliance as compliance
from backend import roc_drafts as drafts
from backend import roc_meeting_link as link
from backend import roc_sphere as rs

ROC = Path(__file__).resolve().parents[2] / "frontend/src/components/roc/pvt/rectify.js"
KEEP = ROC.with_name("keep.js")
node = pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")


def run(expression):
    code = f"import * as r from {json.dumps(ROC.as_uri())}; process.stdout.write(JSON.stringify({expression}));"
    out = subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True, check=True, timeout=60)
    return json.loads(out.stdout)


def person(name, din, **more):
    return {"name": name, "din": din, "appointed": "2021-04-12", "designation": "Director", "relative": "", "address": "", **more}


FIRST = {
    "name": "Sample Traders Private Limited", "office": "1 Sample Road", "face_value": "10",
    "auditor": {"name": "CA Ravi Sample", "mem_no": "000001"}, "details": {"udin": "26000001AAAAAA0001", "signed_on": "2026-09-01"},
    "figures": {"revenue": "1000", "total_expenses": "600"}, "previous": {"revenue": "900"},
    "people": [person("Asha Sample", "00000001"), person("Kiran Sample", "00000002")],
    "related": [{"party": "Sample Holdings", "nature": "Purchase of goods", "amount": "500", "read": "500", "answered": False, "terms": ""}],
    "statements": [["Revenue from operations", "1000", "900"]], "aoc": {"website": ""},
}


def on_screen():
    """The first reading, with a person's own changes on top."""
    cur = json.loads(json.dumps(FIRST))
    cur["office"] = "2 Typed Lane"                                     # typed by hand
    cur["figures"]["total_expenses"] = "650"                           # typed by hand
    cur["people"][0]["address"] = "3 Typed Street"
    cur["people"].append(person("Meera Sample", "00000003"))           # added by hand
    cur["related"][0].update(answered=True, terms="At market rate")    # answered
    cur["related"].append({"party": "Typed Party", "nature": "Rent", "amount": "50", "answered": True})
    cur["agm_date"] = "2026-09-30"
    cur["aoc"] = {"website": "typed.example"}
    return cur


def second(**changes):
    new = json.loads(json.dumps(FIRST))
    new.update(changes)
    return new


def rectify(new, full=True, cur=None):
    base = run(f"r.newBase(null, {json.dumps(FIRST)}, true)")
    return run(f"r.rectified({json.dumps(cur or on_screen())}, {json.dumps(base)}, {json.dumps(new)}, {json.dumps(full)})")


@node
def test_the_same_papers_again_change_nothing():
    out = rectify(second())
    assert out["changed"] == []
    assert out["form"] == on_screen()


@node
def test_a_corrected_report_changes_only_what_it_says_differently():
    new = second(figures={"revenue": "1200", "total_expenses": "600"}, details={"udin": "26000001BBBBBB0002", "signed_on": "2026-09-01"},
                 statements=[["Revenue from operations", "1200", "900"]],
                 related=[{"party": "Sample Holdings", "nature": "Purchase of goods", "amount": "800", "read": "800", "answered": False, "terms": ""}])
    out = rectify(new)
    form = out["form"]
    assert form["figures"] == {"revenue": "1200", "total_expenses": "650"}
    assert form["details"]["udin"] == "26000001BBBBBB0002"
    assert form["office"] == "2 Typed Lane" and form["agm_date"] == "2026-09-30" and form["aoc"] == {"website": "typed.example"}
    assert [p["name"] for p in form["people"]] == ["Asha Sample", "Kiran Sample", "Meera Sample"]
    assert form["people"][0]["address"] == "3 Typed Street"
    assert form["related"][0] == {"party": "Sample Holdings", "nature": "Purchase of goods", "amount": "800", "read": "800",
                                  "answered": True, "terms": "At market rate"}
    assert form["related"][1]["party"] == "Typed Party"
    assert form["statements"] == [["Revenue from operations", "1200", "900"]]
    said = {c["what"]: c["to"] for c in out["changed"]}
    assert said["Revenue"] == "1200" and said["UDIN"] == "26000001BBBBBB0002"
    assert "Registered office" not in said


@node
def test_what_only_the_wrong_paper_said_goes_unless_you_changed_it():
    new = second(details={"udin": "", "signed_on": "2026-09-01"}, figures={"revenue": "1000", "total_expenses": ""},
                 people=[person("Asha Sample", "00000001")], related=[])
    out = rectify(new)
    form = out["form"]
    assert form["details"]["udin"] == ""
    assert form["figures"]["total_expenses"] == "650"                               # typed by hand: stays
    assert [p["name"] for p in form["people"]] == ["Asha Sample", "Meera Sample"]     # Kiran was read, and untouched
    assert [r["party"] for r in form["related"]] == ["Sample Holdings", "Typed Party"]  # it had been answered
    said = [(c["what"], c["to"]) for c in out["changed"]]
    assert ("Director Kiran Sample", "removed") in said
    assert ("Related party Sample Holdings, Purchase of goods", "kept, as you had changed it") in said


@node
def test_a_row_added_by_hand_is_not_reported_when_its_blanks_are_filled():
    cur = on_screen()
    cur["people"][2] = {"name": "Meera Sample", "din": "00000003", "appointed": ""}
    new = second(people=FIRST["people"] + [person("Meera Sample", "00000003", appointed="")])
    out = rectify(new, cur=cur)
    assert out["changed"] == [] and out["form"]["people"][2]["designation"] == "Director"


@node
def test_lists_the_check_screen_settled_are_only_compared():
    before = [person("Asha Sample", "00000001"), person("Kiran Sample", "00000002", designation="")]
    after = [person("Asha Sample", "00000001", address="3 Read Street"), person("Meera Sample", "00000003")]
    said = {c["what"]: c["to"] for c in run(f"r.rowsChanged('people', {json.dumps(before)}, {json.dumps(after)})")}
    assert said == {"Director Asha Sample": "updated", "Director Meera Sample": "added", "Director Kiran Sample": "removed"}
    assert run(f"r.rowsChanged('people', {json.dumps(before)}, {json.dumps([before[0], {**before[1], 'designation': 'Director'}])})") == []
    base = run(f"r.newBase(null, {json.dumps(FIRST)}, true)")
    out = run(f"r.rectified({json.dumps(on_screen())}, {json.dumps(base)}, {json.dumps(second(people=[]))}, true, ['people'])")
    assert out["form"]["people"] == on_screen()["people"] and out["changed"] == []


@node
def test_nothing_is_cleared_when_not_every_paper_was_read_again():
    new = second(details={"udin": "", "signed_on": ""}, figures={"revenue": "", "total_expenses": ""}, people=[], related=[], statements=[])
    out = rectify(new, full=False)
    assert out["changed"] == []
    assert out["form"] == on_screen()


@node
def test_a_removed_row_stays_removed_and_typed_answers_are_carried():
    cur = on_screen()
    cur["people"] = [cur["people"][0]]                                   # Kiran removed by hand
    assert [p["name"] for p in rectify(second(), cur=cur)["form"]["people"]] == ["Asha Sample"]
    review = {"fields": {"udin": {"value": "X"}, "pan": {"value": "P"}}, "figures": [{"key": "revenue", "current": 5}], "unit_name": "Lakhs"}
    typed = run(f"r.answered({json.dumps(review)}, {json.dumps({'udin': 'Y', 'row:revenue': '7', 'pan': ''})})")
    assert typed == {"udin": ["X", "Y"], "row:revenue": [5, "7"]}
    changed = {**review, "fields": {"udin": {"value": "Z"}}}              # the new paper reads another UDIN: asked again
    assert run(f"r.carried({json.dumps(changed)}, {json.dumps(typed)})") == {"row:revenue": "7"}


@node
def test_what_is_read_again_after_taking_papers_out_and_adding_others():
    entries = "[{kind:'master',name:'m.xlsx',size:1,file:{name:'m.xlsx',size:1}},{kind:'audit',name:'old.pdf',size:2,file:{name:'old.pdf',size:2}}," \
              "{kind:'other',name:'br.pdf',size:3,file:{name:'br.pdf',size:3}},{kind:'kyc',name:'k.pdf',size:4,file:null}]"
    names = "Object.fromEntries(Object.entries(x).map(([k, v]) => [k, v.map((f) => f.name)]))"
    both = run(f"(() => {{ const x = r.toRead({entries}, ['audit|old.pdf|2'], {{audit:[{{name:'new.pdf',size:9}}]}}); return {names}; }})()")
    assert both == {"master": ["m.xlsx"], "other": ["br.pdf"], "audit": ["new.pdf"]}
    # only an "other" document changed: it is read on its own
    side = run(f"(() => {{ const x = r.toRead({entries}, ['other|br.pdf|3'], {{other:[{{name:'br2.pdf',size:5}}]}}); return {names}; }})()")
    assert side == {"other": ["br2.pdf"]}
    assert run("r.needsMain({shareholders: [{}]}, true)") and run("r.needsMain({kyc: [{}]}, false)")
    assert run("[r.needsMain({audit: [{}], shareholders: [{}]}, false), r.needsMain({kyc: [{}]}, true), r.needsMain({}, false)]") == ["", "", ""]
    assert run("r.allRead([{kind:'master',name:'m',size:1},{kind:'audit',name:'a',size:2}], {audit:[{name:'n',size:3}]}, [])") is False
    assert run("r.allRead([{kind:'master',name:'m',size:1},{kind:'audit',name:'a',size:2}], {audit:[{name:'n',size:3}]}, ['master|m|1'])") is True
    after = run("r.papersAfter([{kind:'audit',name:'old.pdf',size:2},{kind:'master',name:'m.xlsx',size:1},{kind:'other',name:'br.pdf',size:3}],"
                " {audit:[{name:'new.pdf',size:9}]}, ['other|br.pdf|3'])")
    assert [(p["kind"], p["name"]) for p in after] == [("audit", "new.pdf"), ("master", "m.xlsx")]


@node
def test_a_box_from_a_wrong_last_year_form_takes_the_corrected_value():
    out = run("r.refiled({website: 'wrong.example', city: 'Typed'}, {website: 'wrong.example', city: 'Read'}, {website: 'right.example', city: 'New'})")
    assert out["aoc"] == {"website": "right.example", "city": "Typed"}


@node
def test_reading_again_after_an_older_save_does_not_list_a_dealing_twice(tmp_path):
    # keep.js takes NO_DATES from a screen file, which node cannot load: stand in for it
    source = KEEP.read_text().replace("import { NO_DATES } from './DateFields';", "const NO_DATES = {};")
    module = tmp_path / "keep.mjs"
    module.write_text(source)
    old = {"related": [{"party": "Sample Holdings", "nature": "Rent", "amount": "5", "answered": True, "terms": "Monthly"},
                       {"party": "Misread Name", "nature": "Rent", "amount": "9", "answered": False},
                       {"party": "Typed Party", "nature": "Sale", "amount": "7", "answered": True}], "people": [], "members": []}
    fresh = {"related": [{"party": "Sample Holdings", "nature": "Rent", "amount": "50", "read": "50", "answered": False}],
             "people": [], "members": [], "figures": {}, "previous": {}, "auditor": {}, "aoc": {}, "read_fy": 2025}
    code = (f"import {{ keepTyped }} from {json.dumps(module.as_uri())}; "
            f"process.stdout.write(JSON.stringify(keepTyped({json.dumps(old)}, {json.dumps(fresh)}).related));")
    out = json.loads(subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True, check=True, timeout=60).stdout)
    assert [(r["party"], r["amount"], r["answered"]) for r in out] == [("Sample Holdings", "50", True), ("Typed Party", "7", True)]
    assert out[0]["terms"] == "Monthly"


class Companies:
    def __init__(self, row):
        self.row = row

    async def find_one(self, q, *_):
        return dict(self.row) if q.get("id") == self.row["id"] else None

    async def update_one(self, q, change, upsert=False):
        self.row.update(change["$set"])


ADMIN = SimpleNamespace(id="u1", full_name="Asha Sample", role="admin")


def test_meetings_that_only_the_wrong_paper_stated_leave_the_register(monkeypatch):
    def meeting(kind, day, files, **more):
        return {"id": f"{kind}{day}", "meeting_type": kind, "meeting_date": day, "read_from": files,
                "secretarial_notes": f"Read from {', '.join(files)}", "attendance": [], **more}

    company = {"id": "c1", "category": "private", "last_board_meeting_date": "2026-02-14", "record_history": [
        meeting("board", "2025-09-05", ["minutes.pdf"]),
        meeting("board", "2026-02-14", ["wrong.pdf"]),                                  # only the wrong paper: goes
        meeting("board", "2026-02-23", ["wrong.pdf", "br.docx"]),                       # another paper states it too
        meeting("egm", "2026-03-17", ["wrong.pdf"], chairman="Asha Sample"),            # worked on by hand: stays
        meeting("board", "2026-03-20", ["wrong.pdf"]),                                  # the corrected paper states it too
        {"id": "hand", "meeting_type": "board", "meeting_date": "2025-06-01"},
    ]}
    fake = Companies(company)
    monkeypatch.setattr(rs, "COMPANIES", fake)
    out = asyncio.run(link.unread("c1", link.Unread(files=["wrong.pdf"], keep=[{"kind": "board", "date": "2026-03-20"}]), ADMIN))
    assert out == {"removed": [{"kind": "board", "date": "2026-02-14"}]}
    records = {r["id"]: r for r in fake.row["record_history"]}
    assert "board2026-02-14" not in records and len(records) == 5
    assert records["board2026-02-23"]["read_from"] == ["br.docx"]
    assert "read_from" not in records["egm2026-03-17"]
    assert records["board2026-03-20"]["read_from"] == ["wrong.pdf"]
    assert fake.row["last_board_meeting_date"] == "2026-03-20"             # the latest one still recorded


def test_the_saved_draft_keeps_what_was_read():
    form = compliance.ComplianceIn(
        papers=[{"kind": "audit", "name": "report.pdf", "size": 10}], read_base={"office": "1 Sample Road", "figures": {"revenue": "1000"}},
        read_typed={"udin": ["X", "Y"]}, read_filed={"website": "sample.example"}, read_figures={"revenue": "1000"}, read_previous={"revenue": "900"},
        read_fy=2025, related=[{"party": "Sample Holdings", "nature": "Rent", "amount": "50", "read": "50"}]).model_dump()
    assert form["related"][0]["read"] == "50" and form["read_fy"] == 2025 and form["papers"][0]["name"] == "report.pdf"
    packed = {"form": {**form, "read_base_z": drafts._pack(form["read_base"]), "read_base": {}}, "edited": {}, "saved_at": "", "saved_by": ""}
    assert drafts._public(packed)["form"]["read_base"] == form["read_base"]

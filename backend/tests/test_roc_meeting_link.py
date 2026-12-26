"""Board meetings prepared in Yearly Compliance reach the annual papers. Every name here is made up."""
import asyncio
import io
from types import SimpleNamespace

import pytest
from docx import Document
from fastapi import HTTPException

from backend import roc_meeting_forms as forms
from backend import roc_meeting_link as link
from backend import roc_sphere as rs


class Fake:
    def __init__(self, rows=None):
        self.rows = rows or []

    def _hit(self, q):
        return [r for r in self.rows if all(r.get(k) == v for k, v in q.items())]

    async def find_one(self, q, *_):
        hit = self._hit(q)
        return dict(hit[0]) if hit else None

    async def update_one(self, q, change, upsert=False):
        for row in self._hit(q)[:1]:
            row.update(change["$set"])

    async def delete_many(self, q):
        for row in self._hit(q):
            self.rows.remove(row)

    def find(self, q, *_):
        async def to_list(_n=None):
            return [dict(r) for r in self._hit(q)]
        return SimpleNamespace(to_list=to_list, sort=lambda *a: SimpleNamespace(to_list=to_list, skip=lambda n: SimpleNamespace(to_list=to_list)))

    async def insert_one(self, row):
        self.rows.append(dict(row))


ADMIN = SimpleNamespace(id="u1", full_name="Asha Sample", role="admin")
PEOPLE = [{"name": "Asha Sample", "din": "00000001"}, {"name": "Vijay Sample", "din": "00000002"}]


@pytest.fixture
def companies(monkeypatch):
    fake = Fake([{"id": "c1", "company_name": "Sample Traders Private Limited", "category": "private",
                  "directors": PEOPLE, "record_history": []}])
    monkeypatch.setattr(rs, "COMPANIES", fake)
    monkeypatch.setattr(rs, "DOCS_LOG", Fake())
    return fake


def run(coro):
    return asyncio.run(coro)


def everything(response):
    """All the words of a Word file, the tables included."""
    document = Document(io.BytesIO(response.body))
    cells = [c.text for t in document.tables for r in t.rows for c in r.cells]
    return "\n".join([p.text for p in document.paragraphs] + cells)


RESOLUTION = [rs.ResolutionItem(particulars="Bank account", resolution_text="RESOLVED THAT a bank account be opened.")]


def resolve(day, **kw):
    req = rs.BoardResolutionRequest(meeting_date=day, resolutions=RESOLUTION, **kw)
    return run(rs.generate_board_resolution("c1", req, ADMIN))


def minutes(day, **kw):
    req = rs.MinutesRequest(meeting_date=day, resolutions=RESOLUTION, **kw)
    return run(rs.generate_minutes("c1", req, ADMIN))


def dates(fy=2025):
    return run(link.linked_meetings("c1", fy, ADMIN))


def test_resolution_and_minutes_make_one_meeting_with_its_attendance(companies):
    resolve("2025-04-15", chairman="Asha Sample")
    minutes("2025-04-15", directors_present=["Asha Sample", "Vijay Sample"])
    minutes("2025-07-18", directors_present=["Asha Sample"], directors_absent=["Vijay Sample"])
    found = dates()
    assert found["meetings"] == [{"date": "2025-04-15", "absent": []}, {"date": "2025-07-18", "absent": ["Vijay Sample"]}]
    record = companies.rows[0]["record_history"][0]
    assert record["chairman"] == "Asha Sample" and [a["status"] for a in record["attendance"]] == ["Present", "Present"]
    assert len(companies.rows[0]["record_history"]) == 2
    assert dates(2024)["meetings"] == []


def test_attendance_chosen_on_the_resolution_is_kept(companies):
    resolve("2025-05-02", directors_present=["Vijay Sample"])
    assert dates()["meetings"] == [{"date": "2025-05-02", "absent": ["Asha Sample"]}]
    resolve("2025-05-02")                       # printed again with nobody chosen: the choice stays
    assert dates()["meetings"][0]["absent"] == ["Asha Sample"]


def test_a_notice_alone_does_not_count_and_the_agm_is_found(companies):
    run(rs.generate_notice("c1", rs.MeetingNoticeRequest(meeting_type="board", meeting_date="2025-06-01"), ADMIN))
    assert dates()["meetings"] == []
    run(rs.generate_general_meeting_resolution("c1", rs.GeneralMeetingResolutionRequest(
        meeting_type="agm", meeting_date="2026-09-30", resolutions=RESOLUTION), ADMIN))
    assert dates()["agm_date"] == "2026-09-30" and dates(2024)["agm_date"] == ""


def test_a_meeting_typed_into_record_history_counts(companies):
    companies.rows[0]["record_history"] = [{"id": "r1", "meeting_type": "board", "meeting_date": "2025-08-08",
                                           "attendance": [{"name": "Vijay Sample", "status": "Leave of Absence"}]}]
    assert dates()["meetings"] == [{"date": "2025-08-08", "absent": ["Vijay Sample"]}]


def test_minutes_from_a_resolution_name_every_director(companies):
    response = minutes("2025-04-15", directors_present=["Asha Sample", "Vijay Sample"])

    text = everything(response)
    assert "Vijay Sample" in text and "RESOLVED THAT a bank account be opened." in text


def test_part_permission_applies(companies):
    blocked = SimpleNamespace(role="staff", permissions={"can_view_roc_pvt": False})
    with pytest.raises(HTTPException) as err:
        run(link.linked_meetings("c1", 2025, blocked))
    assert err.value.status_code == 403


def test_a_preview_shows_the_page_and_records_nothing(companies):
    for make, req in [
        (rs.generate_board_resolution, rs.BoardResolutionRequest(meeting_date="2025-04-15", resolutions=RESOLUTION, chairman="Asha Sample")),
        (rs.generate_minutes, rs.MinutesRequest(meeting_date="2025-04-15", resolutions=RESOLUTION)),
        (rs.generate_notice, rs.MeetingNoticeRequest(meeting_date="")),
        (rs.generate_general_meeting_resolution, rs.GeneralMeetingResolutionRequest(meeting_date="2026-09-30", resolutions=RESOLUTION)),
    ]:
        response = run(make("c1", req, ADMIN, preview=True))
        assert response.media_type == "text/html" and "SAMPLE TRADERS PRIVATE LIMITED" in response.body.decode().upper()
    assert companies.rows[0]["record_history"] == [] and rs.DOCS_LOG.rows == []


def test_every_meeting_format_makes_a_page_and_records_no_meeting(companies):
    companies.rows[0]["shareholders"] = [{"name": "Kiran Sample", "folio_no": "1", "shares_held": 100}]
    for kind in forms.FORMS:
        for meeting in ("board", "agm"):
            req = forms.FormRequest(meeting_type=meeting, meeting_date="2025-04-15", resolutions=["To adopt the accounts"])
            text = run(forms.make("c1", kind, req, ADMIN, preview=True)).body.decode()
            assert "SAMPLE TRADERS PRIVATE LIMITED" in text.upper(), kind
            file = run(forms.make("c1", kind, req, ADMIN))
            assert file.media_type.endswith("wordprocessingml.document")
    assert companies.rows[0]["record_history"] == [] and dates()["meetings"] == []


def test_one_page_per_director_and_identity_numbers_stay_blank(companies):
    companies.rows[0]["directors"][0]["pan"] = "NOT-TO-BE-SHOWN"
    both = run(forms.make("c1", "dir-2", forms.FormRequest(), ADMIN, preview=True)).body.decode()
    one = run(forms.make("c1", "dir-2", forms.FormRequest(director="Vijay Sample"), ADMIN, preview=True)).body.decode()
    assert both.count("data-pb") == 1 and "data-pb" not in one
    assert "Vijay Sample" in one and "Asha Sample" not in one and "NOT-TO-BE-SHOWN" not in both


def test_company_formats_are_not_made_for_an_llp(companies):
    companies.rows[0]["category"] = "llp"
    with pytest.raises(HTTPException) as err:
        run(forms.make("c1", "proxy-form", forms.FormRequest(), ADMIN))
    assert err.value.status_code == 400

"""Client status: grouping, stages, next dates, PDF, email and digest cadence."""
import asyncio
import sys
import types
import warnings
from datetime import date

import pytest

pytest.importorskip("mongomock_motor")
from mongomock_motor import AsyncMongoMockClient  # noqa: E402

import backend.tm_clients as tc  # noqa: E402

warnings.filterwarnings("ignore")
USER = types.SimpleNamespace(id="u1", role="admin", company_id="C1", permissions={})
TODAY = date(2026, 12, 13)


def run(c):
    return asyncio.run(c)


@pytest.fixture
def db(monkeypatch):
    import backend.dependencies as dep
    new = AsyncMongoMockClient()["tm_cl_test"]
    old = dep.db
    for name, mod in list(sys.modules.items()):
        cur = getattr(mod, "db", None)
        if name.startswith("backend") and (cur is old or isinstance(cur, type(new))):
            monkeypatch.setattr(mod, "db", new, raising=False)
    monkeypatch.setattr(tc, "_need_view", lambda u: None)
    run(new.trademark_sphere.insert_many([
        {"id": "a", "word_mark": "ACME", "application_number": "1", "class_number": "25", "tm_status": "Registered", "client_name": "Acme Pvt Ltd", "valid_upto": "2026-12-20"},
        {"id": "b", "word_mark": "BOLT", "application_number": "2", "class_number": "9", "tm_status": "Objected", "client_name": "Acme Pvt Ltd", "exam_report_date": "2026-12-05"},
        {"id": "c", "word_mark": "ZED", "application_number": "3", "tm_status": "Abandoned", "proprietor": "Zed LLP"},
        {"id": "d", "word_mark": "NOBODY", "application_number": "4", "tm_status": "Pending"},
        {"id": "x", "word_mark": "THEIRS", "application_number": "9", "tm_status": "Pending", "relation": "opposition", "client_name": "Other"},
    ]))
    sent = []

    async def fake(to, c):
        sent.append((to, c["client"]))
        return True
    monkeypatch.setattr(tc, "_send", fake)
    tc._sent = sent
    return new


def test_stage_mapping():
    assert [tc.stage_of(s) for s in ("Registered", "Objected", "Opposed", "Abandoned", "Advertised", "Formalities Chk Pass", None)] == \
           ["Registered", "Objected", "Opposed", "Closed", "Advertised", "Pending", "Pending"]


def test_clients_group_with_stage_and_next_date(db):
    rows = run(tc.build_clients(TODAY))
    names = [r["client"] for r in rows]
    assert set(names) == {"Acme Pvt Ltd", "Zed LLP", "Unassigned"} and "Other" not in names     # opposition-side mark excluded
    acme = next(r for r in rows if r["client"] == "Acme Pvt Ltd")
    assert acme["count"] == 2 and acme["stages"] == {"Registered": 1, "Objected": 1}
    assert acme["next"]["date"] == "2026-12-20" or acme["next"]["date"] <= "2026-12-20"          # earliest dated item
    assert rows[0]["client"] == "Acme Pvt Ltd" and rows[-1]["next"] is None                      # clients with a date come first


def test_pdf_and_summary(db):
    c = run(tc.build_clients(TODAY, only="Acme Pvt Ltd"))[0]
    assert tc.status_pdf(c).startswith(b"%PDF") and "ACME" in tc.summary_text(c)


def test_settings_validation_and_digest_cadence(db):
    with pytest.raises(Exception):
        run(tc.save_settings(tc.SettingsIn(client="Acme Pvt Ltd", frequency="weekly"), USER))          # needs an address
    run(tc.save_settings(tc.SettingsIn(client="Acme Pvt Ltd", emails=["c@acme.com"], frequency="weekly"), USER))
    assert run(tc.send_client_digests(TODAY)) == 1 and tc._sent == [("c@acme.com", "Acme Pvt Ltd")]
    assert run(tc.send_client_digests(date(2026, 12, 15))) == 0                                       # not yet a week
    assert run(tc.send_client_digests(date(2026, 12, 20))) == 1
    run(tc.save_settings(tc.SettingsIn(client="Acme Pvt Ltd", emails=["c@acme.com"], frequency="off"), USER))
    assert run(tc.send_client_digests(date(2027, 1, 30))) == 0


def test_email_unknown_client_404(db):
    with pytest.raises(Exception):
        run(tc.email_update(tc.EmailIn(client="Nobody Inc", to_email="a@b.com"), USER))

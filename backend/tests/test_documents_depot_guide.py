"""Documents Depot: the group guide message, office hours, and requests held outside office hours."""
import time
from datetime import datetime, timezone

import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402

from backend import documents_depot as dd  # noqa: E402
from backend.tenant_runtime import reset_authenticated_company, set_authenticated_company  # noqa: E402
from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402
from backend.tests.test_documents_depot import TREE, Fake  # noqa: E402

CO, CO2 = "dgx", "dgy"
GROUP = "120363000000000071@g.us"
GROUP2 = "120363000000000072@g.us"
SESSION = "wa_guide_session"
IST = dd.IST


def ist(y, mo, d, h, mi=0):
    return datetime(y, mo, d, h, mi, tzinfo=IST)


@pytest.fixture(scope="module")
def env():
    with swapped_database("documents_depot_guide") as e:
        raw = e[1]
        for co, name in ((CO, "Guide Co"), (CO2, "Other Firm")):
            seed_company(raw, co, name)
            mods = ["finix", "records", "taskosphere"]
            run(raw.commercial_licenses.update_one({"customer_id": co}, {"$set": {"modules": mods, "licensed_modules": mods, "selected_features": {"records": ["can_view_documents"]}}}))
        run(raw.users.update_one({"id": f"{CO}-viewer"}, {"$set": {"permissions": {}}}))
        run(raw.clients.insert_many([
            {"id": "gc1", "company_id": CO, "company_name": "Sharma Traders Pvt Ltd", "drive_folder_id": "ROOT",
             "contact_persons": [{"name": "Ramesh Sharma", "phone": "9825011111"}]},
            {"id": "gc2", "company_id": CO, "company_name": "Patel Foods LLP", "drive_folder_id": "ROOT"},
        ]))
        run(raw.whatsapp_hub_contacts.insert_many([
            {"company_id": CO, "jid": GROUP, "display_name": "Sharma Traders", "is_group": True, "session_id": SESSION},
            {"company_id": CO, "jid": GROUP2, "display_name": "Patel Foods", "is_group": True, "session_id": SESSION},
        ]))
        yield e


@pytest.fixture()
def fake(monkeypatch):
    f = Fake()
    f.install(monkeypatch)
    monkeypatch.setattr(dd, "GUIDE_SEND_GAP", 0.0)
    return f


@pytest.fixture(scope="module")
def api(env):
    return TestClient(env[0], raise_server_exceptions=False)


def H(env, who="admin", co=CO):
    return headers(env[2], f"{co}-{who}")


def feed(text, mid, jid=GROUP, sender="9825011111"):
    tok = set_authenticated_company(CO)
    try:
        return run(dd.handle_group_message(session_id=SESSION, jid=jid, message_id=mid, sender_phone=sender,
                                           sender_name="Ramesh Sharma", text=text, group_subject="Sharma Traders"))
    finally:
        reset_authenticated_company(tok)


def as_company(coro):
    tok = set_authenticated_company(CO)
    try:
        return run(coro)
    finally:
        reset_authenticated_company(tok)


# ───────────────────────── pure logic ─────────────────────────

def test_office_hours_are_read_in_india_time():
    g = dict(dd.DEFAULT_GUIDE)                         # Mon to Sat, 10:00 to 19:00
    assert dd.in_office(g, ist(2026, 12, 21, 10, 0))   # Monday 10:00
    assert dd.in_office(g, ist(2026, 12, 21, 18, 59))
    assert not dd.in_office(g, ist(2026, 12, 21, 19, 0))
    assert not dd.in_office(g, ist(2026, 12, 21, 9, 59))
    assert not dd.in_office(g, ist(2026, 12, 20, 12, 0))  # Sunday
    # 04:30 UTC is 10:00 in India
    assert dd.in_office(g, datetime(2026, 12, 21, 4, 30, tzinfo=timezone.utc))


def test_next_opening_skips_closed_days():
    g = dict(dd.DEFAULT_GUIDE)
    assert dd.next_opening(g, ist(2026, 12, 21, 20, 0)).astimezone(IST) == ist(2026, 12, 22, 10, 0)   # Mon night -> Tue 10:00
    assert dd.next_opening(g, ist(2026, 12, 19, 20, 0)).astimezone(IST) == ist(2026, 12, 21, 10, 0)   # Sat night -> Mon 10:00
    assert dd.next_opening(g, ist(2026, 12, 21, 8, 0)).astimezone(IST) == ist(2026, 12, 21, 10, 0)    # Mon early -> same day


def test_hours_text_and_message_are_filled_in():
    g = dict(dd.DEFAULT_GUIDE)
    assert dd.office_hours_text(g) == "Mon to Sat, 10 AM to 7 PM"
    assert dd.office_hours_text({**g, "days": [0, 2, 4], "start": "09:30", "end": "18:00"}) == "Mon, Wed, Fri, 9:30 AM to 6 PM"
    msg = dd.render_guide(g, "Sharma Traders Pvt Ltd")
    assert "Hello Sharma Traders Pvt Ltd team" in msg and "- Please share MOA" in msg and "Mon to Sat, 10 AM to 7 PM" in msg
    assert "{" not in msg and msg.endswith("- MD Associates")
    assert not dd.render_guide({**g, "firm": ""}, "X").endswith("-")


def test_guide_input_is_cleaned():
    g = dd.clean_guide({"text": "  ", "examples": ["  MOA ", "", "x" * 200], "days": [6, 0, 9, "a"], "start": "9:05", "end": "18:00", "firm": " A  B "})
    assert g["text"] == dd.DEFAULT_GUIDE_TEXT and g["examples"] == ["MOA", "x" * 80] and g["days"] == [0, 6]
    assert g["start"] == "09:05" and g["firm"] == "A B"
    with pytest.raises(Exception):
        dd.clean_guide({"days": []})
    with pytest.raises(Exception):
        dd.clean_guide({"start": "19:00", "end": "10:00"})


# ───────────────────────── screens ─────────────────────────

def test_only_an_admin_changes_or_posts_the_guide(api, env, fake):
    r = api.get("/api/documents-depot/guide", headers=H(env, "viewer"))
    assert r.status_code == 200 and r.json()["can_edit"] is False and r.json()["office_hours_text"]
    assert api.put("/api/documents-depot/guide", json={"firm": "X"}, headers=H(env, "viewer")).status_code == 403
    assert api.post("/api/documents-depot/guide/post", json={"all": True}, headers=H(env, "viewer")).status_code == 403
    r = api.put("/api/documents-depot/guide", json={**dd.DEFAULT_GUIDE, "firm": "Desai & Co", "auto_post_new": False}, headers=H(env))
    assert r.status_code == 200 and r.json()["firm"] == "Desai & Co"
    assert api.get("/api/documents-depot/guide", headers=H(env)).json()["firm"] == "Desai & Co"
    # another firm keeps its own message
    assert api.get("/api/documents-depot/guide", headers=H(env, co=CO2)).json()["firm"] == dd.DEFAULT_GUIDE["firm"]


def test_posting_sends_the_filled_message_to_each_group_and_records_it(api, env, fake):
    for jid, cid in ((GROUP, "gc1"), (GROUP2, "gc2")):
        body = {"group_jid": jid, "client_id": cid, "session_id": SESSION, "anyone": True}
        assert api.post("/api/documents-depot/groups", json=body, headers=H(env)).status_code == 201
    assert fake.text == []                              # auto-post was switched off above
    r = api.post("/api/documents-depot/guide/post", json={"all": True}, headers=H(env))
    assert r.status_code == 200 and r.json()["queued"] == 2
    for _ in range(50):
        if len(fake.text) >= 2:
            break
        time.sleep(0.05)
    sent = {to: msg for _, to, msg in fake.text}
    assert "Hello Sharma Traders Pvt Ltd team" in sent[GROUP] and "Hello Patel Foods LLP team" in sent[GROUP2]
    assert all(m.endswith("- Desai & Co") for m in sent.values())
    items = api.get("/api/documents-depot/groups", headers=H(env)).json()["items"]
    assert all(i["guide_posted_at"] for i in items)
    assert api.post("/api/documents-depot/guide/post", json={"group_ids": []}, headers=H(env)).status_code == 400


def test_after_hours_a_request_is_held_and_the_group_is_told_once(api, env, fake, monkeypatch):
    monkeypatch.setattr(dd, "in_office", lambda g, now=None: False)
    r = feed("please send GST registration certificate", mid="ah1")
    assert r["after_hours"] is True and r["auto_ok"] is True and r["status"] == "pending"
    assert fake.media == []                             # nothing sent at night, even from the automatic list
    assert len(fake.text) == 1 and "office is closed" in fake.text[0][2].lower()
    feed("need PAN card copy", mid="ah2")
    assert len(fake.text) == 1                          # told only once
    card = next(c for c in api.get("/api/documents-depot/requests", headers=H(env)).json()["items"] if c["id"] == r["id"])
    assert card["after_hours"] is True and card["hold_until"]


def test_when_the_office_opens_automatic_documents_go_out_and_the_rest_wait(api, env, fake, monkeypatch):
    # make every held request due now
    as_company(dd.db.depot_requests.update_many({"after_hours": True}, {"$set": {"hold_until": "2000-01-01T00:00:00+00:00"}}))
    items = api.get("/api/documents-depot/requests?status=all", headers=H(env)).json()["items"]
    gst = next(i for i in items if i["text"].startswith("please send GST"))
    pan = next(i for i in items if i["text"].startswith("need PAN"))
    assert gst["status"] == "auto_sent" and [m[2] for m in fake.media] == ["GST Registration Certificate.pdf"]
    assert pan["status"] == "pending" and not pan["after_hours"]   # two PAN files: still waits for a person
    api.get("/api/documents-depot/requests", headers=H(env))
    assert len(fake.media) == 1                         # released once only

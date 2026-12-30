"""What was done on a computer: the desktop app sends batches, OneNexa keeps a capped record and the Activity Tracker
reads it (folders and files, websites, idle periods, turned on / off, printing)."""
from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402

from backend import desktop_computer_activity as cac  # noqa: E402
from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

CO = "cact"
IST = timezone(timedelta(hours=5, minutes=30))


@pytest.fixture(scope="module")
def env():
    with swapped_database("computer_activity") as e:
        seed_company(e[1], CO, "Computer Firm")
        mods = ["taskosphere", "people"]
        run(e[1].commercial_licenses.update_one({"customer_id": CO}, {"$set": {"modules": mods, "licensed_modules": mods}}))
        run(e[1].desktop_policies.insert_one({"company_id": CO, "scope": "default",
                                              "values": {"track_files": True, "track_security": True, "track_titles": True}}))
        for uid, agent in ((f"{CO}-viewer", "pc-viewer"), (f"{CO}-admin", "pc-admin")):
            run(e[1].desktop_agents.insert_one({"agent_id": agent, "user_id": uid, "company_id": CO, "machine_name": f"PC {agent}"}))
        yield e


@pytest.fixture(scope="module")
def api(env):
    return TestClient(env[0], raise_server_exceptions=False)


def stamp(minutes_ago: int = 5) -> str:
    """A moment earlier today. Just after midnight the gaps are squeezed, so nothing falls on yesterday's record."""
    now = datetime.now(timezone.utc)
    since_midnight = now - datetime.now(IST).replace(hour=0, minute=0, second=0, microsecond=0)
    ago = timedelta(minutes=minutes_ago)
    day_needed = timedelta(hours=8)                     # no test here goes back further than this
    if since_midnight < day_needed:
        ago *= since_midnight / day_needed
    return (now - ago).isoformat()


def ev(kind, minutes_ago=5, **kw):
    t = stamp(minutes_ago)
    return {"k": kind, "t": t, "id": f"{kind}-{t}-{kw.get('path') or kw.get('domain') or kw.get('document') or kw.get('app') or ''}", **kw}


def send(api, env, events, user="viewer", agent="pc-viewer", **extra):
    uid = f"{CO}-{user}"
    return api.post("/api/desktop/computer-activity", headers=headers(env[2], uid),
                    json={"agent_id": agent, "user_id": uid, "agent_version": "4.8.0", "events": events, **extra})


def today():
    return datetime.now(IST).date().isoformat()


def test_a_batch_is_kept_and_a_resend_adds_nothing(api, env):
    batch = [ev("file_create", 30, path="C:\\Users\\a\\Desktop\\Sharma GST\\notice.pdf", name="notice.pdf", dir="C:\\Users\\a\\Desktop\\Sharma GST",
                ext="pdf", where="disk", size=2048),
             ev("folder_create", 31, path="C:\\Users\\a\\Desktop\\Sharma GST", name="Sharma GST", where="disk"),
             ev("file_create", 20, path="E:\\old.xlsx", name="old.xlsx", where="usb", sensitive=True),
             ev("file_delete", 19, path="C:\\Users\\a\\Desktop\\gone.txt", name="gone.txt", where="disk"),
             ev("visit", 15, domain="gst.gov.in", url="https://gst.gov.in/returns", title="GST Returns", browser="Chrome", seconds=240),
             ev("idle", 10, seconds=600, end=stamp(0), app="Microsoft Word"),
             ev("power_on", 120), ev("lock", 9), ev("unlock", 8),
             ev("print", 7, document="Notice.pdf", printer="HP LaserJet", pages=2)]
    r = send(api, env, batch)
    assert r.status_code == 200, r.text
    assert r.json()["stored"] == 10
    again = send(api, env, batch)                                   # the computer could not tell the first one arrived
    assert again.json() == {"success": True, "stored": 0, "skipped": 10, "refused": 0}
    doc = run(env[1].desktop_computer_activity.find_one({"user_id": f"{CO}-viewer", "date": today()}))
    assert len(doc["events"]) == 10
    c = doc["counts"]
    assert (c["file_create"], c["folder_create"], c["file_delete"], c["visit"], c["idle"], c["print"]) == (2, 1, 1, 1, 1, 1)
    assert (c["usb_files"], c["sensitive"]) == (1, 1) and doc["idle_seconds"] == 600 and doc["longest_idle"] == 600
    assert doc["machine_name"] == "PC pc-viewer" and doc["expires_at"] > datetime.now()


def test_a_day_keeps_only_the_newest_events_but_the_counts_stay_exact(api, env):
    total = cac.MAX_EVENTS_PER_DAY + 120
    sent = 0
    while sent < total:
        part = [ev("file_modify", 400 - (sent + i) % 390, path=f"C:\\w\\f{sent + i}.txt", name=f"f{sent + i}.txt", where="disk", id=f"m{sent + i}")
                for i in range(min(cac.MAX_EVENTS_PER_BATCH, total - sent))]
        for p in part:
            p["id"] = f"m-{p['path']}"
        assert send(api, env, part, user="admin", agent="pc-admin").status_code == 200
        sent += len(part)
    doc = run(env[1].desktop_computer_activity.find_one({"user_id": f"{CO}-admin", "date": today()}))
    assert len(doc["events"]) == cac.MAX_EVENTS_PER_DAY
    assert doc["counts"]["file_modify"] == total
    assert len(doc["recent_ids"]) <= cac.RECENT_IDS


def test_junk_is_cut_down_or_refused(api, env):
    long = "x" * 5000
    r = send(api, env, [ev("visit", 3, domain=long, url="https://a.com/" + long, title=long, browser="Chrome", seconds=999999999),
                        {"k": "keylog", "t": stamp(1), "text": "secret"},                         # not a kind we keep
                        {"k": "visit", "t": (datetime.now(timezone.utc) + timedelta(days=2)).isoformat(), "domain": "future.com"},
                        {"k": "visit", "t": "not a time", "domain": "bad.com"},
                        ev("file_create", 2, path="C:\\a.txt", name="a.txt", where="somewhere-odd", password="hunter2")], user="viewer")
    assert r.status_code == 200
    assert r.json()["stored"] == 2
    doc = run(env[1].desktop_computer_activity.find_one({"user_id": f"{CO}-viewer", "date": today()}))
    visit = [e for e in doc["events"] if e["k"] == "visit" and len(e["domain"]) > 100][0]
    assert len(visit["domain"]) == 120 and len(visit["url"]) == 300 and len(visit["title"]) == 200 and visit["seconds"] == 86400
    odd = [e for e in doc["events"] if e["k"] == "file_create" and e["name"] == "a.txt"][0]
    assert odd["where"] == "disk" and "password" not in odd
    assert not any(e["k"] == "keylog" for e in doc["events"])


def test_only_your_own_computer_and_your_own_name(api, env):
    me = f"{CO}-viewer"
    # sending as someone else
    r = api.post("/api/desktop/computer-activity", headers=headers(env[2], me),
                 json={"agent_id": "pc-viewer", "user_id": f"{CO}-admin", "events": [ev("lock")]})
    assert r.status_code == 403
    # sending under someone else's computer
    r = send(api, env, [ev("lock", 4)], user="viewer", agent="pc-admin")
    assert r.status_code in (403, 404)
    assert run(env[1].desktop_computer_activity.count_documents({"agent_id": "pc-admin", "user_id": me})) == 0


def test_dropped_counts_and_a_batch_of_nothing(api, env):
    assert send(api, env, [], user="viewer").json() == {"success": True, "stored": 0, "skipped": 0, "refused": 0}
    r = send(api, env, [], user="viewer", dropped={"file_modify": 40, "keylog": 9}, outbox_dropped=5)
    assert r.status_code == 200
    doc = run(env[1].desktop_computer_activity.find_one({"user_id": f"{CO}-viewer", "date": today()}))
    assert doc["dropped"] == {"file_modify": 40, "queue": 5}


def test_the_tracker_shows_the_computer_events_and_totals(api, env):
    admin = headers(env[2], f"{CO}-admin")
    uid = f"{CO}-viewer"
    q = {"date_from": today(), "date_to": today() + "T23:59:59"}
    r = api.get(f"/api/activity/user/{uid}", params={**q, "limit": 500}, headers=admin)
    assert r.status_code == 200, r.text
    rows = r.json()
    kinds = {e["type"] for e in rows}
    assert {"file_create", "folder_create", "file_delete", "web", "idle", "power_on", "lock", "unlock", "print"} <= kinds
    f = [e for e in rows if e["type"] == "file_create" and e["file_name"] == "notice.pdf"][0]
    assert f["where"] == "disk" and f["folder"].endswith("Sharma GST") and f["is_folder"] is False
    usb = [e for e in rows if e["type"] == "file_create" and e["file_name"] == "old.xlsx"][0]
    assert usb["where"] == "usb" and usb["sensitive"] is True
    page = [e for e in rows if e["type"] == "web" and e.get("website") == "gst.gov.in"][0]
    assert page["page_seconds"] == 240 and "duration_seconds" not in page      # the page time must not be added to the hour chart twice
    idle = [e for e in rows if e["type"] == "idle"][0]
    assert idle["idle"] is True and idle["duration_seconds"] == 600
    # totals
    s = api.get("/api/activity/summary", params=q, headers=admin).json()
    mine = {x["user_id"]: x for x in s}[uid]
    assert mine["websites"]["gst.gov.in"] == 240                                # Web focus is no longer empty
    c = mine["computer"]
    assert (c["files_created"], c["folders_created"], c["files_deleted"], c["usb_files"], c["sensitive_files"]) == (3, 1, 1, 1, 1)   # notice.pdf, old.xlsx on the USB drive, and the a.txt from the junk test
    assert (c["idle_breaks"], c["longest_idle"], c["prints"], c["turned_on"], c["left_out"]) == (1, 600, 1, 1, 45)
    # a different day shows nothing
    other = api.get(f"/api/activity/user/{uid}", params={"date_from": "2020-01-01", "date_to": "2020-01-01T23:59:59"}, headers=admin).json()
    assert not any(e["type"] in ("file_create", "idle", "print") for e in other)


def test_a_busy_day_does_not_push_out_the_events_that_matter(api, env):
    """The viewer's day has 5 key events (on, lock, unlock, idle, print) among more than 10. With room for only 6, the
    key ones stay and the small ones (files, pages) give way."""
    uid = f"{CO}-viewer"
    rows = api.get(f"/api/activity/user/{uid}", params={"date_from": today(), "date_to": today() + "T23:59:59", "limit": 6},
                   headers=headers(env[2], f"{CO}-admin")).json()
    assert len(rows) == 6
    assert {"power_on", "lock", "unlock", "idle", "print"} <= {e["type"] for e in rows}


def test_websites_from_the_browser_report_reach_the_page(api, env):
    uid = f"{CO}-viewer"
    run(env[1].desktop_browser.insert_one({"user_id": uid, "company_id": CO, "date": today(),
                                           "topDomains": [{"domain": "www.incometax.gov.in", "seconds": 900}]}))
    s = api.get("/api/activity/summary", params={"date_from": today(), "date_to": today() + "T23:59:59"},
                headers=headers(env[2], f"{CO}-admin")).json()
    assert {x["user_id"]: x for x in s}[uid]["websites"]["incometax.gov.in"] == 900


def test_what_the_firm_has_not_switched_on_is_not_kept(api, env):
    """The second lock: even if a computer sends folders, printing or titles, they are not kept unless the firm's rule allows."""
    run(env[1].desktop_policies.update_one({"company_id": CO, "scope": "default"},
                                           {"$set": {"values": {"track_files": False, "track_security": True, "track_titles": False, "track_browser": False}}}))
    try:
        r = send(api, env, [ev("file_create", 3, path="C:/x/off.txt", name="off.txt", where="disk"),
                            ev("print", 3, document="Off.pdf", printer="HP"),
                            ev("visit", 3, domain="off.example", url="https://off.example/", title="Secret title", seconds=5),
                            ev("app_focus", 3, app="Microsoft Word", group="Microsoft Office", title="Private document.docx - Word", seconds=60)],
                 user="admin", agent="pc-admin")
        assert r.json()["stored"] == 2 and r.json()["refused"] == 2           # the file and the website are refused
        doc = run(env[1].desktop_computer_activity.find_one({"user_id": f"{CO}-admin", "date": today()}))
        names = {e.get("name") or e.get("document") or e.get("app") for e in doc["events"]}
        assert {"Off.pdf", "Microsoft Word"} <= names and "off.txt" not in names and "off.example" not in {e.get("domain") for e in doc["events"]}
        word = [e for e in doc["events"] if e.get("app") == "Microsoft Word"][0]
        assert "title" not in word                                              # titles are off
    finally:
        run(env[1].desktop_policies.update_one({"company_id": CO, "scope": "default"},
                                               {"$set": {"values": {"track_files": True, "track_security": True, "track_titles": True}}}))


def test_the_new_rules_and_notice():
    from backend import desktop_agent_control as ctl
    for k in ("track_files", "track_security", "track_titles"):
        assert ctl.DEFAULT_POLICY[k] is False                                # nothing new is recorded until an Admin turns it on
        assert k in ctl.PolicyUpdate.model_fields
        assert ctl.clean_policy({k: True})[k] is True
        assert ctl.merge_policy({k: True})[k] is True
    assert any("If your firm turns it on" in p and "folders and files" in p for p in ctl.CONSENT_TEXT["points"])
    assert any("keylogging" in p for p in ctl.CONSENT_TEXT["points"])        # the promise stays
    # Same notice version as before: nobody who accepted it is asked again, because nothing new is on by itself.
    assert ctl.CONSENT_TEXT["version"] == ctl.CONSENT_VERSION == "1"

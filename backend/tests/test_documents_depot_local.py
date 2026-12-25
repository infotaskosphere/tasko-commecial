"""Documents Depot answered from an office computer's own folder (an SSD), through the Taskosphere Agent.

Covers: the agent sharing a folder, an Admin choosing that computer and a client's sub-folder, automatic and staff sends,
the computer being off (requests wait, then go when it is back, or go back to staff after 3 days), a file moved or deleted,
Admin-only files, other clients' files and other firms never reachable."""
import base64
import time
from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402

from backend import documents_depot as dd  # noqa: E402
from backend import documents_depot_local as dl  # noqa: E402
from backend.tenant_runtime import reset_authenticated_company, set_authenticated_company  # noqa: E402
from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

CO, CO2 = "lsx", "lsy"
GROUP = "120363000000000071@g.us"
SESSION = "wa_local_session"
AGENT, AGENT2 = "agent-office-ssd", "agent-other-firm"
STAFF_AGENT = "agent-staff-desk"

FILES = [
    {"rel": "Sharma Traders/KYC/PAN Card - Sharma Traders.pdf", "size": 2000, "mtime": "2026-01-01T00:00:00Z"},
    {"rel": "Sharma Traders/GST/Returns/GSTR3B Oct 2025.pdf", "size": 3000, "mtime": "2026-01-01T00:00:00Z"},
    {"rel": "Sharma Traders/GST/Returns/GSTR3B Nov 2025.pdf", "size": 3000, "mtime": "2026-01-01T00:00:00Z"},
    {"rel": "Sharma Traders/Restricted/Udyam Certificate.pdf", "size": 1000, "mtime": "2026-01-01T00:00:00Z"},
    {"rel": "Sharma Traders/IT/ITR 2024-25 Acknowledgement.pdf", "size": 40 * 1024 * 1024, "mtime": "2026-01-01T00:00:00Z"},
    {"rel": "Mehta Exports/KYC/PAN Card - Mehta.pdf", "size": 2000, "mtime": "2026-01-01T00:00:00Z"},
    {"rel": "../outside.pdf", "size": 1, "mtime": None},
    {"rel": "C:/Windows/secret.pdf", "size": 1, "mtime": None},
]


class FakeWhatsApp:
    def __init__(self):
        self.media, self.text = [], []

    def install(self, mp):
        import backend.whatsapp_integration as wi

        async def media(path, payload, *a, **k):
            self.media.append((payload["sessionId"], payload["to"], payload["filename"], base64.b64decode(payload["base64"])))
            return {"success": True, "messageId": f"out{len(self.media)}"}

        async def text(path, payload, *a, **k):
            self.text.append((payload["sessionId"], payload["to"], payload["message"]))
            return {"success": True, "messageId": f"t{len(self.text)}"}

        async def sendable(user, session_id):
            return session_id
        mp.setattr(wi, "_bridge_post_large", media)
        mp.setattr(wi, "_bridge_post", text)
        mp.setattr(wi, "resolve_sendable_session", sendable)


@pytest.fixture(autouse=True)
def _office_open(monkeypatch):
    monkeypatch.setattr(dd, "in_office", lambda g, now=None: True)
    monkeypatch.setitem(dd.DEFAULT_GUIDE, "auto_post_new", False)


@pytest.fixture(scope="module")
def env():
    with swapped_database("documents_depot_local") as e:
        raw = e[1]
        for co, name in ((CO, "Local Depot Co"), (CO2, "Other Local Firm")):
            seed_company(raw, co, name)
            mods = ["finix", "records", "taskosphere", "clientsync"]
            run(raw.commercial_licenses.update_one({"customer_id": co}, {"$set": {"modules": mods, "licensed_modules": mods}}))
        run(raw.users.update_one({"id": f"{CO}-viewer"}, {"$set": {"permissions": {}}}))
        run(raw.clients.insert_many([
            {"id": "lc1", "company_id": CO, "company_name": "Sharma Traders Pvt Ltd",
             "contact_persons": [{"name": "Ramesh Sharma", "phone": "+91 98250 11111"}]},
        ]))
        run(raw.whatsapp_hub_contacts.insert_one({"company_id": CO, "jid": GROUP, "display_name": "Sharma Traders", "is_group": True, "session_id": SESSION}))
        # the office computer runs the agent for the staff member; another firm has its own computer
        run(raw.desktop_agents.insert_many([
            # the office computer is connected to the Admin; a staff member's desk computer only tracks activity
            {"agent_id": AGENT, "user_id": f"{CO}-admin", "company_id": CO, "machine_name": "OFFICE-SSD-PC"},
            {"agent_id": STAFF_AGENT, "user_id": f"{CO}-viewer", "company_id": CO, "machine_name": "STAFF-DESK-PC"},
            {"agent_id": AGENT2, "user_id": f"{CO2}-viewer", "company_id": CO2, "machine_name": "OTHER-PC"},
        ]))
        yield e


@pytest.fixture(scope="module")
def api(env):
    return TestClient(env[0], raise_server_exceptions=False)


@pytest.fixture()
def wa(monkeypatch):
    f = FakeWhatsApp()
    f.install(monkeypatch)
    return f


def H(env, who="admin", co=CO):
    return headers(env[2], f"{co}-{who}")


def AG(env):
    """The agent's own credential on the office computer: it is connected to the Admin."""
    return H(env, "admin")


def feed(text, mid=None):
    tok = set_authenticated_company(CO)
    try:
        return run(dd.handle_group_message(session_id=SESSION, jid=GROUP, message_id=mid or f"m{time.time_ns()}", sender_phone="9825011111",
                                           sender_name="Ramesh Sharma", text=text, group_subject="Sharma Traders"))
    finally:
        reset_authenticated_company(tok)


def share(api, env, files=FILES, folder="D:\\Clients"):
    r = api.post("/api/desktop/depot-share/index", json={"agent_id": AGENT, "folder_label": folder, "files": files, "capped": False}, headers=AG(env))
    assert r.status_code == 200, r.text
    return r.json()


def poll(api, env, agent=AGENT, hdr=None, sharing=1):
    r = api.get(f"/api/desktop/depot-share/poll?agent_id={agent}&sharing={sharing}", headers=hdr or AG(env))
    return r


def upload(api, env, fetch_id, data=b"%PDF-from-ssd"):
    return api.post(f"/api/desktop/depot-share/upload/{fetch_id}", json={"agent_id": AGENT, "name": "x.pdf", "data_b64": base64.b64encode(data).decode()},
                    headers=AG(env))


def set_seen(env, minutes_ago):
    at = (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).isoformat()
    run(env[1].depot_local_computers.update_one({"agent_id": AGENT}, {"$set": {"last_seen": at}}))


def req_doc(env, rid):
    return run(env[1].depot_requests.find_one({"id": rid}, {"_id": 0}))


# ───────────────────────── setting up ─────────────────────────

def test_agent_shares_a_folder_and_bad_paths_are_dropped(api, env):
    out = share(api, env)
    assert out == {"success": True, "files": 6, "sharing": True}          # "../" and "C:/" never stored
    rels = {f["rel"] for f in run(env[1].depot_local_files.find({}, {"_id": 0}).to_list(50))}
    assert "../outside.pdf" not in rels and not any(r.startswith("C:") for r in rels)
    # The first computer to share is chosen as the office computer by itself.
    assert api.get("/api/documents-depot/local", headers=H(env)).json()["selected_agent_id"] == AGENT


def test_only_an_admin_chooses_the_office_computer(api, env):
    lst = api.get("/api/documents-depot/local", headers=H(env)).json()
    comp = next(c for c in lst["computers"] if c["agent_id"] == AGENT)
    assert comp["sharing"] and comp["online"] and comp["file_count"] == 6 and comp["machine_name"] == "OFFICE-SSD-PC"
    assert api.put("/api/documents-depot/local", json={"agent_id": AGENT}, headers=H(env, "viewer")).status_code == 403
    assert api.put("/api/documents-depot/local", json={"agent_id": "no-such-pc"}, headers=H(env)).status_code == 404
    assert api.put("/api/documents-depot/local", json={"agent_id": AGENT}, headers=H(env)).status_code == 200


def test_client_folder_is_picked_from_the_office_computer(api, env):
    folders = api.get("/api/documents-depot/local/folders", headers=H(env)).json()["items"]
    names = [f["folder"] for f in folders]
    assert "Sharma Traders" in names and "Mehta Exports" in names and "Sharma Traders/GST" in names
    g = api.post("/api/documents-depot/groups", json={"group_jid": GROUP, "client_id": "lc1", "requesters": [{"name": "Ramesh", "phone": "9825011111"}]},
                 headers=H(env))
    assert g.status_code == 201, g.text
    gid = g.json()["id"]
    assert api.put(f"/api/documents-depot/groups/{gid}/source", json={"source": "local", "local_folder": "No Such Client"}, headers=H(env)).status_code == 404
    assert api.put(f"/api/documents-depot/groups/{gid}/source", json={"source": "local", "local_folder": "../Mehta"}, headers=H(env)).status_code == 400
    r = api.put(f"/api/documents-depot/groups/{gid}/source", json={"source": "local", "local_folder": "Sharma Traders"}, headers=H(env))
    assert r.status_code == 200 and r.json()["local_folder"] == "Sharma Traders"
    folder = api.get(f"/api/documents-depot/groups/{gid}/folder", headers=H(env)).json()
    assert folder["status"] == "found" and folder["files"] == 5 and folder["source"] == "local" and folder["computer_online"] is True


# ───────────────────────── sending from the SSD ─────────────────────────

def test_automatic_send_comes_from_the_ssd(api, env, wa):
    req = feed("please send PAN card")
    doc = req_doc(env, req["id"])
    assert doc["status"] == "pending" and doc["fetching"]["name"] == "PAN Card - Sharma Traders.pdf"
    got = poll(api, env).json()["fetches"]
    assert [f["rel"] for f in got] == ["Sharma Traders/KYC/PAN Card - Sharma Traders.pdf"]
    assert poll(api, env).json()["fetches"] == []                          # handed out once
    assert upload(api, env, got[0]["id"]).json() == {"success": True}
    assert wa.media[-1][:3] == (SESSION, GROUP, "PAN Card - Sharma Traders.pdf") and wa.media[-1][3] == b"%PDF-from-ssd"
    doc = req_doc(env, req["id"])
    assert doc["status"] == "auto_sent" and doc["sent_file"]["source"] == "local" and doc["fetching"] is None
    assert upload(api, env, got[0]["id"]).json()["success"] is False        # never sent twice


def test_other_clients_files_and_admin_only_files_are_refused(api, env, wa):
    req = feed("GSTR-3B for October 2025 please")
    other = dl.file_id_for(AGENT, "Mehta Exports/KYC/PAN Card - Mehta.pdf")
    r = api.post(f"/api/documents-depot/requests/{req['id']}/send", json={"file_id": other}, headers=H(env))
    assert r.status_code == 403
    restricted = dl.file_id_for(AGENT, "Sharma Traders/Restricted/Udyam Certificate.pdf")
    assert api.post(f"/api/documents-depot/requests/{req['id']}/send", json={"file_id": restricted}, headers=H(env, "viewer")).status_code == 403
    big = dl.file_id_for(AGENT, "Sharma Traders/IT/ITR 2024-25 Acknowledgement.pdf")
    assert api.post(f"/api/documents-depot/requests/{req['id']}/send", json={"file_id": big}, headers=H(env)).status_code == 413
    found = api.get(f"/api/documents-depot/requests/{req['id']}/search?q=gstr3b", headers=H(env)).json()["items"]
    assert {f["name"] for f in found} == {"GSTR3B Oct 2025.pdf", "GSTR3B Nov 2025.pdf"}


# ───────────────────────── the computer or SSD is off ─────────────────────────

def test_computer_off_the_request_waits_and_goes_when_it_is_back(api, env, wa):
    set_seen(env, 30)                                                     # computer off for half an hour
    req = feed("GSTR3B Nov 2025 send karo")
    oct_id = dl.file_id_for(AGENT, "Sharma Traders/GST/Returns/GSTR3B Nov 2025.pdf")
    r = api.post(f"/api/documents-depot/requests/{req['id']}/send", json={"file_id": oct_id}, headers=H(env, "viewer"))
    assert r.status_code == 200 and r.json()["status"] == "fetching"
    lst = api.get("/api/documents-depot/requests", headers=H(env)).json()
    assert lst["office_computer"]["online"] is False
    row = next(i for i in lst["items"] if i["id"] == req["id"])
    assert row["fetching"]["name"] == "GSTR3B Nov 2025.pdf"
    # pressing Send again while it waits does not queue a second copy
    assert api.post(f"/api/documents-depot/requests/{req['id']}/send", json={"file_id": oct_id}, headers=H(env)).status_code == 409
    sent_before = len(wa.media)
    # computer comes back: the agent's next check picks it up and it goes to the group
    got = poll(api, env).json()["fetches"]
    assert len(got) == 1 and upload(api, env, got[0]["id"]).json()["success"] is True
    assert len(wa.media) == sent_before + 1 and wa.media[-1][2] == "GSTR3B Nov 2025.pdf"
    assert req_doc(env, req["id"])["status"] == "sent"
    assert api.get("/api/documents-depot/local", headers=H(env)).json()["computers"][0]["online"] is True


def test_computer_off_for_days_gives_the_request_back_to_staff(api, env, wa):
    req = feed("GSTR3B October 2025 please")
    fid = dl.file_id_for(AGENT, "Sharma Traders/GST/Returns/GSTR3B Oct 2025.pdf")
    assert api.post(f"/api/documents-depot/requests/{req['id']}/send", json={"file_id": fid}, headers=H(env)).json()["status"] == "fetching"
    old = (datetime.now(timezone.utc) - timedelta(days=4)).isoformat()
    run(env[1].depot_local_fetches.update_one({"request_id": req["id"]}, {"$set": {"created_at": old}}))
    api.get("/api/documents-depot/requests", headers=H(env))               # any use of the Depot tidies up
    doc = req_doc(env, req["id"])
    assert doc["status"] == "pending" and doc["fetching"] is None and doc["note"] == "computer_offline"
    # staff can try again later
    assert api.post(f"/api/documents-depot/requests/{req['id']}/send", json={"file_id": fid}, headers=H(env)).json()["status"] == "fetching"
    got = poll(api, env).json()["fetches"]
    assert upload(api, env, got[0]["id"]).json()["success"] is True


def test_file_moved_or_ssd_unplugged_goes_back_to_staff(api, env, wa):
    req = feed("GSTR3B October 2025 again please")
    fid = dl.file_id_for(AGENT, "Sharma Traders/GST/Returns/GSTR3B Oct 2025.pdf")
    api.post(f"/api/documents-depot/requests/{req['id']}/send", json={"file_id": fid}, headers=H(env))
    got = poll(api, env).json()["fetches"]
    r = api.post(f"/api/desktop/depot-share/fail/{got[0]['id']}", json={"agent_id": AGENT, "message": "The drive is not connected."}, headers=AG(env))
    assert r.status_code == 200
    doc = req_doc(env, req["id"])
    assert doc["status"] == "pending" and doc["note"] == "local_failed" and "drive is not connected" in doc["local_error"]


def test_ignoring_a_waiting_request_cancels_the_fetch(api, env, wa):
    req = feed("send GSTR3B Nov 2025")
    fid = dl.file_id_for(AGENT, "Sharma Traders/GST/Returns/GSTR3B Nov 2025.pdf")
    api.post(f"/api/documents-depot/requests/{req['id']}/send", json={"file_id": fid}, headers=H(env))
    fetch = run(env[1].depot_local_fetches.find_one({"request_id": req["id"]}, {"_id": 0}))
    assert api.post(f"/api/documents-depot/requests/{req['id']}/ignore", headers=H(env)).status_code == 200
    before = len(wa.media)
    assert upload(api, env, fetch["id"]).json()["success"] is False
    assert len(wa.media) == before


def test_upload_bigger_than_allowed_is_refused(api, env, wa):
    req = feed("send GSTR3B Nov 2025 copy")
    fid = dl.file_id_for(AGENT, "Sharma Traders/GST/Returns/GSTR3B Nov 2025.pdf")
    api.post(f"/api/documents-depot/requests/{req['id']}/send", json={"file_id": fid}, headers=H(env))
    got = poll(api, env).json()["fetches"]
    run(env[1].depot_local_fetches.update_one({"id": got[0]["id"]}, {"$set": {"max_bytes": 10}}))
    assert upload(api, env, got[0]["id"], data=b"x" * 500).status_code == 413
    assert req_doc(env, req["id"])["note"] == "local_failed"


# ───────────────────────── isolation ─────────────────────────

def test_another_firm_cannot_use_this_computer(api, env):
    other = headers(env[2], f"{CO2}-viewer")
    assert poll(api, env, agent=AGENT, hdr=other).status_code == 404
    assert api.post("/api/desktop/depot-share/index", json={"agent_id": AGENT, "folder_label": "X:\\", "files": []}, headers=other).status_code == 404
    assert api.get("/api/documents-depot/local", headers=headers(env[2], f"{CO2}-admin")).json()["computers"] == []


def test_stopping_sharing_on_the_computer_stops_the_depot_using_it(api, env, wa):
    share(api, env, files=[], folder="")
    comp = api.get("/api/documents-depot/local", headers=H(env)).json()["computers"][0]
    assert comp["sharing"] is False and comp["file_count"] == 0
    req = feed("please send PAN card now")
    assert req_doc(env, req["id"])["note"] == "local_not_shared" and not req_doc(env, req["id"]).get("fetching")
    share(api, env)                                                        # shared again for any later test


# ───────────────────────── only an Admin's computer shares ─────────────────────────

def test_a_staff_computer_cannot_share_and_only_tracks_activity(api, env):
    staff = H(env, "viewer")
    r = api.post("/api/desktop/depot-share/index", json={"agent_id": STAFF_AGENT, "folder_label": "D:\\Staff", "files": FILES[:2]}, headers=staff)
    assert r.status_code == 403 and "Admin" in r.json()["detail"]
    assert run(env[1].depot_local_files.count_documents({"agent_id": STAFF_AGENT})) == 0
    p = api.get(f"/api/desktop/depot-share/poll?agent_id={STAFF_AGENT}&sharing=1", headers=staff).json()
    assert p == {"success": True, "fetches": [], "share_allowed": False}
    assert all(c["agent_id"] != STAFF_AGENT for c in api.get("/api/documents-depot/local", headers=H(env)).json()["computers"])
    assert api.put("/api/documents-depot/local", json={"agent_id": STAFF_AGENT}, headers=H(env)).status_code in (404, 409)
    assert api.get(f"/api/desktop/depot-share/poll?agent_id={AGENT}&sharing=1", headers=AG(env)).json()["share_allowed"] is True


def test_a_computer_whose_admin_is_demoted_stops_sharing(api, env, wa):
    share(api, env)
    from backend import auth_cache
    # what the Users page does when an Admin is made staff (it also clears the sign-in cache)
    run(env[1].users.update_one({"id": f"{CO}-admin"}, {"$set": {"role": "staff", "identity_type": "licensee_user"}}))
    auth_cache.clear()
    try:
        dep = env[2]
        p = api.get(f"/api/desktop/depot-share/poll?agent_id={AGENT}&sharing=1", headers=headers(dep, f"{CO}-admin"))
        assert p.status_code == 200                      # the demotion is seen on the next check-in
        assert p.json()["share_allowed"] is False
        assert run(env[1].depot_local_files.count_documents({"agent_id": AGENT})) == 0
        req = feed("please send PAN card again")
        assert req_doc(env, req["id"])["note"] == "local_not_admin"
    finally:
        run(env[1].users.update_one({"id": f"{CO}-admin"}, {"$set": {"role": "admin", "identity_type": "licensee_admin"}}))
        auth_cache.clear()


def test_a_big_folder_comes_in_parts_and_every_client_folder_shows(api, env):
    """E:\\Clients had more than 20,000 files: the list stopped part-way through the clients. Now the app sends every
    folder and the files in parts, and the picker finds clients after the first 200 folders."""
    folders = [{"rel": f"Client {i:04d}", "files": 3} for i in range(1500)] + [{"rel": "Zeta Traders/GST", "files": 2}, {"rel": "Zeta Traders", "files": 2}]
    part0 = [{"rel": "Client 0000/a.pdf", "size": 1, "mtime": "2026-01-01T00:00:00Z"}]
    part1 = [{"rel": "Zeta Traders/GST/b.pdf", "size": 1, "mtime": "2026-01-01T00:00:00Z"}]
    for i, files in enumerate((part0, part1)):
        r = api.post("/api/desktop/depot-share/index", json={"agent_id": AGENT, "folder_label": "E:\\Clients", "files": files, "capped": False,
                                                             "part": i, "parts": 2, "folders": folders if i == 0 else []}, headers=AG(env))
        assert r.status_code == 200, r.text
    comp = run(env[1].depot_local_computers.find_one({"agent_id": AGENT}))
    assert comp["file_count"] == 2                                   # both parts kept
    out = api.get("/api/documents-depot/local/folders", headers=H(env)).json()
    assert out["total"] == 1502 and len(out["items"]) == 1000
    found = api.get("/api/documents-depot/local/folders", params={"q": "zeta"}, headers=H(env)).json()["items"]
    assert [f["folder"] for f in found] == ["Zeta Traders", "Zeta Traders/GST"]


def test_only_changed_files_are_sent_after_the_whole_list(api, env):
    """A big folder is sent whole once; after that, a new or deleted file sends just that file (sending 147,000 files
    every few minutes slowed the server for everyone)."""
    share(api, env)
    before = run(env[1].depot_local_computers.find_one({"agent_id": AGENT}))["file_count"]
    new = {"rel": "Sharma Traders/GST/new-return.pdf", "size": 5, "mtime": "2026-12-21T00:00:00Z"}
    gone = run(env[1].depot_local_files.find_one({"agent_id": AGENT}))["rel"]
    r = api.post("/api/desktop/depot-share/index-changes", json={"agent_id": AGENT, "folder_label": "D:\\Clients", "upsert": [new],
                                                                 "remove": [gone], "expect_count": before}, headers=AG(env))
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["changed"] == 1 and out["removed"] == 1 and out["files"] == before and out["want_index"] is False
    rels = {f["rel"] for f in run(env[1].depot_local_files.find({"agent_id": AGENT}, {"_id": 0}).to_list(100))}
    assert new["rel"] in rels and gone not in rels
    # Counts that disagree, or another folder: the app is asked for the whole list once.
    assert api.post("/api/desktop/depot-share/index-changes", json={"agent_id": AGENT, "folder_label": "D:\\Clients", "expect_count": before + 9},
                    headers=AG(env)).json()["want_index"] is True
    assert api.post("/api/desktop/depot-share/index-changes", json={"agent_id": AGENT, "folder_label": "E:\\Other"},
                    headers=AG(env)).json()["want_index"] is True


def test_whatsapp_media_moves_to_the_office_computer_and_comes_back_when_opened(api, env):
    """The database is small: WhatsApp photos go to the office computer, and are removed from the database only once
    the computer has an exact copy. Opening one later asks the computer to send it up."""
    import hashlib
    from backend import file_store, whatsapp_hub

    share(api, env)
    api.put("/api/documents-depot/local", json={"agent_id": AGENT}, headers=H(env))
    data = b"\x89PNG photo from the client"
    name = "wa_local_session__MSGPHOTO1.png"
    tok = set_authenticated_company(CO)
    try:
        run(file_store.put_file(data, name=name, content_type="image/png", company_id=CO, kind="wa_media", session_id=SESSION, message_id="MSGPHOTO1"))
        run(env[1].whatsapp_hub_messages.insert_one({"company_id": CO, "session_id": SESSION, "message_id": "MSGPHOTO1",
                                                    "media_ref": {"name": name, "mime": "image/png", "size": len(data)}}))
    finally:
        reset_authenticated_company(tok)
    out = poll(api, env).json()
    assert [m["name"] for m in out.get("media_out", [])] == [name]
    # Only the office computer may take it.
    assert api.get(f"/api/desktop/depot-share/media/{name}?agent_id={STAFF_AGENT}", headers=H(env, "viewer")).status_code in (403, 404)
    got = api.get(f"/api/desktop/depot-share/media/{name}?agent_id={AGENT}", headers=AG(env))
    assert got.status_code == 200 and got.content == data
    sha = hashlib.sha256(data).hexdigest()
    # A damaged copy is refused and nothing is removed.
    bad = api.post(f"/api/desktop/depot-share/media/{name}/kept", json={"agent_id": AGENT, "sha256": "0" * 64}, headers=AG(env))
    assert bad.status_code == 409
    ok = api.post(f"/api/desktop/depot-share/media/{name}/kept", json={"agent_id": AGENT, "sha256": sha}, headers=AG(env))
    assert ok.status_code == 200 and ok.json()["removed"] is True
    assert poll(api, env).json()["media_out"] == []
    msg = run(env[1].whatsapp_hub_messages.find_one({"message_id": "MSGPHOTO1"}))
    assert msg["media_ref"]["where"] == "computer"
    # Someone opens the photo: the computer is asked, sends it up, and it is shown.
    tok = set_authenticated_company(CO)
    try:
        assert run(file_store.get_file(name, company_id=CO, kind="wa_media")) is None
        from backend.dependencies import db as tdb
        run(tdb.wa_media_requests.update_one({"name": name}, {"$set": {"name": name, "status": "waiting"}}, upsert=True))
    finally:
        reset_authenticated_company(tok)
    assert poll(api, env).json()["media_in"] == [name]
    import base64
    up = api.post(f"/api/desktop/depot-share/media/{name}/upload", json={"agent_id": AGENT, "data_b64": base64.b64encode(data).decode(),
                                                                       "content_type": "image/png"}, headers=AG(env))
    assert up.status_code == 200, up.text
    run(env[1].whatsapp_sessions.update_one({"session_id": SESSION}, {"$set": {"session_id": SESSION, "company_id": CO}}, upsert=True))
    url = whatsapp_hub._signed_media_url(SESSION, name)
    shown = api.get("/api" + url)
    assert shown.status_code == 200 and shown.content == data


def test_whatsapp_chats_older_than_7_days_move_to_the_office_computer_and_come_back(api, env):
    """Old messages leave the database only once the office computer confirms it kept them; scrolling up asks for them."""
    import asyncio
    from bson import ObjectId
    from backend import desktop_wa_archive as wa

    share(api, env)
    api.put("/api/documents-depot/local", json={"agent_id": AGENT}, headers=H(env))
    jid = "919800000001@s.whatsapp.net"
    old = datetime.now(timezone.utc) - timedelta(days=8)
    o1, o2, star, new = ObjectId(), ObjectId(), ObjectId(), ObjectId()
    run(env[1].whatsapp_hub_messages.insert_many([
        {"_id": o1, "company_id": CO, "jid": jid, "body": "old one", "timestamp": old, "direction": "in"},
        {"_id": o2, "company_id": CO, "jid": jid, "body": "old two", "timestamp": old + timedelta(minutes=1), "direction": "out"},
        {"_id": star, "company_id": CO, "jid": jid, "body": "starred", "timestamp": old, "starred": True},
        {"_id": new, "company_id": CO, "jid": jid, "body": "today", "timestamp": datetime.now(timezone.utc)},
        {"_id": ObjectId(), "company_id": CO, "jid": jid, "body": "six days ago", "timestamp": datetime.now(timezone.utc) - timedelta(days=6)},
    ]))
    # Only the office computer may take them.
    refused = api.get(f"/api/desktop/wa-archive/batch?agent_id={STAFF_AGENT}", headers=H(env, "viewer"))
    assert refused.status_code == 404 or (refused.json()["success"] is False and "messages" not in refused.json())
    batch = api.get(f"/api/desktop/wa-archive/batch?agent_id={AGENT}", headers=AG(env)).json()
    assert [m["body"] for m in batch["messages"]] == ["old one", "old two"]          # not starred, not recent
    kept = api.post("/api/desktop/wa-archive/kept", json={"agent_id": AGENT, "ids": [str(o1)]}, headers=AG(env)).json()
    assert kept["removed"] == 1
    left = {m["body"] for m in run(env[1].whatsapp_hub_messages.find({"jid": jid}).to_list(10))}
    assert left == {"old two", "starred", "today", "six days ago"}                                    # only what the computer confirmed
    tok = set_authenticated_company(CO)
    try:
        assert run(wa.has_older(jid))

        async def computer_answers():
            for _ in range(20):
                await asyncio.sleep(0.3)
                ask = await env[1].wa_chat_requests.find_one({"status": "waiting"})
                if ask:
                    await env[1].wa_chat_requests.update_one({"id": ask["id"]}, {"$set": {"status": "done", "more": False, "messages": [
                        {"_id": str(o1), "jid": jid, "body": "old one", "timestamp": old.isoformat()}]}})
                    return

        async def both():
            return await asyncio.gather(wa.older_from_computer(jid, str(o2), 50, wait_seconds=8), computer_answers())

        msgs, more = run(both())[0]
        assert [m["body"] for m in msgs] == ["old one"] and more is False
        assert isinstance(msgs[0]["_id"], ObjectId) and msgs[0]["timestamp"].year == old.year
        run(wa.forget_chat(jid))                                                       # chat deleted: the computer is told
        assert not run(wa.has_older(jid))
    finally:
        reset_authenticated_company(tok)
    work = api.get(f"/api/desktop/wa-archive/work?agent_id={AGENT}", headers=AG(env)).json()
    assert work["forget"] == [jid]

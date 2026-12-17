"""Client Portal Auto-connect: reads folder names, matches clients, connects only what is ticked, never overwrites."""
import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402

from backend import client_portal_autoconnect as ac  # noqa: E402
from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

CO, CO2 = "acx", "acy"
FOLDERS = [
    {"id": "f_ganesh", "name": "Shree Ganesh Traders"},
    {"id": "f_patel", "name": "PATEL HARDWARE"},
    {"id": "f_mehta", "name": "Mehta and Sons"},
    {"id": "f_kiran", "name": "Kiran Textiles"},
    {"id": "f_desai1", "name": "Desai Chemical (2024)"},
    {"id": "f_desai2", "name": "Desai Chemicals Old"},
    {"id": "f_jai", "name": "Jai Ambe Enterprise"},
    {"id": "f_omsai", "name": "OM SAI ENGG"},
    {"id": "f_used", "name": "Already Linked Co"},
    {"id": "f_extra", "name": "Totally Unknown Firm"},
]
CLIENTS = [
    ("c_ganesh", "Shree Ganesh Traders Pvt Ltd"), ("c_patel", "Patel Hardware"), ("c_mehta", "Mehta & Sons"),
    ("c_kiran", "Kiran Textiles LLP"), ("c_desai", "Desai Chemicals Pvt Ltd"), ("c_jay", "Jay Ambe Enterprises"),
    ("c_omsai", "Om Sai Engineering"), ("c_nofolder", "Nobody Has A Folder For Me"),
]


@pytest.fixture(scope="module")
def env():
    with swapped_database("portal_autoconnect") as e:
        raw = e[1]
        for co, name in ((CO, "AC Co"), (CO2, "Other Firm")):
            seed_company(raw, co, name)
            mods = ["finix", "taskosphere", "records"]
            run(raw.commercial_licenses.update_one({"customer_id": co}, {"$set": {"modules": mods, "licensed_modules": mods}}))
        for cid, nm in CLIENTS:
            run(raw.clients.insert_one({"id": cid, "company_id": CO, "company_name": nm}))
        run(raw.clients.insert_one({"id": "c_used", "company_id": CO, "company_name": "Already Linked Co", "drive_folder_id": "f_used", "drive_folder_name": "Already Linked Co"}))
        run(raw.clients.insert_one({"id": "other1", "company_id": CO2, "company_name": "Shree Ganesh Traders"}))
        run(raw.client_portal_users.insert_one({"id": "pu1", "company_id": CO, "client_id": "c_ganesh", "email": "g@x.test"}))
        yield e


@pytest.fixture()
def api(env, monkeypatch):
    monkeypatch.setattr(ac, "_list_child_folders_sync", lambda root: [dict(f) for f in FOLDERS])
    monkeypatch.setattr(ac, "_folder_name_sync", lambda fid: "Clients")
    return TestClient(env[0], raise_server_exceptions=False)


def H(env, who="admin", co=CO):
    return headers(env[2], f"{co}-{who}")


# ── pure matching ───────────────────────────────────────────────────────────

def test_names_compare_ignoring_pvt_ltd_llp_ampersand_and_case():
    assert ac.norm_name("Mehta & Sons") == ac.norm_name("MEHTA and SONS") == "mehta and sons"
    assert ac.norm_name("Kiran Textiles LLP") == ac.norm_name("kiran textiles")
    assert ac.norm_name("Sharma Traders Pvt. Ltd.") == "sharma traders"
    assert ac.norm_name("Desai Chemical (2024)") == "desai chemical"


def test_close_names_score_high_and_unrelated_low():
    assert ac.score("om sai engineering", "om sai engg") >= 0.85
    assert ac.score("jay ambe enterprises", "jai ambe enterprise") >= 0.85
    assert ac.score("kiran textiles", "bharat agro") < 0.5


def test_matching_puts_each_client_in_one_list_only():
    clients = [{"id": i, "name": n} for i, n in CLIENTS]
    r = ac.match_clients_to_folders(clients, [f for f in FOLDERS if f["id"] != "f_used"])
    ready = {x["client_id"]: x["folder_id"] for x in r["ready"]}
    assert ready == {"c_ganesh": "f_ganesh", "c_patel": "f_patel", "c_mehta": "f_mehta", "c_kiran": "f_kiran"}
    chk = {x["client_id"]: x for x in r["check"]}
    assert set(chk) == {"c_desai", "c_jay", "c_omsai"}
    assert chk["c_desai"]["reason"] == "Two similar folders" and len(chk["c_desai"]["options"]) == 2
    assert chk["c_jay"]["reason"] == "Spelled differently" and chk["c_jay"]["options"][0]["folder_id"] == "f_jai"
    assert chk["c_omsai"]["reason"] == "Short name"
    assert [x["client_id"] for x in r["no_folder"]] == ["c_nofolder"]
    assert [x["folder_id"] for x in r["not_in_clients"]] == ["f_extra"]
    both = set(ready) | set(chk) | {x["client_id"] for x in r["no_folder"]}
    assert both == {i for i, _ in CLIENTS}


def test_two_folders_with_the_same_name_never_auto_pick():
    r = ac.match_clients_to_folders([{"id": "c", "name": "Acme Pvt Ltd"}], [{"id": "a", "name": "Acme"}, {"id": "b", "name": "ACME Ltd"}])
    assert r["ready"] == [] and r["check"][0]["reason"] == "Two similar folders" and len(r["check"][0]["options"]) == 2


def test_two_clients_with_the_same_name_never_auto_pick():
    r = ac.match_clients_to_folders([{"id": "c1", "name": "Acme"}, {"id": "c2", "name": "Acme Ltd"}], [{"id": "a", "name": "Acme"}])
    assert r["ready"] == [] and {x["client_id"] for x in r["check"]} == {"c1", "c2"}


def test_big_lists_finish_quickly():
    import time
    clients = [{"id": f"c{i}", "name": f"Client Number {i} Traders"} for i in range(3000)]
    folders = [{"id": f"f{i}", "name": f"Client Number {i} Traders"} for i in range(3000)]
    t = time.time()
    r = ac.match_clients_to_folders(clients, folders)
    assert len(r["ready"]) == 3000 and time.time() - t < 10


# ── scan ────────────────────────────────────────────────────────────────────

def test_scan_reads_only_and_counts(api, env):
    before = run(env[1].clients.find({"company_id": CO}).to_list(100))
    r = api.get("/api/client-portal/auto-connect/scan", params={"root_folder": "https://drive.google.com/drive/folders/ROOT1?usp=sharing"}, headers=H(env))
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["root"] == {"id": "ROOT1", "name": "Clients"}
    assert d["folder_count"] == 10 and d["client_count"] == 9 and d["already_connected"] == 1
    assert len(d["ready"]) == 4 and len(d["check"]) == 3 and len(d["no_folder"]) == 1
    # the folder that is already linked to a client is not offered again, and not called "not in client list"
    assert [x["folder_id"] for x in d["not_in_clients"]] == ["f_extra"]
    # another firm's client is never seen
    assert "other1" not in str(d)
    assert run(env[1].clients.find({"company_id": CO}).to_list(100)) == before


def test_scan_without_a_folder_asks_for_one(api, env, monkeypatch):
    async def none():
        return None
    monkeypatch.setattr(ac, "_resolve_settings_root_folder", none)
    r = api.get("/api/client-portal/auto-connect/scan", headers=H(env))
    assert r.status_code == 400 and "Drive folder" in r.json()["detail"]


def test_staff_without_portal_access_is_refused(api, env):
    assert api.get("/api/client-portal/auto-connect/scan", params={"root_folder": "ROOT1"}, headers=H(env, "viewer")).status_code in (401, 403)
    assert api.post("/api/client-portal/auto-connect/apply", json={"root_folder": "ROOT1", "items": [{"client_id": "c_patel", "folder_id": "f_patel"}]},
                    headers=H(env, "viewer")).status_code in (401, 403)
    assert run(env[1].clients.find_one({"id": "c_patel"})).get("drive_folder_id") is None


# ── apply ───────────────────────────────────────────────────────────────────

def test_apply_saves_the_same_fields_as_link_one_folder_and_updates_portal_users(api, env):
    r = api.post("/api/client-portal/auto-connect/apply", json={"root_folder": "ROOT1", "items": [
        {"client_id": "c_ganesh", "folder_id": "f_ganesh"}, {"client_id": "c_patel", "folder_id": "f_patel"}]}, headers=H(env))
    assert r.status_code == 200, r.text
    assert r.json()["connected"] == 2 and r.json()["skipped"] == 0
    c = run(env[1].clients.find_one({"id": "c_ganesh"}))
    assert c["drive_folder_id"] == "f_ganesh" and c["drive_folder_name"] == "Shree Ganesh Traders"
    assert c["drive_folder_link"] == "https://drive.google.com/drive/folders/f_ganesh"
    pu = run(env[1].client_portal_users.find_one({"id": "pu1"}))
    assert pu["google_drive_folder_id"] == "f_ganesh" and pu["google_drive_folder_name"] == "Shree Ganesh Traders"
    # the folder name comes from Drive, not from the browser
    assert run(env[1].clients.find_one({"id": "c_patel"}))["drive_folder_name"] == "PATEL HARDWARE"
    assert run(env[1].client_portal_activity.count_documents({"type": "auto_connect_folders"})) == 1


def test_apply_never_overwrites_an_existing_link_or_reuses_a_folder(api, env):
    r = api.post("/api/client-portal/auto-connect/apply", json={"root_folder": "ROOT1", "items": [
        {"client_id": "c_ganesh", "folder_id": "f_kiran"},      # client already linked
        {"client_id": "c_kiran", "folder_id": "f_ganesh"},      # folder already used by another client
        {"client_id": "c_mehta", "folder_id": "NOT_IN_ROOT"},   # not a folder inside the chosen Drive folder
        {"client_id": "nobody", "folder_id": "f_mehta"},        # no such client
    ]}, headers=H(env))
    d = r.json()
    assert d["connected"] == 0 and d["skipped"] == 4
    assert [s["reason"] for s in d["skipped_items"]] == ["already_connected", "folder_in_use", "folder_not_in_root", "client_missing"]
    assert run(env[1].clients.find_one({"id": "c_ganesh"}))["drive_folder_id"] == "f_ganesh"
    assert run(env[1].clients.find_one({"id": "c_kiran"})).get("drive_folder_id") is None


def test_apply_one_folder_cannot_go_to_two_clients_in_one_go(api, env):
    r = api.post("/api/client-portal/auto-connect/apply", json={"root_folder": "ROOT1", "items": [
        {"client_id": "c_desai", "folder_id": "f_desai1"}, {"client_id": "c_jay", "folder_id": "f_desai1"}]}, headers=H(env))
    d = r.json()
    assert d["connected"] == 1 and d["skipped_items"][0]["reason"] == "folder_in_use"
    assert run(env[1].clients.find_one({"id": "c_desai"}))["drive_folder_id"] == "f_desai1"
    assert run(env[1].clients.find_one({"id": "c_jay"})).get("drive_folder_id") is None


def test_a_second_scan_no_longer_offers_what_is_connected(api, env):
    d = api.get("/api/client-portal/auto-connect/scan", params={"root_folder": "ROOT1"}, headers=H(env)).json()
    assert d["already_connected"] == 4
    assert all(x["client_id"] not in {"c_ganesh", "c_patel", "c_desai"} for x in d["ready"] + d["check"] + d["no_folder"])


def test_apply_with_nothing_ticked_is_refused(api, env):
    assert api.post("/api/client-portal/auto-connect/apply", json={"root_folder": "ROOT1", "items": []}, headers=H(env)).status_code == 400

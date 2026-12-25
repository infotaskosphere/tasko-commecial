"""LeadSense Document Checklist: the firm's edited and added checklists are saved per firm, capped, and shown only to
people with the page. Licences and users that had Quotations before the page existed keep access through Quotations;
anything saved afterwards decides for itself."""
import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402

import backend.document_checklists as dc  # noqa: E402
from backend.commercial_licensee_admin import normalize_license_selected_features  # noqa: E402
from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

URL = "/api/document-checklists"
MODS = ["finix", "proposals", "taskosphere"]

GST = {
    "name": "GST registration", "short": "GST registration", "category": "Tax",
    "sections": [{"title": "", "items": [
        {"text": "Photograph of the applicant"},
        {"text": "ID proof", "pick": "Any two", "options": ["PAN card", "Aadhaar card", "Passport"]},
        {"text": "Letterhead", "note": "If any", "optional": True},
    ]}],
}


def lic(pages, marker=False):
    doc = {"modules": MODS, "licensed_modules": MODS, "selected_features": {"proposals": pages}}
    if marker:
        doc["document_checklist_explicit"] = True
    return doc


@pytest.fixture(scope="module")
def env():
    with swapped_database("document_checklist_perm") as e:
        raw = e[1]
        for co, doc in (("p1", lic(["can_view_quotations"])),                                   # saved before the page existed
                        ("p2", lic(["can_view_quotations"], True)),                             # saved after: the page was not ticked
                        ("p3", lic(["can_view_document_checklist"], True)),                     # only the new page
                        ("p4", lic(["can_view_quotations", "can_view_document_checklist"], True))):
            seed_company(raw, co, co)
            run(raw.commercial_licenses.update_one({"customer_id": co}, {"$set": doc}))
        yield e


@pytest.fixture(scope="module")
def api(env):
    return TestClient(env[0], raise_server_exceptions=False)


def staff(env, co, perms):
    perms = {"can_access_proposals": True, **perms} if perms else perms
    run(env[1].users.update_one({"id": f"{co}-viewer"}, {"$set": {"permissions": perms}}))
    return headers(env[2], f"{co}-viewer")


def admin(env, co):
    return headers(env[2], f"{co}-admin")


# ── storing, editing, restoring ──────────────────────────────────────────────

def test_a_firm_can_save_edit_read_and_restore_a_checklist(api, env):
    h = admin(env, "p4")
    assert api.get(URL, headers=h).json()["checklists"] == []
    saved = api.put(f"{URL}/gst-registration", json=GST, headers=h)
    assert saved.status_code == 200 and saved.json()["id"] == "gst-registration"
    got = api.get(URL, headers=h).json()["checklists"]
    assert [c["id"] for c in got] == ["gst-registration"] and len(got[0]["sections"][0]["items"]) == 3
    assert got[0]["sections"][0]["items"][1]["options"] == ["PAN card", "Aadhaar card", "Passport"]

    edited = {**GST, "sections": [{"title": "Documents", "items": [{"text": "Photograph of the applicant"}, {"text": "Rent agreement"}]}]}
    assert api.put(f"{URL}/gst-registration", json=edited, headers=h).status_code == 200
    got = api.get(URL, headers=h).json()["checklists"]
    assert len(got) == 1 and [i["text"] for i in got[0]["sections"][0]["items"]] == ["Photograph of the applicant", "Rent agreement"]

    assert api.delete(f"{URL}/gst-registration", headers=h).status_code == 200
    assert api.get(URL, headers=h).json()["checklists"] == []


def test_each_firm_sees_only_its_own_checklists(api, env):
    assert api.put(f"{URL}/custom-visa", json={**GST, "name": "Visa file", "custom": True}, headers=admin(env, "p4")).status_code == 200
    assert api.get(URL, headers=admin(env, "p3")).json()["checklists"] == []
    assert [c["id"] for c in api.get(URL, headers=admin(env, "p4")).json()["checklists"]] == ["custom-visa"]
    api.delete(f"{URL}/custom-visa", headers=admin(env, "p4"))


# ── what is stored is plain, trimmed and capped ──────────────────────────────

def test_text_is_trimmed_empty_rows_are_dropped_and_an_empty_checklist_is_refused():
    body = dc.ChecklistIn(name="  Trade   mark ", sections=[
        {"title": "  ", "items": [{"text": "  Aadhaar   card "}, {"text": "   "}, {"text": "Logo", "optional": True, "note": " If any "}]},
        {"title": "Empty group", "items": [{"text": ""}]}])
    out = dc.clean_checklist("trademark", body)
    assert out["name"] == "Trade mark" and out["short"] == "Trade mark"
    assert len(out["sections"]) == 1
    assert out["sections"][0]["items"] == [{"text": "Aadhaar card"}, {"text": "Logo", "note": "If any", "optional": True}]
    with pytest.raises(Exception) as e:
        dc.clean_checklist("x", dc.ChecklistIn(name="X", sections=[{"title": "T", "items": []}]))
    assert getattr(e.value, "status_code", 0) == 422
    with pytest.raises(Exception) as e:
        dc.clean_checklist("x", dc.ChecklistIn(name=" ", sections=[{"items": [{"text": "A"}]}]))
    assert getattr(e.value, "status_code", 0) == 422


def test_lengths_and_counts_are_capped():
    long = "x" * 1000
    out = dc.clean_checklist("c", dc.ChecklistIn(name=long, notes=["n"] * 20, sections=[{"title": long, "items": [
        {"text": long, "note": long, "options": [long] * 40, "pick": long}]}]))
    item = out["sections"][0]["items"][0]
    assert len(out["name"]) == 120 and len(out["sections"][0]["title"]) == 160
    assert len(item["text"]) == 300 and len(item["note"]) == 300 and len(item["options"]) == dc.MAX_OPTIONS and len(item["pick"]) == 30
    assert len(out["notes"]) == dc.MAX_NOTES
    many = [{"items": [{"text": f"Doc {n}"} for n in range(dc.MAX_ITEMS + 1)]}]
    with pytest.raises(Exception) as e:
        dc.clean_checklist("c", dc.ChecklistIn(name="C", sections=many))
    assert getattr(e.value, "status_code", 0) == 422


def test_bad_ids_and_the_firm_limit_are_refused(api, env, monkeypatch):
    h = admin(env, "p4")
    assert api.put(f"{URL}/Bad_Id!", json=GST, headers=h).status_code in (404, 422)
    assert api.put(f"{URL}/x", json={**GST, "sections": []}, headers=h).status_code == 422
    monkeypatch.setattr(dc, "MAX_CHECKLISTS", 2)
    assert api.put(f"{URL}/one", json=GST, headers=h).status_code == 200
    assert api.put(f"{URL}/two", json=GST, headers=h).status_code == 200
    assert api.put(f"{URL}/three", json=GST, headers=h).status_code == 413
    assert api.put(f"{URL}/two", json=GST, headers=h).status_code == 200           # changing one that exists is still fine
    for cid in ("one", "two"):
        api.delete(f"{URL}/{cid}", headers=h)


def test_total_size_is_capped(api, env, monkeypatch):
    h = admin(env, "p4")
    monkeypatch.setattr(dc, "MAX_BYTES", 150)
    assert api.put(f"{URL}/big", json=GST, headers=h).status_code == 413
    assert api.get(URL, headers=h).json()["checklists"] == []


# ── who can open the page ────────────────────────────────────────────────────

def test_legacy_licence_page_list_keeps_the_checklist_through_quotations():
    got = normalize_license_selected_features({"modules": MODS, "licensed_modules": MODS, "page_catalog_version": 2,
                                               "selected_features": {"proposals": ["can_view_quotations", "can_view_all_leads"]}})
    assert "can_view_document_checklist" in got["proposals"]
    none = normalize_license_selected_features({"modules": MODS, "licensed_modules": MODS, "page_catalog_version": 2,
                                                "selected_features": {"proposals": ["can_view_all_leads"]}})
    assert "can_view_document_checklist" not in none["proposals"]


def test_a_licence_saved_with_the_new_page_list_decides_for_itself():
    off = normalize_license_selected_features({**lic(["can_view_quotations"], True), "page_catalog_version": 3})
    assert "can_view_document_checklist" not in off["proposals"] and "can_view_quotations" in off["proposals"]
    on = normalize_license_selected_features(lic(["can_view_quotations", "can_view_document_checklist"], True))
    assert {"can_view_quotations", "can_view_document_checklist"} <= set(on["proposals"])


def test_the_documents_depot_split_is_not_changed_by_the_new_marker():
    got = normalize_license_selected_features({"modules": ["records", "taskosphere"], "licensed_modules": ["records", "taskosphere"], "page_catalog_version": 2,
                                               "document_checklist_explicit": True, "selected_features": {"records": ["can_view_documents"]}})
    assert "can_view_documents_depot" in got["records"]


def test_old_licence_and_user_keep_the_page_until_someone_changes_it(api, env):
    assert api.get(URL, headers=admin(env, "p1")).status_code == 200
    assert api.get(URL, headers=staff(env, "p1", {})).status_code == 200                                      # platform defaults
    assert api.get(URL, headers=staff(env, "p1", {"can_view_quotations": True})).status_code == 200           # partial map: follows Quotations
    assert api.get(URL, headers=staff(env, "p1", {"can_view_quotations": False})).status_code == 403


def test_a_user_switched_off_for_the_checklist_only_is_refused_but_keeps_quotations(api, env):
    h = staff(env, "p1", {"can_view_quotations": True, "can_view_document_checklist": False})
    assert api.get(URL, headers=h).status_code == 403
    h = staff(env, "p4", {"can_view_quotations": False, "can_view_document_checklist": True})
    assert api.get(URL, headers=h).status_code == 200


def test_licence_without_the_page_blocks_everyone_including_the_admin(api, env):
    assert api.get(URL, headers=admin(env, "p2")).status_code == 403
    assert api.get(URL, headers=staff(env, "p2", {"can_view_quotations": True, "can_view_document_checklist": True})).status_code == 403


def test_licence_with_only_the_checklist_page_does_not_open_quotations(api, env):
    assert api.get(URL, headers=admin(env, "p3")).status_code == 200
    assert api.get("/api/quotations", headers=admin(env, "p3")).status_code == 403
    assert api.get("/api/quotations", headers=admin(env, "p4")).status_code != 403


def test_a_view_only_matrix_row_cannot_edit_or_restore(api, env):
    h = staff(env, "p4", {"can_view_document_checklist": True, "governance_matrix": {"proposals.can_view_document_checklist": ["view"]}})
    assert api.get(URL, headers=h).status_code == 200
    assert api.put(f"{URL}/gst-registration", json=GST, headers=h).status_code == 403
    assert api.delete(f"{URL}/gst-registration", headers=h).status_code == 403
    h = staff(env, "p4", {"can_view_document_checklist": True, "governance_matrix": {"proposals.can_view_document_checklist": ["view", "edit", "delete"]}})
    assert api.put(f"{URL}/gst-registration", json=GST, headers=h).status_code == 200
    assert api.delete(f"{URL}/gst-registration", headers=h).status_code == 200

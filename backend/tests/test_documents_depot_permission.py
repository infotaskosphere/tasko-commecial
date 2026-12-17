"""Documents Depot has its own page permission (can_view_documents_depot).
Licences and users that existed before it keep access through Document Register; anything saved afterwards decides for itself."""
import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402

from backend.commercial_licensee_admin import normalize_license_selected_features  # noqa: E402
from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

PROBE = "/api/documents-depot/groups"
MODS = ["finix", "records", "taskosphere"]


def lic(records, marker=False):
    doc = {"modules": MODS, "licensed_modules": MODS, "selected_features": {"records": records}}
    if marker:
        doc["documents_depot_explicit"] = True
    return doc


@pytest.fixture(scope="module")
def env():
    with swapped_database("documents_depot_perm") as e:
        raw = e[1]
        for co, doc in (("p1", lic(["can_view_documents"])), ("p2", lic(["can_view_documents"], True)),
                        ("p3", lic(["can_view_documents_depot"], True)), ("p4", lic(["can_view_documents", "can_view_documents_depot"], True))):
            seed_company(raw, co, co)
            run(raw.commercial_licenses.update_one({"customer_id": co}, {"$set": doc}))
        yield e


@pytest.fixture(scope="module")
def api(env):
    return TestClient(env[0], raise_server_exceptions=False)


def staff(env, co, perms):
    # a saved Permission Matrix always carries the module switch; only the page flags differ between the cases
    perms = {"can_access_records": True, **perms} if perms else perms
    run(env[1].users.update_one({"id": f"{co}-viewer"}, {"$set": {"permissions": perms}}))
    return headers(env[2], f"{co}-viewer")


def admin(env, co):
    return headers(env[2], f"{co}-admin")


def test_legacy_licence_page_list_keeps_depot_through_document_register():
    got = normalize_license_selected_features({"modules": MODS, "licensed_modules": MODS, "page_catalog_version": 2,
                                               "selected_features": {"records": ["can_view_documents", "can_view_passwords"]}})
    assert "can_view_documents_depot" in got["records"]
    no_docs = normalize_license_selected_features({"modules": MODS, "licensed_modules": MODS, "page_catalog_version": 2,
                                                   "selected_features": {"records": ["can_view_passwords"]}})
    assert "can_view_documents_depot" not in no_docs["records"]


def test_a_licence_saved_with_the_new_page_list_decides_for_itself():
    off = normalize_license_selected_features({**lic(["can_view_documents"], True), "page_catalog_version": 3})
    assert "can_view_documents_depot" not in off["records"] and "can_view_documents" in off["records"]
    on = normalize_license_selected_features({**lic(["can_view_documents", "can_view_documents_depot"], True)})
    assert {"can_view_documents", "can_view_documents_depot"} <= set(on["records"])


def test_old_licence_and_user_keep_depot_until_someone_changes_it(api, env):
    assert api.get(PROBE, headers=admin(env, "p1")).status_code == 200
    assert api.get(PROBE, headers=staff(env, "p1", {})).status_code == 200                                   # platform defaults
    assert api.get(PROBE, headers=staff(env, "p1", {"can_view_documents": True})).status_code == 200        # partial map: follows Document Register
    assert api.get(PROBE, headers=staff(env, "p1", {"can_view_documents": False})).status_code == 403


def test_user_switched_off_for_depot_only_is_refused_but_still_has_document_register(api, env):
    h = staff(env, "p1", {"can_view_documents": True, "can_view_documents_depot": False})
    assert api.get(PROBE, headers=h).status_code == 403
    h = staff(env, "p4", {"can_view_documents": False, "can_view_documents_depot": True})
    assert api.get(PROBE, headers=h).status_code == 200


def test_licence_without_the_depot_page_blocks_everyone_including_the_admin(api, env):
    assert api.get(PROBE, headers=admin(env, "p2")).status_code == 403
    assert api.get(PROBE, headers=staff(env, "p2", {"can_view_documents": True, "can_view_documents_depot": True})).status_code == 403


def test_licence_with_only_the_depot_page_opens_depot_and_not_the_document_register(api, env):
    assert api.get(PROBE, headers=admin(env, "p3")).status_code == 200
    assert api.get(PROBE, headers=staff(env, "p3", {"can_view_documents_depot": True})).status_code == 200
    assert api.get("/api/documents", headers=admin(env, "p3")).status_code == 403
    assert api.get("/api/documents", headers=admin(env, "p2")).status_code == 200


def test_licence_with_both_pages_opens_both(api, env):
    assert api.get(PROBE, headers=admin(env, "p4")).status_code == 200
    assert api.get("/api/documents", headers=admin(env, "p4")).status_code == 200

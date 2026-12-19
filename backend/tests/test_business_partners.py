"""Admin > Business Partners: one list of referrers and auditors per company that feeds every Referred By / Auditor
dropdown, imports the old lists and names already on clients and leads, and renames a partner everywhere."""
import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402

from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402


@pytest.fixture
def env():
    with swapped_database("business_partners") as (app, raw, dep):
        for co in ("bp-a", "bp-b"):
            seed_company(raw, co, co.upper())
            run(raw.commercial_licenses.update_one({"id": f"lic-{co}"}, {"$set": {"modules": ["taskosphere", "leadsense"],
                                                                                 "licensed_modules": ["taskosphere", "leadsense"]}}))
        # what a company already has before this feature: the old lists and names typed on records
        run(raw.referrers.insert_one({"id": "r1", "name": "Suresh Shah", "company_id": "bp-a"}))
        run(raw.auditors.insert_one({"id": "a1", "name": "Mehta & Co", "company_id": "bp-a"}))
        run(raw.clients.insert_many([
            {"id": "c1", "company_name": "Alpha Pvt Ltd", "referred_by": "Suresh Shah", "auditor": "Mehta & Co", "company_id": "bp-a"},
            {"id": "c2", "company_name": "Beta LLP", "referred_by": "Ramesh Patel", "auditor": "Suresh Shah", "company_id": "bp-a"},
            {"id": "c3", "company_name": "Gamma", "referred_by": "Our Client", "company_id": "bp-a"},
            {"id": "c9", "company_name": "Other Co client", "referred_by": "Suresh Shah", "company_id": "bp-b"},
        ]))
        run(raw.leads.insert_many([
            {"id": "l1", "company_name": "Delta", "referred_by": "Suresh Shah", "status": "new", "company_id": "bp-a"},
            {"id": "l2", "company_name": "Eta", "referred_by": "Kiran Joshi", "status": "new", "company_id": "bp-a"},
        ]))
        yield TestClient(app), raw, dep


def _by_name(rows):
    return {r["name"]: r for r in rows}


def test_import_roles_and_usage(env):
    cl, raw, dep = env
    h = headers(dep, "bp-a-admin")
    rows = cl.get("/api/business-partners", headers=h)
    assert rows.status_code == 200, rows.text
    p = _by_name(rows.json())
    # one partner can hold both roles; "Our Client" is a built-in choice, not a partner
    assert set(p) == {"Suresh Shah", "Mehta & Co", "Ramesh Patel", "Kiran Joshi"}
    assert p["Suresh Shah"]["roles"] == ["auditor", "referrer"]
    assert p["Suresh Shah"]["usage"] == {"clients_referred": 1, "clients_audited": 1, "leads_referred": 1}
    assert p["Kiran Joshi"]["roles"] == ["referrer"] and p["Mehta & Co"]["roles"] == ["auditor"]
    # the dropdowns read the same list
    assert {r["name"] for r in cl.get("/api/referrers", headers=h).json()} == {"Suresh Shah", "Ramesh Patel", "Kiran Joshi"}
    assert {r["name"] for r in cl.get("/api/auditors", headers=h).json()} == {"Suresh Shah", "Mehta & Co"}
    # importing again adds nothing
    assert len(cl.get("/api/business-partners", headers=h).json()) == 4
    # another company sees only its own partners
    other = _by_name(cl.get("/api/business-partners", headers=headers(dep, "bp-b-admin")).json())
    assert set(other) == {"Suresh Shah"} and other["Suresh Shah"]["usage"]["clients_referred"] == 1


def test_details_rename_everywhere_and_delete_rules(env):
    cl, raw, dep = env
    h = headers(dep, "bp-a-admin")
    p = _by_name(cl.get("/api/business-partners", headers=h).json())["Suresh Shah"]
    up = cl.put(f"/api/business-partners/{p['id']}", json={
        "name": "Suresh Shah & Associates", "firm_name": "SSA", "phone": "9876543210", "email": "ss@example.com",
        "pan": "abcpe1234f", "membership_no": "123456", "firm_reg_no": "112233w", "commission_type": "percent",
        "commission_value": 10, "roles": ["referrer", "auditor"]}, headers=h)
    assert up.status_code == 200, up.text
    assert up.json()["pan"] == "ABCPE1234F" and up.json()["firm_reg_no"] == "112233W"
    c1 = run(raw.clients.find_one({"id": "c1"}))
    c2 = run(raw.clients.find_one({"id": "c2"}))
    assert c1["referred_by"] == "Suresh Shah & Associates" and c2["auditor"] == "Suresh Shah & Associates"
    assert run(raw.leads.find_one({"id": "l1"}))["referred_by"] == "Suresh Shah & Associates"
    assert run(raw.clients.find_one({"id": "c9"}))["referred_by"] == "Suresh Shah"  # other company untouched
    detail = cl.get(f"/api/business-partners/{p['id']}", headers=h).json()
    assert [c["company_name"] for c in detail["clients_referred"]] == ["Alpha Pvt Ltd"]
    assert [c["company_name"] for c in detail["clients_audited"]] == ["Beta LLP"]
    assert [x["company_name"] for x in detail["leads_referred"]] == ["Delta"]
    # ROC Sphere picks the auditor with its credentials
    aud = _by_name(cl.get("/api/auditors", headers=h).json())["Suresh Shah & Associates"]
    assert aud["membership_no"] == "123456" and aud["firm_reg_no"] == "112233W"
    # validation
    assert cl.put(f"/api/business-partners/{p['id']}", json={"pan": "BAD"}, headers=h).status_code == 400
    assert cl.put(f"/api/business-partners/{p['id']}", json={"commission_type": "percent", "commission_value": 150}, headers=h).status_code == 400
    assert cl.put(f"/api/business-partners/{p['id']}", json={"roles": []}, headers=h).status_code == 400
    mehta = _by_name(cl.get("/api/business-partners", headers=h).json())["Mehta & Co"]
    assert cl.put(f"/api/business-partners/{mehta['id']}", json={"name": "suresh shah & associates"}, headers=h).status_code == 409
    # staff can add a name from a form but cannot change details or delete
    hs = headers(dep, "bp-a-viewer")
    made = cl.post("/api/business-partners", json={"name": "New Ref", "roles": ["referrer"], "phone": "1"}, headers=hs)
    assert made.status_code == 200 and made.json()["phone"] == ""
    assert cl.put(f"/api/business-partners/{made.json()['id']}", json={"phone": "2"}, headers=hs).status_code == 403
    # a partner in use cannot be deleted; an unused one can
    assert cl.delete(f"/api/business-partners/{p['id']}", headers=h).status_code == 409
    assert cl.delete(f"/api/business-partners/{made.json()['id']}", headers=h).status_code == 200


def test_dropdown_add_rename_remove_stay_in_step(env):
    cl, raw, dep = env
    h = headers(dep, "bp-a-admin")
    # adding an existing name with another role gives one partner with both roles
    cl.post("/api/auditors", json={"name": "ramesh patel"}, headers=h)
    p = _by_name(cl.get("/api/business-partners", headers=h).json())
    assert p["Ramesh Patel"]["roles"] == ["auditor", "referrer"]
    assert cl.post("/api/referrers", json={"name": "Our Client"}, headers=h).status_code == 400
    # rename from the client form's dropdown renames the records too
    assert cl.put("/api/referrers", json={"old_name": "Kiran Joshi", "new_name": "Kiran Joshi CA"}, headers=h).status_code == 200
    assert run(raw.leads.find_one({"id": "l2"}))["referred_by"] == "Kiran Joshi CA"
    # removing a name from a dropdown sticks, even though a client still carries it
    assert cl.delete("/api/auditors", params={"name": "Mehta & Co"}, headers=h).status_code == 200
    assert "Mehta & Co" not in {r["name"] for r in cl.get("/api/auditors", headers=h).json()}
    assert "Mehta & Co" not in _by_name(cl.get("/api/business-partners", headers=h).json())
    # and adding it again brings it back
    cl.post("/api/auditors", json={"name": "Mehta & Co"}, headers=h)
    assert "Mehta & Co" in {r["name"] for r in cl.get("/api/auditors", headers=h).json()}


def test_duplicates_shortlist_not_duplicates_and_merge(env):
    cl, raw, dep = env
    h = headers(dep, "bp-a-admin")
    p = _by_name(cl.get("/api/business-partners", headers=h).json())
    # three more names that are the same people written differently
    cl.post("/api/business-partners", json={"name": "CA Suresh Shah & Co.", "roles": ["auditor"], "phone": "+91 98250 11223",
                                            "membership_no": "112345", "firm_name": "Shah & Co"}, headers=h)
    cl.put(f"/api/business-partners/{p['Suresh Shah']['id']}", json={"phone": "9825011223", "email": "ss@example.com"}, headers=h)
    cl.post("/api/business-partners", json={"name": "Ramesh Patil", "roles": ["referrer"]}, headers=h)
    run(raw.leads.insert_one({"id": "l3", "company_name": "Zeta", "referred_by": "Ramesh Patil", "company_id": "bp-a"}))
    cl.post("/api/business-partners", json={"name": "Kiran Joshi Associates", "roles": ["referrer"]}, headers=h)

    groups = cl.get("/api/business-partners/duplicates", headers=h).json()
    by_names = {tuple(sorted(x["name"] for x in g["partners"])): g for g in groups}
    shah = by_names[("CA Suresh Shah & Co.", "Suresh Shah")]
    assert {"Same name", "Same phone"} <= set(shah["reasons"]) and shah["strong"]
    assert by_names[("Ramesh Patel", "Ramesh Patil")]["reasons"] == ["Similar name"]
    assert ("Kiran Joshi", "Kiran Joshi Associates") in by_names
    assert not any("Mehta & Co" in k for k in by_names)
    assert groups[0]["strong"]  # strong matches first

    # "not duplicates" takes the group off the list for good
    kj = [x["id"] for x in by_names[("Kiran Joshi", "Kiran Joshi Associates")]["partners"]]
    assert cl.post("/api/business-partners/not-duplicates", json={"ids": kj}, headers=h).status_code == 200
    after = {tuple(sorted(x["name"] for x in g["partners"])) for g in cl.get("/api/business-partners/duplicates", headers=h).json()}
    assert ("Kiran Joshi", "Kiran Joshi Associates") not in after

    # merge: records follow the kept name, roles combine, blanks are filled, the merged partner is deleted
    keep = next(x for x in shah["partners"] if x["name"] == "Suresh Shah")
    gone = next(x for x in shah["partners"] if x["name"] != "Suresh Shah")
    run(raw.clients.insert_one({"id": "c5", "company_name": "Omega", "auditor": "CA Suresh Shah & Co.", "company_id": "bp-a"}))
    staff = cl.post("/api/business-partners/merge", json={"keep_id": keep["id"], "merge_ids": [gone["id"]]}, headers=headers(dep, "bp-a-viewer"))
    assert staff.status_code == 403
    res = cl.post("/api/business-partners/merge", json={"keep_id": keep["id"], "merge_ids": [gone["id"]]}, headers=h)
    assert res.status_code == 200, res.text
    out = res.json()
    assert out["roles"] == ["auditor", "referrer"] and out["membership_no"] == "112345" and out["firm_name"] == "Shah & Co"
    assert out["phone"] == "9825011223"  # the kept partner's own details win
    assert run(raw.clients.find_one({"id": "c5"}))["auditor"] == "Suresh Shah"
    assert cl.get(f"/api/business-partners/{gone['id']}", headers=h).status_code == 404
    names = {r["name"] for r in cl.get("/api/business-partners", headers=h).json()}
    assert "CA Suresh Shah & Co." not in names and "Suresh Shah" in names
    # merging the misspelt referrer moves its lead too
    pat = _by_name(cl.get("/api/business-partners", headers=h).json())
    cl.post("/api/business-partners/merge", json={"keep_id": pat["Ramesh Patel"]["id"], "merge_ids": [pat["Ramesh Patil"]["id"]]}, headers=h)
    assert run(raw.leads.find_one({"id": "l3"}))["referred_by"] == "Ramesh Patel"
    assert cl.post("/api/business-partners/merge", json={"keep_id": pat["Ramesh Patel"]["id"], "merge_ids": []}, headers=h).status_code == 400


def test_delete_in_use_partner_clears_the_name_and_stays_deleted(env):
    cl, raw, dep = env
    h = headers(dep, "bp-a-admin")
    p = _by_name(cl.get("/api/business-partners", headers=h).json())["Suresh Shah"]
    assert cl.delete(f"/api/business-partners/{p['id']}", headers=h).status_code == 409  # in use: needs the explicit choice
    assert cl.delete(f"/api/business-partners/{p['id']}", params={"clear_records": True}, headers=headers(dep, "bp-a-viewer")).status_code == 403
    res = cl.delete(f"/api/business-partners/{p['id']}", params={"clear_records": True}, headers=h)
    assert res.status_code == 200, res.text
    assert res.json()["cleared"] == {"clients.referred_by": 1, "clients.auditor": 1, "leads.referred_by": 1}
    assert run(raw.clients.find_one({"id": "c1"}))["referred_by"] == "" and run(raw.clients.find_one({"id": "c2"}))["auditor"] == ""
    assert run(raw.leads.find_one({"id": "l1"}))["referred_by"] == ""
    assert run(raw.clients.find_one({"id": "c9"}))["referred_by"] == "Suresh Shah"  # the other company is untouched
    # it does not come back from the old lists or from the records on the next load
    names = {r["name"] for r in cl.get("/api/business-partners", headers=h).json()}
    assert "Suresh Shah" not in names
    assert "Suresh Shah" not in {r["name"] for r in cl.get("/api/referrers", headers=h).json()}

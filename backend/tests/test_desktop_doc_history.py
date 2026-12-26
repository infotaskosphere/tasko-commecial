"""ROC document history: kept on the super admin's computer, fed from the download log, never stored again in the database."""
import threading
import time

import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402

from backend import desktop_doc_history as hist  # noqa: E402
from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

CO, OTHER = "chist", "chist2"


@pytest.fixture(scope="module")
def env():
    with swapped_database("doc_history") as e:
        for co in (CO, OTHER):
            seed_company(e[1], co, f"Firm {co}")
            mods = ["taskosphere", "compliance"]
            run(e[1].commercial_licenses.update_one({"customer_id": co}, {"$set": {"modules": mods, "licensed_modules": mods,
                                                                                 "selected_features": {"compliance": ["can_view_roc_sphere"]}}}))
            run(e[1].users.update_one({"id": f"{co}-viewer"}, {"$set": {"permissions.can_view_roc_sphere": True, "permissions.can_access_compliance": True}}))
            for uid, agent in ((f"{co}-admin", f"pc-{co}-admin"), (f"{co}-viewer", f"pc-{co}-viewer")):
                run(e[1].desktop_agents.insert_one({"agent_id": agent, "user_id": uid, "company_id": co, "machine_name": agent}))
        for i, (module, company) in enumerate((("ROC Sphere", "SAMPLE CARE FOUNDATION"), ("Invoicing", "Example Stores"),
                                               ("ROC Sphere", "DEMO FOODS PRIVATE LIMITED"))):
            run(e[1].document_log.insert_one({"id": f"row{i}", "at": f"2026-12-2{i}T10:00:00+05:30", "user_id": f"{CO}-admin",
                                              "user_name": "Asha Sample", "company_id": CO, "module": module, "company": company,
                                              "documents": ["Directors' report"], "how": "Word"}))
        yield e


@pytest.fixture(scope="module")
def api(env):
    return TestClient(env[0], raise_server_exceptions=False)


def H(env, who="admin", co=CO):
    return headers(env[2], f"{co}-{who}")


def test_only_the_super_admins_computer_is_given_the_lines(api, env):
    got = api.get(f"/api/desktop/doc-history/new?agent_id=pc-{CO}-admin", headers=H(env)).json()
    assert [r["company"] for r in got["rows"]] == ["SAMPLE CARE FOUNDATION", "DEMO FOODS PRIVATE LIMITED"]   # ROC papers only
    later = api.get(f"/api/desktop/doc-history/new?agent_id=pc-{CO}-admin&after=2026-12-22T10:00:00%2B05:30", headers=H(env)).json()
    assert [r["id"] for r in later["rows"]] == ["row2"]
    for path in ("new", "asks"):
        refused = api.get(f"/api/desktop/doc-history/{path}?agent_id=pc-{CO}-viewer", headers=H(env, "viewer")).json()
        assert refused == hist.NOT_SUPER_ADMIN
    # another firm's super admin sees none of them
    assert api.get(f"/api/desktop/doc-history/new?agent_id=pc-{OTHER}-admin", headers=H(env, co=OTHER)).json()["rows"] == []


def test_the_screen_is_answered_by_the_computer_and_only_by_its_own_firms(api, env, monkeypatch):
    monkeypatch.setattr(hist, "WAIT_SECONDS", 15.0)
    got = {}
    screen = threading.Thread(target=lambda: got.update(r=api.get("/api/desktop/doc-history/list", headers=H(env, "viewer"))))
    screen.start()
    asks = []
    for _ in range(100):
        asks = api.get(f"/api/desktop/doc-history/asks?agent_id=pc-{CO}-admin", headers=H(env)).json()["asks"]
        if asks:
            break
        time.sleep(0.1)
    assert len(asks) == 1
    assert api.get(f"/api/desktop/doc-history/asks?agent_id=pc-{OTHER}-admin", headers=H(env, co=OTHER)).json()["asks"] == []
    body = {"companies": [{"company": "SAMPLE CARE FOUNDATION", "times": 1, "last_at": "2026-12-20T10:00:00+05:30", "entries": [
        {"at": "2026-12-20T10:00:00+05:30", "user_id": f"{CO}-admin", "user_name": "Asha Sample", "documents": ["Directors' report"], "how": "Word"}]}]}
    # a wrong firm's answer is ignored, even with the ask's number
    api.post(f"/api/desktop/doc-history/answer/{asks[0]}", headers=H(env, co=OTHER), json={"agent_id": f"pc-{OTHER}-admin", "companies": []})
    ok = api.post(f"/api/desktop/doc-history/answer/{asks[0]}", headers=H(env), json={"agent_id": f"pc-{CO}-admin", **body})
    assert ok.status_code == 200
    screen.join(20)
    assert got["r"].status_code == 200, got["r"].text
    company = got["r"].json()["companies"][0]
    assert company["company"] == "SAMPLE CARE FOUNDATION"
    # staff without team-activity rights see the company, not who made the paper
    assert company["entries"][0]["user_name"] == "" and "user_id" not in company["entries"][0]
    assert hist._ASKS == {}


def test_a_computer_that_is_off_is_said_plainly(api, env, monkeypatch):
    monkeypatch.setattr(hist, "WAIT_SECONDS", 0.2)
    r = api.get("/api/desktop/doc-history/list", headers=H(env))
    assert r.status_code == 503 and "super admin's computer" in r.json()["detail"]
    assert hist._ASKS == {}

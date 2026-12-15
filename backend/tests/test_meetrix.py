"""Meetrix: licensing, tenancy, sessions, minutes, apply, vocabulary learning, dashboard, consent."""
import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402

from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402


def _buy_meetrix(raw, co):
    run(raw.commercial_licenses.update_one({"id": f"lic-{co}"}, {"$set": {
        "modules": ["finix", "meetrix"], "licensed_modules": ["finix", "meetrix"],
        "selected_features": {"meetrix": ["can_view_meetrix"]}}}))


# ── licence / catalog ────────────────────────────────────────────────
def test_meetrix_license_flags_and_no_implied_grant():
    from backend.commercial_licensee_admin import get_all_admin_permissions, resolve_license_modules

    full_suite = ["taskosphere", "finix", "aiweave", "compliance", "records", "proposals", "people_matrix"]
    assert "meetrix" not in resolve_license_modules({"modules": full_suite, "selected_features": {}})
    assert not get_all_admin_permissions({"modules": full_suite, "selected_features": {}}).get("can_access_meetrix")
    perms = get_all_admin_permissions({"modules": ["taskosphere", "meetrix"], "page_catalog_version": 2,
                                       "selected_features": {"taskosphere": [], "meetrix": ["can_view_meetrix"]}})
    assert perms["can_access_meetrix"] is True and perms["can_view_meetrix"] is True


def test_meetrix_paths_map_to_page_permission():
    from backend.commercial_module_guard import feature_for_path, module_for_path

    assert module_for_path("/api/meetrix/sessions") == "meetrix"
    assert feature_for_path("/api/meetrix/sessions") == ("meetrix", "can_view_meetrix")


def test_user_model_keeps_meetrix_flags():
    from backend.models import User

    u = User(id="u1", email="u@example.com", permissions={"can_access_meetrix": True, "can_view_meetrix": True})
    assert u.permissions.can_access_meetrix is True and u.permissions.can_view_meetrix is True


# ── helpers ──────────────────────────────────────────────────────────
def test_apply_vocab_and_heuristic_minutes():
    from backend.meetrix.ai import heuristic_minutes
    from backend.meetrix.common import apply_vocab

    assert apply_vocab("Nainish sir will sign", [{"heard_as": "Nainish", "term": "Nainesh"}]) == "Nainesh sir will sign"
    assert apply_vocab("Nainishx", [{"heard_as": "Nainish", "term": "Nainesh"}]) == "Nainishx"
    m = heuristic_minutes("Speaker 1: We approved the reply letter. Speaker 2: Ramesh will file the minutes by Friday. "
                          "Speaker 1: New lead Mehta Diagnostics wants GST registration, call 9876543210.")
    assert any("approved" in d for d in m["decisions"])
    assert m["action_items"] and m["action_items"][0]["due"].lower() == "friday" and m["action_items"][0]["assignee"] == "Ramesh"
    assert m["leads"] and m["leads"][0]["phone"] == "9876543210"


# ── API ──────────────────────────────────────────────────────────────
def test_meetrix_end_to_end_flow_and_isolation():
    with swapped_database("mx_e2e") as (app, raw, dep):
        seed_company(raw, "co-m", "Meet Co"); _buy_meetrix(raw, "co-m")
        seed_company(raw, "co-n", "No Meetrix Co")  # did not buy it
        client = TestClient(app)
        admin = headers(dep, "co-m-admin")

        # Not licensed -> blocked
        assert client.get("/api/meetrix/sessions", headers=headers(dep, "co-n-admin")).status_code in (402, 403)

        # Consent defaults then accept
        prefs = client.get("/api/meetrix/prefs", headers=admin).json()
        assert prefs["accepted"] is False and prefs["engine_mode"] == "free_first"
        bad = client.put("/api/meetrix/prefs", headers=admin, json={"accepted": True, "informed_participants": False})
        assert bad.status_code == 400
        ok = client.put("/api/meetrix/prefs", headers=admin, json={"accepted": True, "informed_participants": True})
        assert ok.json()["accepted"] is True and ok.json().get("accepted_at")

        # A meeting needs the participants-informed confirmation
        assert client.post("/api/meetrix/sessions", headers=admin, json={"type": "meeting", "title": "Board"}).status_code == 400
        s = client.post("/api/meetrix/sessions", headers=admin, json={"type": "meeting", "title": "Board call", "participants_informed": True}).json()
        sid = s["id"]
        segs = [{"text": "Nainish sir will sign the reply letter by Friday.", "engine": "browser", "confidence": 0.93},
                {"text": "We approved the shorter notice minutes.", "engine": "gemini"}]
        upd = client.put(f"/api/meetrix/sessions/{sid}", headers=admin, json={"segments": segs, "duration_sec": 1800, "status": "done"}).json()
        assert "shorter notice" in upd["transcript"] and upd["duration_sec"] == 1800

        # Learn from a correction, then minutes use it
        assert client.post("/api/meetrix/vocab/learn", headers=admin, json={"before": "Nainish sir will sign", "after": "Nainesh sir will sign"}).json()["learned"] == 1
        v = client.get("/api/meetrix/vocab", headers=admin).json()
        assert "Nainesh" in v["terms"] and v["replacements"][0] == {"heard_as": "Nainish", "term": "Nainesh"}
        minutes = client.post(f"/api/meetrix/sessions/{sid}/minutes", headers=admin).json()
        assert minutes["source"] == "rules" and any("Nainesh" in a["text"] for a in minutes["action_items"])

        # Page records what it created through the Tasks/Leads APIs
        done = client.post(f"/api/meetrix/sessions/{sid}/applied", headers=admin, json={"tasks": [{"index": 0, "task_id": "t1"}], "dismissed": ["lead:0"]}).json()
        assert done["applied"]["tasks"][0]["id"] == "t1"

        # Search / history
        hit = client.get("/api/meetrix/sessions", headers=admin, params={"q": "shorter notice"}).json()
        assert hit["total"] == 1 and "transcript" not in hit["items"][0]
        assert client.get("/api/meetrix/sessions", headers=admin, params={"q": "zzzz"}).json()["total"] == 0

        # Dashboard
        d = client.get("/api/meetrix/dashboard", headers=admin).json()
        assert d["meetings_this_month"] == 1 and d["recorded_hours"] == 0.5 and len(d["weekly"]) == 8
        assert d["learning"]["terms"] >= 1 and d["recent"][0]["title"] == "Board call"

        # Ask without a Gemini key falls back to search
        a = client.post("/api/meetrix/ask", headers=admin, json={"question": "What was approved about shorter notice minutes?"}).json()
        assert a["engine"] in ("search", "gemini") and a["sources"]

        # Transcribe fallback is clear when no key
        r = client.post("/api/meetrix/transcribe", headers=admin, files={"audio": ("a.webm", b"1234", "audio/webm")}, data={"language": "gu-IN"})
        assert r.status_code in (200, 502, 503)

        # Delete
        assert client.delete(f"/api/meetrix/sessions/{sid}", headers=admin).json()["deleted"] is True
        assert client.get(f"/api/meetrix/sessions/{sid}", headers=admin).status_code == 404


def test_console_module_catalog_offers_meetrix_with_its_page():
    """The Commercial Console builds its module list from this catalog; Meetrix must be sellable there."""
    from backend.commercial_onboarding_extensions import _enriched_catalog

    with swapped_database("mx_catalog") as (app, raw, dep):
        catalog = run(_enriched_catalog())
        row = next((m for m in catalog if m["id"] == "meetrix"), None)
        assert row is not None and row["label"] == "Meetrix" and row["active"] is True
        assert [f["id"] for f in row["features"]] == ["can_view_meetrix"]
        assert "admin" not in [m["id"] for m in catalog]


def test_unticked_engagex_is_not_re_added_to_a_full_suite_licence():
    from backend.commercial_licensee_admin import implied_license_modules, resolve_license_modules

    full = ["taskosphere", "finix", "aiweave", "compliance", "records", "proposals", "people_matrix"]
    # Old licence never reviewed after EngageX launched: compatibility grant stays (nobody is downgraded).
    assert implied_license_modules({"modules": full}) == {"engagex"}
    # Saved/issued by the platform owner with EngageX unticked: it must stay off.
    saved = {"modules": full, "implied_modules_resolved": True}
    assert implied_license_modules(saved) == set()
    assert "engagex" not in resolve_license_modules(saved)
    # Ticked explicitly: granted.
    assert "engagex" in resolve_license_modules({"modules": full + ["engagex"], "implied_modules_resolved": True})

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


def test_gemini_client_moves_to_the_next_model_when_a_name_is_404(monkeypatch):
    """gemini-2.5-flash answers 404 on newer keys; the client must find a model that works and remember it."""
    import asyncio
    import httpx
    from backend.meetrix import ai

    monkeypatch.setenv("MEETRIX_GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("MEETRIX_GEMINI_MODEL", "gemini-2.5-flash")
    monkeypatch.setattr(ai, "_working_model", None)
    tried = []

    class Resp:
        def __init__(self, code): self.status_code = code
        def json(self): return {"candidates": [{"content": {"parts": [{"text": "namaste team"}]}}]}

    class Client:
        def __init__(self, *a, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def post(self, url, **k):
            model = url.split("/models/")[1].split(":")[0]
            tried.append(model)
            return Resp(404 if model in ("gemini-2.5-flash", "gemini-flash-latest") else 200)

    monkeypatch.setattr(httpx, "AsyncClient", Client)
    text = asyncio.run(ai.transcribe_audio(b"abc", "audio/webm", "mixed"))  # own loop: earlier tests may have closed the shared one
    assert text == "namaste team"
    assert tried == ["gemini-2.5-flash", "gemini-flash-latest", "gemini-3.8-flash"]
    assert ai._working_model == "gemini-3.8-flash"


def test_meetrix_company_folders_file_and_purge():
    with swapped_database("mx_folders") as (app, raw, dep):
        seed_company(raw, "co-f", "Folder Co"); _buy_meetrix(raw, "co-f")
        client = TestClient(app)
        h = headers(dep, "co-f-admin")
        client.put("/api/meetrix/prefs", headers=h, json={"accepted": True, "mic": True, "informed_participants": True})

        def make(title="", **extra):
            r = client.post("/api/meetrix/sessions", headers=h, json={"type": "meeting", "title": title, "participants_informed": True, **extra})
            assert r.status_code == 200, r.text
            return r.json()

        def fill(sid, text="We approved the accounts.", dur=60):
            r = client.put(f"/api/meetrix/sessions/{sid}", headers=h, json={"segments": [{"text": text, "engine": "browser"}], "duration_sec": dur, "status": "done"})
            assert r.status_code == 200, r.text

        a = make("Board Meeting of Adajan Health Care Ltd", client_id="c1", client_name="Adajan Health Care Ltd", meeting_type="Board Meeting")
        b = make("AGM", client_id="c1", client_name="Adajan Health Care Ltd", meeting_type="AGM")
        c = make()                       # unfiled, has speech
        d = make()                       # unfiled, empty recording
        for s in (a, b, c):
            fill(s["id"])
        assert a["client_name"] == "Adajan Health Care Ltd" and a["meeting_type"] == "Board Meeting"

        tree = client.get("/api/meetrix/folders", headers=h).json()
        assert tree["total"] == 3 and tree["unfiled"] == 1 and tree["empty"] == 1
        co = tree["companies"][0]
        assert co["client_name"] == "Adajan Health Care Ltd" and co["count"] == 2
        assert {t["type"]: t["count"] for t in co["types"]} == {"Board Meeting": 1, "AGM": 1}

        # list filters
        by_co = client.get("/api/meetrix/sessions", headers=h, params={"client_name": "Adajan Health Care Ltd", "meeting_type": "AGM"}).json()
        assert [x["id"] for x in by_co["items"]] == [b["id"]]
        assert [x["id"] for x in client.get("/api/meetrix/sessions", headers=h, params={"unfiled": True, "empty": False}).json()["items"]].count(c["id"]) == 1
        assert [x["id"] for x in client.get("/api/meetrix/sessions", headers=h, params={"empty": True}).json()["items"]] == [d["id"]]

        # file the unfiled one and retitle
        r = client.post("/api/meetrix/sessions/file", headers=h, json={"ids": [c["id"]], "client_id": "c2", "client_name": "Mehta Diagnostics Pvt Ltd", "meeting_type": "Board Meeting"})
        assert r.json() == {"updated": 1}
        got = client.get(f"/api/meetrix/sessions/{c['id']}", headers=h).json()
        assert got["title"] == "Board Meeting of Mehta Diagnostics Pvt Ltd" and got["client_name"] == "Mehta Diagnostics Pvt Ltd"
        assert client.get("/api/meetrix/folders", headers=h).json()["unfiled"] == 0

        # change company on one meeting
        client.put(f"/api/meetrix/sessions/{b['id']}", headers=h, json={"client_name": "Eritara", "client_id": "c3"})
        names = [x["client_name"] for x in client.get("/api/meetrix/folders", headers=h).json()["companies"]]
        assert names == ["Adajan Health Care Ltd", "Eritara", "Mehta Diagnostics Pvt Ltd"]

        # purge empty recordings only
        assert client.post("/api/meetrix/sessions/purge-empty", headers=h).json() == {"deleted": 1}
        assert client.get("/api/meetrix/folders", headers=h).json()["empty"] == 0
        assert client.get(f"/api/meetrix/sessions/{a['id']}", headers=h).status_code == 200


def test_hide_empty_keeps_empty_recordings_out_of_folder_lists():
    with swapped_database("mx_hide") as (app, raw, dep):
        seed_company(raw, "co-h", "Hide Co"); _buy_meetrix(raw, "co-h")
        client = TestClient(app); h = headers(dep, "co-h-admin")
        client.put("/api/meetrix/prefs", headers=h, json={"accepted": True, "mic": True, "informed_participants": True})
        keep = client.post("/api/meetrix/sessions", headers=h, json={"type": "meeting", "participants_informed": True}).json()
        client.post("/api/meetrix/sessions", headers=h, json={"type": "meeting", "participants_informed": True})
        client.put(f"/api/meetrix/sessions/{keep['id']}", headers=h, json={"segments": [{"text": "hello", "engine": "browser"}], "duration_sec": 5, "status": "done"})
        items = client.get("/api/meetrix/sessions", headers=h, params={"type": "meeting", "hide_empty": True, "unfiled": True}).json()["items"]
        assert [i["id"] for i in items] == [keep["id"]]


def test_company_and_meeting_type_are_read_from_the_conversation():
    from backend.meetrix import ai

    clients = [{"id": "c1", "name": "Adajan Health Care Ltd"}, {"id": "c2", "name": "Mehta Diagnostics Pvt Ltd"}, {"id": "c3", "name": "Eritara"}]
    text = "Welcome everyone to the board meeting of Adajan Health Care Limited. Quorum is present. Adajan Health Care will file the returns."
    got = ai.heuristic_company(text, clients)
    assert got["id"] == "c1" and got["confidence"] >= 0.7
    assert ai.heuristic_meeting_type(text) == "Board Meeting"
    assert ai.heuristic_meeting_type("This is the annual general meeting of members") == "AGM"
    assert ai.heuristic_company("we talked about lunch", clients) == {}
    assert ai.heuristic_company("Eritara sales report", clients)["id"] == "c3"
    assert ai.heuristic_company("the Co and Ltd words only", clients) == {}


def test_meetings_file_themselves_from_what_was_said():
    with swapped_database("mx_auto") as (app, raw, dep):
        seed_company(raw, "co-a", "Auto Co"); _buy_meetrix(raw, "co-a")
        run(raw["clients"].insert_many([{"id": "c1", "company_id": "co-a", "company_name": "Adajan Health Care Ltd"},
                                        {"id": "c2", "company_id": "co-a", "company_name": "Mehta Diagnostics Pvt Ltd"},
                                        {"id": "x9", "company_id": "other-co", "company_name": "Secret Other Tenant Ltd"}]))
        client = TestClient(app); h = headers(dep, "co-a-admin")
        client.put("/api/meetrix/prefs", headers=h, json={"accepted": True, "mic": True, "informed_participants": True})

        def meeting(text, title=""):
            s = client.post("/api/meetrix/sessions", headers=h, json={"type": "meeting", "title": title, "participants_informed": True}).json()
            client.put(f"/api/meetrix/sessions/{s['id']}", headers=h, json={"segments": [{"text": text, "engine": "browser"}], "duration_sec": 90, "status": "done"})
            return s["id"]

        a = meeting("Board meeting of Adajan Health Care Limited, quorum is present, Adajan Health Care approved the accounts")
        b = meeting("Call with Mehta Diagnostics about GST registration, Mehta Diagnostics wants an audit")
        c = meeting("Meeting with Secret Other Tenant Ltd about their audit", title="Custom title")
        d = meeting("We talked about lunch and the weather today")
        r = client.post("/api/meetrix/sessions/classify", headers=h, json={"ids": [a, b, c, d]}).json()
        by = {x["id"]: x for x in r["results"]}
        assert r["filed"] == 2
        assert by[a]["filed"] and by[a]["client_name"] == "Adajan Health Care Ltd" and by[a]["meeting_type"] == "Board Meeting"
        assert by[b]["filed"] and by[b]["client_name"] == "Mehta Diagnostics Pvt Ltd" and by[b]["meeting_type"] == "Client Meeting"
        assert not by[c]["filed"] and not by[d]["filed"]          # another tenant's client is never used
        ga = client.get(f"/api/meetrix/sessions/{a}", headers=h).json()
        assert ga["title"] == "Board Meeting of Adajan Health Care Ltd" and ga["filed_by"] == "auto"
        assert client.get(f"/api/meetrix/sessions/{c}", headers=h).json()["title"] == "Custom title"
        tree = client.get("/api/meetrix/folders", headers=h).json()
        assert [x["client_name"] for x in tree["companies"]] == ["Adajan Health Care Ltd", "Mehta Diagnostics Pvt Ltd"] and tree["unfiled"] == 2

        # a person's own filing is never overwritten by the reader
        client.put(f"/api/meetrix/sessions/{b}", headers=h, json={"client_name": "Eritara", "client_id": "c3", "meeting_type": "AGM"})
        again = client.post("/api/meetrix/sessions/classify", headers=h, json={"ids": [b]}).json()["results"][0]
        assert again["filed"] is False and again["reason"] == "already_filed"


def test_meeting_about_a_company_outside_clientsync_gets_its_own_folder(monkeypatch):
    from backend.meetrix import ai
    replies = iter([
        '{"company_index": -1, "heard_company": "Zenith Traders", "meeting_type": "Client Meeting", "confidence": 0.9}',
        '{"company_index": -1, "heard_company": "ZENITH  TRADERS", "meeting_type": "Board Meeting", "confidence": 0.85}',
        '{"company_index": -1, "heard_company": "Vague Co", "meeting_type": "Other", "confidence": 0.3}',
    ])

    async def fake_generate(*a, **k):
        return next(replies)
    monkeypatch.setattr(ai, "gemini_configured", lambda: True)
    monkeypatch.setattr(ai, "_generate", fake_generate)
    with swapped_database("mx_outside") as (app, raw, dep):
        seed_company(raw, "co-a", "Out Co"); _buy_meetrix(raw, "co-a")
        run(raw["clients"].insert_many([{"id": "x9", "company_id": "other-co", "company_name": "Secret Other Tenant Ltd"}]))
        client = TestClient(app); h = headers(dep, "co-a-admin")
        client.put("/api/meetrix/prefs", headers=h, json={"accepted": True, "mic": True, "informed_participants": True})

        def meeting(text):
            s = client.post("/api/meetrix/sessions", headers=h, json={"type": "meeting", "title": "", "participants_informed": True}).json()
            client.put(f"/api/meetrix/sessions/{s['id']}", headers=h, json={"segments": [{"text": text, "engine": "browser"}], "duration_sec": 60, "status": "done"})
            return s["id"]
        ids = [meeting("We discussed Zenith Traders stock audit"), meeting("Board of Zenith Traders approves loan"), meeting("some vague talk")]
        r = client.post("/api/meetrix/sessions/classify", headers=h, json={"ids": ids}).json()
        assert r["filed"] == 2
        tree = client.get("/api/meetrix/folders", headers=h).json()
        assert [c["client_name"] for c in tree["companies"]] == ["Zenith Traders"] and tree["companies"][0]["count"] == 2   # one folder, not two
        assert tree["unfiled"] == 1
        assert client.get(f"/api/meetrix/sessions/{ids[0]}", headers=h).json()["title"] == "Client Meeting of Zenith Traders"


def test_lexicon_spelling_hints_and_meeting_words():
    from backend.meetrix import lexicon
    # nasal spelled the long way is put into the dictionary spelling; meaning-changing differences are left alone
    assert lexicon.fix_spelling("अन्त") == "अंत"
    assert lexicon.fix_spelling("सजा सज़ा हंस हँस") == "सजा सज़ा हंस हँस"
    assert lexicon.fix_spelling("board meeting हुई") == "board meeting हुई"          # never touches English
    assert lexicon.fix_spelling("ज़्ज़्ज़") == "ज़्ज़्ज़"                                     # unknown words are left as spoken
    # garbled OCR words never enter the dictionary
    assert lexicon.valid_devanagari("कार्यसूची") and not lexicon.valid_devanagari("ाकार") and not lexicon.valid_devanagari("क्ा")
    # hints: core terms first, in the language asked for; aviation words from the official glossary are left out
    hi = lexicon.hint_terms("hi")
    gu = lexicon.hint_terms("gu")
    assert "Board meeting" in hi and "बोर्ड बैठक" in hi and "બોર્ડ મીટિંગ" not in hi
    assert "બોર્ડ મીટિંગ" in gu and "बोर्ड बैठक" not in gu
    assert not any("aircraft" in t.lower() or "runway" in t.lower() for t in hi + gu)
    # Hindi / Gujarati phrases tell the meeting type
    assert lexicon.meeting_type_from_words("आज बोर्ड बैठक हुई") == "Board Meeting"
    assert lexicon.meeting_type_from_words("ઓડિટ સમિતિની બેઠક") == "Audit Committee"
    assert lexicon.meeting_type_from_words("hello") is None


def test_dictation_polish_keeps_the_meaning_and_falls_back_safely(monkeypatch):
    from backend.meetrix import ai
    assert ai.polish_ok("um the meeting is on friday no wait monday at 5", "The meeting is on Monday at 5.")
    assert not ai.polish_ok("the meeting is on monday at 5", "The meeting is on monday at 6.")      # a new number is a new fact
    assert not ai.polish_ok("a long dictated paragraph " * 5, "ok")                                   # cut short
    answers = iter(["The meeting is on Monday at 5.", "Total is 9999 rupees", "boom"])

    async def fake(*a, **k):
        r = next(answers)
        if r == "boom":
            raise RuntimeError("gemini down")
        return r
    monkeypatch.setattr(ai, "gemini_configured", lambda: True)
    monkeypatch.setattr(ai, "_generate", fake)
    with swapped_database("mx_polish") as (app, raw, dep):
        seed_company(raw, "co-a", "Polish Co"); _buy_meetrix(raw, "co-a")
        client = TestClient(app); h = headers(dep, "co-a-admin")
        client.put("/api/meetrix/prefs", headers=h, json={"accepted": True, "mic": True, "informed_participants": True})
        src = "um the meeting is on friday no wait monday at 5"
        r = client.post("/api/meetrix/polish", headers=h, json={"text": src}).json()
        assert r == {"text": "The meeting is on Monday at 5.", "polished": True}
        r = client.post("/api/meetrix/polish", headers=h, json={"text": "total is 500 rupees"}).json()
        assert r == {"text": "total is 500 rupees", "polished": False}                                # invented number: refused
        r = client.post("/api/meetrix/polish", headers=h, json={"text": src}).json()
        assert r["polished"] is False and r["text"] == src                                             # Gemini error: text unchanged
        client.put("/api/meetrix/prefs", headers=h, json={"engine_mode": "free_only"})
        assert client.post("/api/meetrix/polish", headers=h, json={"text": src}).json()["polished"] is False   # free-only never calls Gemini

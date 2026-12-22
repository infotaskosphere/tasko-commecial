"""WhatsApp Hub: photos, videos and files.

A received photo used to be a link to the bridge's temporary disk that stopped working after 15 minutes, and a photo sent
from the Hub showed as an empty bubble. Files are now kept in the company's own database and shown through a signed
link that is made fresh whenever a chat is loaded."""
import base64
import hashlib
import hmac
import time
from urllib.parse import parse_qs, urlsplit

import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402

from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

CO, CO2 = "hmx", "hmy"
S1, S2 = "wa_media_1", "wa_media_2"
URL = "/api/whatsapp/hub/webhook/"
API = "/api"
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    from backend import file_store
    old = file_store._DEV_DIR
    file_store._DEV_DIR = tmp_path_factory.mktemp("media_store")
    try:
        with swapped_database("hub_media") as e:
            raw = e[1]
            for co, name in ((CO, "Media Co"), (CO2, "Other Firm")):
                seed_company(raw, co, name)
                mods = ["finix", "records", "taskosphere"]
                run(raw.commercial_licenses.update_one({"customer_id": co}, {"$set": {"modules": mods, "licensed_modules": mods, "selected_features": {"records": ["can_view_documents"]}}}))
            run(raw.whatsapp_sessions.insert_many([{"session_id": S1, "company_id": CO}, {"session_id": S2, "company_id": CO2}]))
            yield e
    finally:
        file_store._DEV_DIR = old


@pytest.fixture(scope="module")
def api(env):
    return TestClient(env[0], raise_server_exceptions=False)


def jid(n):
    return f"91982503{n:04d}@s.whatsapp.net"


def receive(api, n, mid, **extra):
    payload = {"session_id": S1, "jid": jid(n), "message_id": mid, "body": "GST bill", "timestamp": 1765950000 + n, **extra}
    r = api.post(URL + "message", json=payload)
    assert r.status_code == 200, r.text


def thread(api, env, n, co=CO):
    r = api.get(f"{API}/whatsapp/hub/conversations/{jid(n)}", headers=headers(env[2], f"{co}-admin"))
    assert r.status_code == 200, r.text
    return r.json()["messages"]


def b64(data):
    return base64.b64encode(data).decode()


def test_a_received_photo_is_kept_and_opens_without_a_login(api, env):
    receive(api, 1, "p1", media_type="image", media_b64=b64(PNG), media_mime="image/png", filename=None, file_size=None)
    (m,) = thread(api, env, 1)
    assert m["media_type"] == "image" and m["body"] == "GST bill" and m["file_size"] == len(PNG)
    assert m["media_url"].startswith("/whatsapp/hub/media/")                 # relative to the API, like every other call
    assert "base64" not in str(m)                                            # the file is not carried inside the message
    got = api.get(API + m["media_url"])                                      # no login: a picture tag cannot send one
    assert got.status_code == 200 and got.content == PNG
    assert got.headers["content-type"] == "image/png"
    assert got.headers["x-content-type-options"] == "nosniff" and got.headers["content-disposition"].startswith("inline")


def test_the_link_is_the_same_all_through_a_window_so_the_browser_keeps_the_picture(api, env):
    from backend import whatsapp_hub as hub
    w = hub._MEDIA_WINDOW
    base = 1_800_000_000 // w * w
    assert hub._media_expiry(base + 1) == hub._media_expiry(base + w - 1) == base + 2 * w
    assert hub._media_expiry(base + w) == base + 3 * w
    assert hub._media_expiry(base + 1) - (base + 1) >= w                     # a link is never handed out with less than a window left


def test_an_expired_forged_or_wrongly_signed_link_does_not_open(api, env):
    from backend import whatsapp_hub as hub
    receive(api, 2, "p2", media_type="image", media_b64=b64(PNG), media_mime="image/png")
    url = thread(api, env, 2)[0]["media_url"]
    parts = urlsplit(url)
    q = {k: v[0] for k, v in parse_qs(parts.query).items()}
    name = parts.path.rsplit("/", 1)[-1]
    ok = f"{API}{parts.path}?s={q['s']}&e={q['e']}&sig={q['sig']}"
    assert api.get(ok).status_code == 200
    assert api.get(f"{API}{parts.path}?s={q['s']}&e={q['e']}&sig={'0' * 64}").status_code == 401           # forged
    assert api.get(f"{API}{parts.path}?s={S2}&e={q['e']}&sig={q['sig']}").status_code == 401                # another number
    assert api.get(f"{API}{parts.path}?s={q['s']}&e={int(q['e']) + 3600}&sig={q['sig']}").status_code == 401  # date changed
    past = int(time.time()) - 5
    assert api.get(f"{API}{parts.path}?s={q['s']}&e={past}&sig={hub._media_sig(S1, name, past)}").status_code == 401  # expired
    assert api.get(f"{API}/whatsapp/hub/media/..%2Fsecret?s={S1}&e={q['e']}&sig={q['sig']}").status_code in (401, 404)


def test_one_firm_can_never_open_the_file_of_another(api, env):
    from backend import whatsapp_hub as hub
    receive(api, 3, "p3", media_type="image", media_b64=b64(PNG), media_mime="image/png")
    name = urlsplit(thread(api, env, 3)[0]["media_url"]).path.rsplit("/", 1)[-1]
    exp = hub._media_expiry()
    # A link the other firm's number could be given for the same file name: the file is tagged with its own firm.
    sig = hub._media_sig(S2, name, exp)
    assert api.get(f"{API}/whatsapp/hub/media/{name}?s={S2}&e={exp}&sig={sig}").status_code == 404


def test_a_web_page_or_script_sent_as_a_file_is_only_ever_a_download(api, env):
    html = b"<html><script>alert(1)</script></html>"
    receive(api, 4, "p4", media_type="document", body="[invoice.html]", media_b64=b64(html), media_mime="text/html", filename="invoice.html")
    m = thread(api, env, 4)[0]
    assert m["filename"] == "invoice.html"
    got = api.get(API + m["media_url"])
    assert got.status_code == 200 and got.content == html
    assert got.headers["content-type"] == "application/octet-stream" and got.headers["content-disposition"].startswith("attachment")


def test_a_photo_that_could_not_be_downloaded_still_shows_its_small_preview(api, env):
    preview = "data:image/jpeg;base64," + b64(b"tiny")
    receive(api, 5, "p5", media_type="image", media_url=preview, media_b64=None)
    (m,) = thread(api, env, 5)
    assert m["media_url"] == preview and m["media_type"] == "image"


def _page(co):
    from types import SimpleNamespace
    from backend import whatsapp_hub as hub
    return hub._subscribe_sse(SimpleNamespace(company_id=co, id=f"{co}-admin", role="admin"))


def test_the_live_event_carries_a_working_link_for_the_new_photo(api, env):
    from backend import whatsapp_hub as hub
    q = _page(CO)
    try:
        receive(api, 6, "p6", media_type="image", media_b64=b64(PNG), media_mime="image/png")
        events = []
        while not q.empty():
            events.append(q.get_nowait())
        url = events[0]["data"]["message"]["media_url"]
        assert api.get(API + url).content == PNG
        assert events[0]["data"]["contact"]["latest_message"]["media_type"] == "image"
    finally:
        hub._sse_queues.remove(q)


def test_an_old_bridge_link_is_signed_again_in_the_bridge_own_way(api, env, monkeypatch):
    from backend import whatsapp_hub as hub
    monkeypatch.setenv("WA_BRIDGE_SECRET", "bridge-test-secret")
    old = "https://bridge.example.test/media/wa_1_1766000000_ab12.jpg?expires=1766000900&sig=deadbeef"
    new = hub._resigned_bridge_url(old)
    parts = urlsplit(new)
    q = {k: v[0] for k, v in parse_qs(parts.query).items()}
    assert parts.netloc == "bridge.example.test" and parts.path == "/media/wa_1_1766000000_ab12.jpg"
    assert int(q["expires"]) > time.time()
    expected = hmac.new(b"bridge-test-secret", f"wa_1_1766000000_ab12.jpg.{q['expires']}".encode(), hashlib.sha256).hexdigest()
    assert q["sig"] == expected                                              # exactly what the bridge checks
    monkeypatch.delenv("WA_BRIDGE_SECRET")
    assert hub._resigned_bridge_url(old) == old                              # no secret, no change

    receive(api, 7, "p7", media_type="image", media_url=old)
    monkeypatch.setenv("WA_BRIDGE_SECRET", "bridge-test-secret")
    shown = thread(api, env, 7)[0]["media_url"]
    assert shown.startswith("https://bridge.example.test/media/") and shown != old


def test_a_photo_sent_from_the_hub_shows_in_the_chat(api, env, monkeypatch):
    from backend import whatsapp_integration as wi

    async def fake_post(path, payload):
        assert path == "/send-media-base64" and payload["mimeType"] == "image/png"
        return {"success": True, "messageId": "OUT-1"}

    async def fake_session(user, wanted):
        return S1

    monkeypatch.setattr(wi, "_bridge_post", fake_post)
    monkeypatch.setattr(wi, "resolve_sendable_session", fake_session)
    h = headers(env[2], f"{CO}-admin")
    run(env[1].whatsapp_hub_contacts.insert_one({"company_id": CO, "jid": jid(8), "phone": jid(8).split("@")[0], "display_name": "Client", "session_id": S1}))
    r = api.post(f"{API}/whatsapp/hub/reply-media", headers=h, json={"jid": jid(8), "session_id": S1, "base64": b64(PNG), "mime_type": "image/png", "filename": "stamp.png", "caption": "Challan copy"})
    assert r.status_code == 200, r.text
    (m,) = thread(api, env, 8)
    assert m["direction"] == "out" and m["media_type"] == "image" and m["body"] == "Challan copy" and m["filename"] == "stamp.png"
    assert api.get(API + m["media_url"]).content == PNG
    chat = run(env[1].whatsapp_hub_contacts.find_one({"company_id": CO, "jid": jid(8)}))
    assert chat["latest_message"]["media_type"] == "image" and chat["latest_message"]["direction"] == "out"


# ── keeping the database small ────────────────────────────────────────────────


def test_a_received_video_is_not_copied_into_the_database(api, env):
    receive(api, 40, "v40", media_type="video", media_b64=b64(b"\x00\x00\x00\x18ftypmp42" + b"v" * 5000), media_mime="video/mp4",
            media_url="https://bridge.example/media/v40.mp4?expires=1&sig=x", filename="clip.mp4")
    (m,) = thread(api, env, 40)
    assert m["media_note"] == "not_kept" and not str(m.get("media_url") or "").startswith("/whatsapp/hub/media/")
    assert run(env[1].whatsapp_hub_messages.find_one({"message_id": "v40"}))["media_ref"] is None


def test_old_files_and_files_over_the_cap_are_removed_and_their_messages_say_so(api, env, monkeypatch):
    import os
    from backend import file_store, whatsapp_hub as hub
    from backend.tenant_runtime import reset_authenticated_company, set_authenticated_company
    for i in range(3):
        receive(api, 50 + i, f"c{i}", media_type="image", media_b64=b64(PNG + bytes([i]) * 2000), media_mime="image/png")
    folder = file_store._dev_path("x", CO, hub._MEDIA_KIND).parent
    names = {f"c{i}": next(p for p in folder.iterdir() if f"__c{i}." in p.name and not p.name.endswith(".json")) for i in range(3)}
    old = time.time() - 40 * 86400
    os.utime(names["c0"], (old, old))                                         # c0 is 40 days old
    os.utime(names["c1"], (old + 20 * 86400, old + 20 * 86400))               # c1 is 20 days old, c2 is new
    # cap: room for about one picture, so after the old one, the oldest of the rest goes too
    monkeypatch.setattr(hub, "_MEDIA_TOTAL_CAP", len(PNG) + 2500)
    tok = set_authenticated_company(CO)
    try:
        removed = run(hub._prune_media(CO, force=True))
    finally:
        reset_authenticated_company(tok)
    assert removed >= 2 and not names["c0"].exists() and not names["c1"].exists() and names["c2"].exists()
    (m0,) = thread(api, env, 50)
    (m2,) = thread(api, env, 52)
    assert m0["media_note"] == "removed" and m0["media_url"] is None
    assert m2["media_note"] is None and m2["media_url"].startswith("/whatsapp/hub/media/")


def test_nothing_is_trimmed_while_an_office_computer_keeps_the_files(api, env, monkeypatch):
    """With an office computer, files leave the database only once it has copied them: never by age or the size cap."""
    from backend import documents_depot_local as local, whatsapp_hub as hub
    from backend.tenant_runtime import reset_authenticated_company, set_authenticated_company

    async def office():
        return {"agent_id": "office", "owner_is_admin": True}

    monkeypatch.setattr(local, "selected_computer", office)
    monkeypatch.setattr(hub, "_MEDIA_TOTAL_CAP", 1)
    receive(api, 70, "k0", media_type="image", media_b64=b64(PNG + b"x" * 3000), media_mime="image/png")
    tok = set_authenticated_company(CO)
    try:
        assert run(hub._prune_media(CO, force=True)) == 0
    finally:
        reset_authenticated_company(tok)
    (m,) = thread(api, env, 70)
    assert m["media_note"] is None

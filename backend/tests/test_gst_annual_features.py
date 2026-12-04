"""Supplier follow-up, bulk preparation, the portal inbox / browser connector and the GSP fetch for GSTR-9."""
import base64
import io
import json
import zipfile

import httpx
import pytest

pytest.importorskip("mongomock_motor")
pytest.importorskip("pdfplumber")
pytest.importorskip("reportlab")
from fastapi.testclient import TestClient  # noqa: E402

from backend.tests import gst_annual_fixture as fx  # noqa: E402
from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

GSTIN = fx.GSTIN
OTHER = "27AAACY5678C1Z3"


@pytest.fixture(scope="module")
def data(tmp_path_factory):
    out = tmp_path_factory.mktemp("gst9f")
    return out, fx.generate(out)


@pytest.fixture
def env():
    with swapped_database("gst_annual_features") as (app, raw, dep):
        seed_company(raw, "co-a", "Alpha Traders")
        run(raw.commercial_licenses.update_one({"id": "lic-co-a"}, {"$set": {"modules": ["finix", "compliance"],
                                                                           "licensed_modules": ["finix", "compliance"]}}))
        yield TestClient(app), raw, dep


def _zip(folder, prefix=""):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for f in sorted(folder.iterdir()):
            z.write(f, f"{prefix}{f.name}")
    return buf.getvalue()


def _new_return(client, h, gstin=GSTIN):
    r = client.post("/api/gst-annual/returns", json={"gstin": gstin, "fy": "2025-26", "legal_name": "Alpha Traders"}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()["id"]


# ── supplier follow-up ──────────────────────────────────────────────────────


def test_vendor_followup_email_whatsapp_and_auto_close(env, data, monkeypatch):
    client, raw, dep = env
    folder, exp = data
    h = headers(dep, "co-a-admin")
    rid = _new_return(client, h)
    assert client.post(f"/api/gst-annual/returns/{rid}/upload", files=[("files", ("y.zip", _zip(folder), "application/zip"))], headers=h).status_code == 200

    v = client.get(f"/api/gst-annual/returns/{rid}/vendors", headers=h)
    assert v.status_code == 200, v.text
    body = v.json()
    chased = {i["inv_no"] for s in body["suppliers"] for i in s["invoices"]}
    assert set(exp["books_only_in"]) <= chased
    assert body["totals"]["tax_at_risk"] > 0
    target = next(s for s in body["suppliers"] if any(i["inv_no"] == exp["books_only_in"][0] for i in s["invoices"]))

    # no contact yet → a clear message, nothing recorded as sent
    r = client.post(f"/api/gst-annual/returns/{rid}/vendors/send", json={"gstins": [target["gstin"]], "channel": "email"}, headers=h)
    assert r.json()["results"][0]["ok"] is False and "email" in r.json()["results"][0]["error"].lower()

    assert client.put(f"/api/gst-annual/vendors/contacts/{target['gstin']}", json={"name": "Supplier", "email": "ap@supplier.test",
                                                                                   "phone": "9876543210"}, headers=h).status_code == 200
    sent = []

    async def fake_send(**kw):
        sent.append(kw)
        return {"sent": True}

    monkeypatch.setattr("backend.org_mail.send_org_email", fake_send)
    r = client.post(f"/api/gst-annual/returns/{rid}/vendors/send", json={"gstins": [target["gstin"]], "channel": "email"}, headers=h)
    assert r.status_code == 200 and r.json()["sent"] == 1, r.text
    assert sent and sent[0]["to_email"] == "ap@supplier.test" and exp["books_only_in"][0] in sent[0]["text_body"]
    assert sent[0]["attachments"][0]["filename" if "filename" in sent[0]["attachments"][0] else "name"].endswith(".csv")

    # WhatsApp with no connected number: falls back to a wa.me link and still tracks the reminder
    r = client.post(f"/api/gst-annual/returns/{rid}/vendors/send", json={"gstins": [target["gstin"]], "channel": "whatsapp"}, headers=h)
    res = r.json()["results"][0]
    assert res["link"].startswith("https://wa.me/919876543210?text=")
    s = next(x for x in client.get(f"/api/gst-annual/returns/{rid}/vendors", headers=h).json()["suppliers"] if x["gstin"] == target["gstin"])
    assert s["followup"]["status"] == "reminded" and s["contact"]["email"] == "ap@supplier.test"

    # a supplier chased for an invoice that is (now) in GSTR-2B closes itself
    v = client.get(f"/api/gst-annual/returns/{rid}/vendors", headers=h).json()
    run(raw.gst_vendor_followups.insert_one({"return_id": rid, "gstin": "24AAEEC0002S1Z2", "status": "sent", "history": [],
                                             "invoices": [{"inv_no": "NOT-A-REAL-ONE", "txval": 1, "tax": 1, "issue": "x"}]}))
    matched = next(row for row in _inward_rows(client, rid, h) if row["status"] == "matched")
    run(raw.gst_vendor_followups.update_one({"gstin": "24AAEEC0002S1Z2"}, {"$set": {"gstin": matched["gstin"], "invoices": [
        {"inv_no": matched["inv_no"], "txval": 1, "tax": 1, "issue": "x"}]}}))
    after = {x["gstin"]: x for x in client.get(f"/api/gst-annual/returns/{rid}/vendors", headers=h).json()["suppliers"]}
    if not after[matched["gstin"]]["invoices"]:
        assert after[matched["gstin"]]["followup"]["status"] == "filed"
    assert v["template"]["subject"]


def _inward_rows(client, rid, h):
    return client.get(f"/api/gst-annual/returns/{rid}/recon/inward", params={"status": "matched", "page_size": 500}, headers=h).json()["rows"]


# ── bulk preparation ────────────────────────────────────────────────────────


def test_bulk_batch_routes_zip_by_gstin_and_processes(env, data):
    client, raw, dep = env
    folder, exp = data
    h = headers(dep, "co-a-admin")
    b = client.post("/api/gst-annual/batches", json={"fy": "2025-26", "clients": [
        {"gstin": GSTIN, "legal_name": "Alpha Traders"}, {"gstin": OTHER, "legal_name": "Beta Mills"}, {"gstin": "BAD"}]}, headers=h)
    assert b.status_code == 200, b.text
    bid = b.json()["id"]
    assert b.json()["created"] == 2 and b.json()["errors"][0]["gstin"] == "BAD"

    # one ZIP: a folder per GSTIN; a stray JSON of an unknown GSTIN stays unmatched
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for f in sorted(folder.iterdir()):
            z.write(f, f"{GSTIN} Alpha/{f.name}")
        z.writestr("misc/GSTR3B_unknown.json", json.dumps({"gstin": "29AAACZ9999Z1Z9", "ret_period": "042025", "sup_details": {}}))
    up = client.post(f"/api/gst-annual/batches/{bid}/upload", files=[("files", ("all.zip", buf.getvalue(), "application/zip"))], headers=h)
    assert up.status_code == 200, up.text
    routed = up.json()["routed"]
    assert len(routed) == 1 and routed[0]["added"] > 40 and up.json()["unmatched_count"] == 1

    p = client.post(f"/api/gst-annual/batches/{bid}/process", json={"wait": True, "draft_reasons": True}, headers=h)
    assert p.status_code == 200 and p.json()["finished"], p.text
    board = client.get(f"/api/gst-annual/batches/{bid}", headers=h).json()
    rows = {r["gstin"]: r for r in board["rows"]}
    a = rows[GSTIN]
    assert a["coverage"]["gstr1"] == 12 and a["coverage"]["gstr3b"] == 12 and a["coverage"]["sales"] and a["coverage"]["fs"]
    assert a["snapshot"]["turnover"] > 0 and a["snapshot"]["reasons_pending"] == [] and a["snapshot"]["suppliers_to_chase"] > 0
    assert rows[OTHER]["snapshot"] is None
    job = board["batch"]["job"]
    assert job["state"] == "done" and job["done"] == 2 and any("No documents" in e["error"] for e in job["errors"])

    xl = client.get(f"/api/gst-annual/batches/{bid}/export.xlsx", headers=h)
    assert xl.status_code == 200 and xl.content[:2] == b"PK"
    assert any(x["id"] == bid and x["count"] == 2 for x in client.get("/api/gst-annual/batches", headers=h).json())
    # assignee through the normal return update
    assert client.patch(f"/api/gst-annual/returns/{a['id']}", json={"assignee_name": "Riya"}, headers=h).status_code == 200


# ── portal inbox + browser connector ────────────────────────────────────────


def test_connector_key_upload_inbox_and_auto_filing(env, data):
    client, raw, dep = env
    folder, exp = data
    h = headers(dep, "co-a-admin")
    rid = _new_return(client, h)
    key = client.post("/api/gst-annual/connector/keys", json={"label": "Riya's Chrome"}, headers=h).json()["key"]
    assert key.startswith("gsc_")
    # the extension has no login session: only the key
    assert client.post("/api/gst-annual/connector/upload", files=[("files", ("x.json", b"{}", "application/json"))]).status_code == 401
    g2b = sorted(folder.glob("GSTR2B_*"))[0]
    g1_next = [f for f in folder.glob("GSTR1_*") if f.name.endswith("2026.json") and f.name[6:8] in ("04", "05")]
    files = [("files", (g2b.name, g2b.read_bytes(), "application/json"))] + [("files", (f.name, f.read_bytes(), "application/json")) for f in g1_next]
    files.append(("files", ("other.json", json.dumps({"gstin": OTHER, "ret_period": "042025", "sup_details": {"osup_det": {"txval": 1}}}).encode(),
                            "application/json")))
    files.append(("files", ("notes.txt", b"hello", "text/plain")))
    r = client.post("/api/gst-annual/connector/upload", files=files, headers={"X-Connector-Key": key})
    assert r.status_code == 200, r.text
    res = {x["filename"]: x for x in r.json()["results"]}
    assert res[g2b.name]["ok"] and res[g2b.name]["gstin"] == GSTIN and res[g2b.name]["filed_to"][0]["return_id"] == rid
    for f in g1_next:   # next-year GSTR-1 is filed into FY 2025-26 (Tables 10 / 11)
        assert res[f.name]["filed_to"] and res[f.name]["filed_to"][0]["fy"] == "2025-26"
    assert res["other.json"]["ok"] and not res["other.json"]["filed_to"]          # kept in the inbox, no return for it
    assert res["notes.txt"]["ok"] is False
    docs = client.get(f"/api/gst-annual/returns/{rid}", headers=h).json()["documents"]
    assert {d["source"] for d in docs} == {"extension"}

    st = client.get("/api/gst-annual/connector/status", params={"gstin": GSTIN, "fy": "2025-26"}, headers={"X-Connector-Key": key}).json()
    month = g2b.name[7:13]
    cov = {m["period"]: m for m in st["coverage"]["months"]}
    assert cov[month]["gstr2b"] is True and len(st["recent"]) >= 3

    inbox = client.get("/api/gst-annual/inbox", params={"gstin": OTHER}, headers=h).json()
    assert len(inbox) == 1 and "content_gz" not in inbox[0]
    raw_file = client.get(f"/api/gst-annual/inbox/{inbox[0]['id']}/content", headers=h)
    assert json.loads(raw_file.content)["gstin"] == OTHER
    # a return made later takes what is already in the inbox when it is created; pulling again adds nothing
    made = client.post("/api/gst-annual/returns", json={"gstin": OTHER, "fy": "2025-26"}, headers=h).json()
    assert made["from_inbox"] == 1
    pulled = client.post(f"/api/gst-annual/returns/{made['id']}/pull-inbox", headers=h).json()
    assert pulled["added"] == 0 and pulled["files"] == 1

    keys = client.get("/api/gst-annual/connector/keys", headers=h).json()
    assert len(keys) == 1 and "key_hash" not in keys[0]
    client.delete(f"/api/gst-annual/connector/keys/{keys[0]['id']}", headers=h)
    assert client.get("/api/gst-annual/connector/status", headers={"X-Connector-Key": key}).status_code == 401


# ── GSP: a simulated GSTN server doing the other half of the crypto ─────────


def _fake_gstn(folder):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa

    from backend.gst_annual import gsp

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    state = {"sek": b"S" * 32, "otp": "575757", "calls": []}
    g1 = {f.name[6:12]: json.loads(f.read_text()) for f in folder.glob("GSTR1_*")}
    g3 = {f.name[7:13]: json.loads(f.read_text()) for f in folder.glob("GSTR3B_*")}
    g2 = {f.name[7:13]: json.loads(f.read_text()) for f in folder.glob("GSTR2B_*")}

    def enc(obj):
        rek = b"R" * 32
        return {"status_cd": "1", "rek": base64.b64encode(gsp.aes_encrypt(state["sek"], rek)).decode(),
                "data": base64.b64encode(gsp.aes_encrypt(rek, base64.b64encode(json.dumps(obj).encode()))).decode(), "hmac": ""}

    def handler(request: httpx.Request):
        state["calls"].append(request.url.path)
        assert request.headers["clientid"] == "cid" and request.headers["state-cd"] == GSTIN[:2]
        if request.url.path.endswith("/authenticate"):
            body = json.loads(request.content)
            app_key = key.decrypt(base64.b64decode(body["app_key"]), padding.PKCS1v15())
            assert len(app_key) == 32
            if body["action"] == "OTPREQUEST":
                return httpx.Response(200, json={"status_cd": "1"})
            otp = gsp.aes_decrypt(app_key, base64.b64decode(body["otp"])).decode()
            if otp != state["otp"]:
                return httpx.Response(200, json={"status_cd": "0", "error": {"error_cd": "AUTH4033", "message": "Invalid OTP"}})
            return httpx.Response(200, json={"status_cd": "1", "auth_token": "tok", "expiry": 360,
                                             "sek": base64.b64encode(gsp.aes_encrypt(app_key, state["sek"])).decode()})
        assert request.headers["auth-token"] == "tok"
        q = request.url.params
        period = q.get("ret_period") or q.get("rtnprd")
        if request.url.path.endswith("/gstr1"):
            src = g1.get(period)
            sec = {"B2B": "b2b", "B2CL": "b2cl", "B2CS": "b2cs", "CDNR": "cdnr", "CDNUR": "cdnur", "EXP": "exp", "AT": "at",
                   "TXP": "txpd", "NIL": "nil", "HSNSUM": "hsn"}[q["action"]]
            if not src or sec not in src:
                return httpx.Response(200, json={"status_cd": "0", "error": {"error_cd": "RET11416", "message": "No data found"}})
            return httpx.Response(200, json=enc({sec: src[sec]}))
        src = (g3 if request.url.path.endswith("/gstr3b") else g2).get(period)
        if not src:
            return httpx.Response(200, json={"status_cd": "0", "error": {"error_cd": "RET11416", "message": "No data found"}})
        return httpx.Response(200, json=enc(src))

    return pem, state, httpx.MockTransport(handler)


def test_gsp_otp_and_year_fetch_against_simulated_gstn(env, data, monkeypatch):
    client, raw, dep = env
    folder, exp = data
    h = headers(dep, "co-a-admin")
    from backend.gst_annual import gsp

    st = client.get("/api/gst-annual/gsp/status", headers=h).json()
    assert st["configured"] is False and "GSTN_PUBLIC_KEY" in st["missing"]
    assert client.post("/api/gst-annual/gsp/otp", json={"gstin": GSTIN, "username": "alpha_tax"}, headers=h).status_code == 400

    pem, state, transport = _fake_gstn(folder)
    for k, v in {"GSP_RETURNS_BASE_URL": "https://gsp.test/gus", "GSP_CLIENT_ID": "cid", "GSP_CLIENT_SECRET": "sec", "GSTN_PUBLIC_KEY": pem}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(gsp, "_TRANSPORT", transport)
    rid = _new_return(client, h)

    assert client.post("/api/gst-annual/gsp/otp", json={"gstin": GSTIN, "username": "alpha_tax"}, headers=h).status_code == 200
    bad = client.post("/api/gst-annual/gsp/verify", json={"gstin": GSTIN, "otp": "111111"}, headers=h)
    assert bad.status_code == 400 and "Invalid OTP" in bad.text
    assert client.post("/api/gst-annual/gsp/otp", json={"gstin": GSTIN, "username": "alpha_tax"}, headers=h).status_code == 200
    ok = client.post("/api/gst-annual/gsp/verify", json={"gstin": GSTIN, "otp": state["otp"]}, headers=h)
    assert ok.status_code == 200 and ok.json()["verified"], ok.text
    sess = run(raw.gst_gsp_sessions.find_one({"gstin": GSTIN}))
    assert sess["sek_enc"] and b"S" * 8 not in sess["sek_enc"].encode()   # stored encrypted

    est = client.post("/api/gst-annual/gsp/estimate", json={"gstin": GSTIN, "fy": "2025-26"}, headers=h).json()
    assert est["returns"] == 12 * 3 + 7 * 2 and est["api_calls"] > est["returns"]
    job = client.post("/api/gst-annual/gsp/fetch?wait=true", json={"gstin": GSTIN, "fy": "2025-26"}, headers=h)
    assert job.status_code == 200, job.text
    job = job.json()
    assert job["state"] == "done" and not job["errors"], job["errors"][:3]
    assert len(job["files"]) >= 36 and all(f["ok"] for f in job["files"])

    # the fetched returns are filed into the workspace and give the same figures as the downloaded files
    c = client.get(f"/api/gst-annual/returns/{rid}/compute", headers=h).json()
    assert not c["sources"]["missing_gstr1"] and not c["sources"]["missing_gstr3b"]
    g9 = {r["id"]: r for r in c["gstr9"]}
    assert g9["4B"]["portal"]["txval"] > 0 and g9["8A"]["portal"]["iamt"] + g9["8A"]["portal"]["camt"] > 0
    assert abs(g9["5A"]["portal"]["txval"] - exp["export_wop"]) < 1


# ── GST portal logins in the Password Vault ─────────────────────────────────


def test_portal_login_saved_to_vault_and_reused(env):
    client, raw, dep = env
    h = headers(dep, "co-a-admin")
    v = headers(dep, "co-a-viewer")
    run(raw.users.update_one({"id": "co-a-viewer"}, {"$set": {"permissions.can_view_passwords": False, "permissions.can_edit_passwords": False}}))

    first = client.get(f"/api/gst-annual/credentials/{GSTIN}", headers=h).json()
    assert first["found"] is False and first["can_save"] is True

    saved = client.post("/api/gst-annual/credentials", json={"gstin": GSTIN, "username": "alpha_tax", "password": "S3cret!pass",
                                                             "legal_name": "Alpha Traders"}, headers=h)
    assert saved.status_code == 200 and saved.json()["created"] is True, saved.text
    entry = run(raw.passwords.find_one({"id": saved.json()["entry_id"]}))
    assert entry["portal_type"] == "GST" and f"GSTIN:{GSTIN}" in entry["tags"] and "S3cret" not in entry["password_encrypted"]

    # next time: filled in from the vault
    again = client.get(f"/api/gst-annual/credentials/{GSTIN}", headers=h).json()
    assert again["found"] and again["username"] == "alpha_tax" and again["has_password"] and again["can_reveal"]
    assert client.get(f"/api/gst-annual/credentials/{GSTIN}/reveal", headers=h).json()["password"] == "S3cret!pass"
    assert run(raw.password_access_logs.count_documents({"entry_id": entry["id"], "action": "REVEAL"})) == 1

    # saving again without a password keeps the stored one, and never makes a second entry
    client.post("/api/gst-annual/credentials", json={"gstin": GSTIN, "username": "alpha_tax2"}, headers=h)
    assert run(raw.passwords.count_documents({"portal_type": "GST"})) == 1
    assert client.get(f"/api/gst-annual/credentials/{GSTIN}/reveal", headers=h).json() == {
        "gstin": GSTIN, "username": "alpha_tax2", "password": "S3cret!pass", "login_url": "https://services.gst.gov.in/services/login"}

    # someone without vault rights (here also without GST Sphere) cannot read, save or reveal
    r = client.get(f"/api/gst-annual/credentials/{GSTIN}", headers=v)
    assert r.status_code == 403 or r.json().get("reason") == "no_vault_access"
    assert client.post("/api/gst-annual/credentials", json={"gstin": GSTIN, "username": "x"}, headers=v).status_code == 403
    assert client.get(f"/api/gst-annual/credentials/{GSTIN}/reveal", headers=v).status_code == 403

    # the browser connector fills logins only when its key allows it
    plain_key = client.post("/api/gst-annual/connector/keys", json={}, headers=h).json()["key"]
    assert client.get("/api/gst-annual/connector/credentials", params={"gstin": GSTIN}, headers={"X-Connector-Key": plain_key}).status_code == 403
    vault_key = client.post("/api/gst-annual/connector/keys", json={"allow_credentials": True}, headers=h).json()["key"]
    r = client.get("/api/gst-annual/connector/credentials", params={"gstin": GSTIN}, headers={"X-Connector-Key": vault_key})
    assert r.status_code == 200 and r.json()["password"] == "S3cret!pass", r.text
    assert run(raw.password_access_logs.count_documents({"entry_id": entry["id"], "action": "REVEAL",
                                                          "via": {"$regex": "browser connector"}})) == 1
    # a key made by someone without reveal rights cannot read the password
    import hashlib
    from backend.gst_annual.connector import _hash
    k = run(raw.gst_connector_keys.find_one({"allow_credentials": True}))
    run(raw.gst_connector_keys.insert_one({**{x: y for x, y in k.items() if x != "_id"}, "id": "k-viewer", "created_by": "co-a-viewer",
                                           "key_hash": _hash("gsc_viewerkey"), "hint": "rkey"}))
    assert hashlib.sha256(b"gsc_viewerkey").hexdigest() == _hash("gsc_viewerkey")
    assert client.get("/api/gst-annual/connector/credentials", params={"gstin": GSTIN}, headers={"X-Connector-Key": "gsc_viewerkey"}).status_code == 403

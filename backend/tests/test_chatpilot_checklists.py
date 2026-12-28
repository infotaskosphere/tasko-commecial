"""ChatPilot uses the LeadSense Document Checklists, with the firm's edits, and sends a PDF with every share."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402

from backend import chatpilot as cp  # noqa: E402
from backend import chatpilot_checklists as cl  # noqa: E402
from backend import checklist_pdf  # noqa: E402
from backend.tests.e2e_env import headers, run  # noqa: E402
from backend.tests.test_chatpilot import CO, JID, SESSION, env, fake, say, scoped, setup  # noqa: E402,F401

FRONTEND = Path(__file__).resolve().parents[2] / "frontend/src/lib/documentChecklists.js"


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node to read the web app's lists")
def test_server_lists_are_the_web_app_lists(tmp_path):
    copy = tmp_path / "lists.mjs"
    copy.write_text(FRONTEND.read_text(encoding="utf-8"), encoding="utf-8")
    out = subprocess.run(["node", "-e", f"import({json.dumps(copy.as_uri())}).then(m=>process.stdout.write(JSON.stringify(m.STANDARD_CHECKLISTS)))"],
                         capture_output=True, text=True, check=True).stdout
    assert json.loads(out) == list(cl.standard()), "Update backend/standard_checklists.json from documentChecklists.js"


def test_saved_services_take_the_leadsense_lists_once():
    old = cp.clean_settings({"services": [{"id": "gst_registration", "name": "GST Registration", "checklist": ["Old list"]},
                                          {"id": "itr", "name": "Income Tax Return", "checklist": ["Form 16"]}]})
    s = cl.apply(old, list(cl.standard()))
    by = {x["name"]: x for x in s["services"]}
    assert by["GST Registration"]["checklist"][0] == "Photograph of the applicant"
    assert by["Income Tax Return"]["checklist"] == ["Form 16"]                      # no LeadSense list: unchanged
    assert "Drug licence" in by and by["Drug licence"]["shortcut"] == "#drug"
    assert [x["name"] for x in s["services"]][:2] == ["GST Registration", "Income Tax Return"]
    # a service the Admin removed stays removed
    s["services"] = [x for x in s["services"] if x["name"] != "Drug licence"]
    again = cl.apply(cp.clean_settings(s), list(cl.standard()))
    assert "Drug licence" not in {x["name"] for x in again["services"]}


def test_default_services_are_linked_without_duplicates():
    s = cl.apply(cp.clean_settings({}), list(cl.standard()))
    names = [x["name"] for x in s["services"]]
    assert len(names) == len(set(names)) == 17 + 7
    cuts = [x["shortcut"] for x in s["services"] if x["shortcut"]]
    assert len(cuts) == len(set(cuts))


def test_a_firms_edit_in_leadsense_reaches_the_message_and_the_pdf(env, fake):
    app, raw, deps = env
    client = TestClient(app)
    run(raw.document_checklists.delete_many({}))
    body = {"name": "GST registration", "short": "GST registration", "category": "Tax",
            "sections": [{"title": "Our list", "items": [{"text": "Signed authority letter", "note": "On letterhead"}]}]}
    assert client.put("/api/document-checklists/gst-registration", json=body, headers=headers(deps, f"{CO}-admin")).status_code == 200
    try:
        setup()
        say("#gst")
        assert "*Our list*" in fake.text[0][1] and "1. Signed authority letter - On letterhead" in fake.text[0][1]
        assert fake.media == [(JID, "GST registration - Document Checklist.pdf")]
        found = client.get("/api/engagex/whatsapp/chatpilot/checklist-pdf?service=gst_registration", headers=headers(deps, f"{CO}-admin"))
        assert found.status_code == 200 and found.content.startswith(b"%PDF")
    finally:
        run(raw.document_checklists.delete_many({}))


def test_staff_send_and_hub_shortcut_both_attach_the_pdf(env, fake):
    app, _, deps = env
    client = TestClient(app)
    setup()
    r = client.post("/api/engagex/whatsapp/chatpilot/send-checklist", headers=headers(deps, f"{CO}-admin"),
                    json={"session_id": SESSION, "to": "98250 12345", "service": "LLP Registration"})
    assert r.status_code == 200, r.text
    assert fake.media[-1][1] == "Company LLP Section 8 - Document Checklist.pdf"
    data, name, caption = scoped(lambda: cp.shortcut_pdf("#drug"))
    assert data.startswith(b"%PDF") and name == "Drug licence - Document Checklist.pdf" and caption == name[:-4]
    assert scoped(lambda: cp.shortcut_pdf("hello")) is None


def test_every_standard_list_can_be_drawn():
    for item in cl.standard():
        assert checklist_pdf.build(item, {"name": "Sample \u20b9 Co", "logo_base64": "not-a-picture"}, "Sample Client").startswith(b"%PDF")

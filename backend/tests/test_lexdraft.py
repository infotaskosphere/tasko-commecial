"""LexDraft: every draft prints, blanks stay blanks, and it is a page of its own. Every name here is made up."""
import asyncio
import io
import re

from docx import Document
from fastapi import HTTPException

from backend import lexdraft as lx
from backend.commercial_licensee_admin import get_tenant_user_permissions, normalize_license_selected_features
from backend.models import User
from backend.modules.people_matrix.permissions.catalog import INHERITED_PERMISSION_FLAGS

LICENCE = {"modules": ["compliance"], "selected_features": {"compliance": ["can_view_roc_sphere"]}}
ASHA = lx.Party(name="Asha Sample", parent="Ravi Sample", age="40", address="1 Sample Road, Sampletown")
FIRM = lx.Party(name="Sample Traders Private Limited", type="Company", address="101 Example Arcade", representative="Vijay Sample")


def text_of(content):
    document = Document(io.BytesIO(content))
    lines = [p.text for p in document.paragraphs]
    return lines + [c.text for t in document.tables for r in t.rows for c in r.cells]


def filled(draft):
    values = {b["key"]: "2025-04-15" if b["kind"] == "date" else "125000" if b["key"].endswith("_amount") else "SAMPLE"
              for b in draft.boxes()}
    parties = {key: (ASHA if i == 0 else FIRM) for i, (key, _) in enumerate(draft.parties)}
    return lx.DraftRequest(values=values, parties=parties)


def test_every_draft_prints_filled_and_blank():
    assert len(lx.DRAFTS) == len(lx.BY_KEY) > 100
    shown = {g for _, _, groups in lx.CATEGORIES for g in groups}
    assert {d.group for d in lx.DRAFTS} == shown
    for draft in lx.DRAFTS:
        lines = text_of(lx.build(draft, filled(draft)))
        assert not [x for x in lines if "{" in x or "}" in x], draft.key
        unfilled = [x for x in lines if lx.BLANK in x and not re.search(r"Signature|Name:|Address:|Designation|^_+$", x)]
        assert not unfilled, (draft.key, unfilled[:2])          # every blank has a box that fills it
        text_of(lx.build(draft, lx.DraftRequest()))
        for _, label in draft.parties:
            assert label


def test_company_law_papers_are_not_repeated_here():
    titles = " | ".join(d.title.lower() for d in lx.DRAFTS)
    for left_to_roc in ("memorandum of association of a company", "articles of association", "llp agreement",
                        "merger", "amalgamation", "underwriting", "listing agreement", "surrogacy"):
        assert left_to_roc not in titles


def test_amounts_are_written_in_the_indian_way():
    assert lx.amount_words("12,50,000") == "Twelve Lakh Fifty Thousand"
    assert lx.amount_words("10000000") == "One Crore"
    assert lx.amount_words("105.50") == "One Hundred Five and Paise Fifty"
    assert lx.amount_words("about ten") == lx.BLANK


def test_the_sale_deed_reads_in_order():
    req = filled(lx.BY_KEY["sale_deed"])
    req.values.update(place="Sampletown", date="2026-04-01", price_amount="12,50,000")
    lines = text_of(lx.build(lx.BY_KEY["sale_deed"], req))
    assert lines[0] == "SALE DEED" and lines[1] == "THIS DEED is made at Sampletown on 1 April 2026"
    assert lines[3].startswith("Asha Sample, son / daughter / wife of Ravi Sample, aged 40 years")
    assert "of the ONE PART." in lines[3] and "of the OTHER PART." in lines[5]
    assert any("Rs. 12,50,000 (Rupees Twelve Lakh Fifty Thousand only)" in x for x in lines)
    assert "For Sample Traders Private Limited" in lines


def test_an_entity_giving_a_power_of_attorney_says_we():
    req = lx.DraftRequest(parties={"principal": FIRM})
    body = " ".join(text_of(lx.build(lx.BY_KEY["poa_general"], req)))
    assert "THAT WE, Sample Traders Private Limited" in body and "our properties" in body and " my " not in body


def test_it_is_licensed_with_roc_sphere_and_can_be_unticked():
    assert "can_view_lexdraft" in normalize_license_selected_features(LICENCE)["compliance"]
    without = {"modules": ["compliance"], "selected_features": {"compliance": ["can_view_mis_report"]}}
    assert "can_view_lexdraft" not in normalize_license_selected_features(without)["compliance"]
    assert INHERITED_PERMISSION_FLAGS["can_view_lexdraft"] == "can_view_roc_sphere"
    user = {"can_access_compliance": True, "can_view_roc_sphere": True}
    assert get_tenant_user_permissions(None, LICENCE, "staff", dict(user))["can_view_lexdraft"] is True
    off = get_tenant_user_permissions(None, LICENCE, "staff", {**user, "can_view_lexdraft": False})
    assert off["can_view_lexdraft"] is False


def test_it_and_docmatic_are_switched_on_their_own():
    from backend.modules.people_matrix.permissions.catalog import MODULE_HIERARCHY
    pages = {p["flag"]: p for p in MODULE_HIERARCHY["compliance"]["pages"]}
    assert not any(pages[f].get("parent") for f in ("can_view_lexdraft", "can_view_docmatic"))
    assert pages["can_view_roc_pvt"]["parent"] == "can_view_roc_sphere"               # these really are its parts
    no_roc = {"can_access_compliance": True, "can_view_roc_sphere": False, "can_view_lexdraft": True, "can_view_docmatic": True}
    got = get_tenant_user_permissions(None, LICENCE, "staff", dict(no_roc))
    assert got["can_view_lexdraft"] is True and got["can_view_docmatic"] is True and got["can_view_roc_sphere"] is False
    only_roc = {"can_access_compliance": True, "can_view_roc_sphere": True, "can_view_lexdraft": False, "can_view_docmatic": False}
    got = get_tenant_user_permissions(None, LICENCE, "staff", dict(only_roc))
    assert got["can_view_lexdraft"] is False and got["can_view_docmatic"] is False and got["can_view_roc_sphere"] is True


def test_adding_a_client_does_not_need_roc_sphere(monkeypatch):
    async def clients():
        return [{"id": "c1", "company_name": "Sample Traders Pvt. Ltd."}]
    monkeypatch.setattr(lx.rs, "_all_clients", clients)
    user = User(id="u", email="u@sample.example", full_name="Sample Staff", role="staff",
                permissions={"can_view_lexdraft": True, "can_view_roc_sphere": False})
    asyncio.run(lx._allowed("view")(user))
    got = asyncio.run(lx.match_client("Sample Traders Private Limited", user))
    assert got["match"] == {"client_id": "c1", "company_name": "Sample Traders Pvt. Ltd."}
    assert asyncio.run(lx.match_client("Somebody Else", user))["match"] is None


def test_the_server_refuses_what_is_not_ticked():
    def refused(action="view", **permissions):
        user = User(id="u", email="u@sample.example", full_name="Sample Staff", role="staff", permissions=permissions)
        try:
            asyncio.run(lx._allowed(action)(user))
            return False
        except HTTPException as e:
            return e.status_code == 403

    assert not refused(can_view_roc_sphere=True)                                     # never set: as ROC Sphere
    assert refused(can_view_roc_sphere=True, can_view_lexdraft=False)
    assert refused(can_view_roc_sphere=False)
    only_view = {"can_view_lexdraft": True, "governance_matrix": {"compliance.can_view_lexdraft": ["view"]}}
    assert not refused(**only_view) and refused("export", **only_view)


def test_the_screen_gets_the_list_and_the_server_has_the_route():
    listed = lx.catalogue()
    assert len(listed["drafts"]) == len(lx.DRAFTS) and listed["party_types"][0] == "Individual"
    assert all(f["label"] for d in listed["drafts"] for f in d["fields"])
    from backend.server import app
    paths = set(app.openapi()["paths"])
    assert {"/api/lexdraft/drafts", "/api/lexdraft/drafts/{key}"} <= paths


def test_a_page_edited_by_hand_is_what_is_downloaded():
    from pypdf import PdfReader
    admin = User(id="a", email="a@sample.example", full_name="Sample Admin", role="admin")
    draft = lx.DRAFTS[0]
    edited = lx.DraftRequest(edited_html="<p>Typed in the editor</p>")

    def made(req, fmt):
        return asyncio.run(lx.make_draft(draft.key, req, preview=False, format=fmt, current_user=admin))

    assert [p.text for p in Document(io.BytesIO(made(edited, "docx").body)).paragraphs if p.text] == ["Typed in the editor"]
    pdf = made(edited, "pdf")
    assert pdf.media_type == "application/pdf" and ".pdf" in pdf.headers["content-disposition"]
    assert "Typed in the editor" in PdfReader(io.BytesIO(pdf.body)).pages[0].extract_text()
    # not edited: the draft as it is filled
    assert made(lx.DraftRequest(), "pdf").body[:4] == b"%PDF"
    assert len(Document(io.BytesIO(made(lx.DraftRequest(), "docx").body)).paragraphs) > 3


def test_an_indent_and_lines_kept_together_survive_editing():
    from backend.docx_preview import to_html
    from backend.tm_doc_render import make_docx, parse_pages, PageOptions
    document = Document()
    first = document.add_paragraph("Signed by")
    first.paragraph_format.keep_with_next = True
    document.add_paragraph("    Name: ______")
    out = io.BytesIO()
    document.save(out)
    again = Document(io.BytesIO(make_docx(parse_pages([to_html(out.getvalue())]), PageOptions.read({}))))
    assert again.paragraphs[0].paragraph_format.keep_with_next
    assert again.paragraphs[1].text == "    Name: ______"

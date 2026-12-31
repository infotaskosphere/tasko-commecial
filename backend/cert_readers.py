"""Reads GST (REG-06) and Udyam registration certificates.

Plain functions with no database and no web server, so they can also run in a process of their own
(see trademark_papers_worker.py). Used by the client auto-fill and by Trademark Document.
"""
from __future__ import annotations

import re
from io import BytesIO

from backend import ocr_backup
from backend import page_draw
from backend import pdf_text


def _strip_watermark(s: str) -> str:
    """Remove single/short watermark chars from start/end of a string."""
    if not s:
        return s
    s = s.strip()
    s = re.sub(r"^[A-Za-z]\s+(?=[A-Z])", "", s)
    s = re.sub(r"\s+[A-Za-z]\s*$", "", s)
    return re.sub(r"\s{2,}", " ", s).strip()


def _clean_gst_watermark(text: str) -> str:
    """
    Remove GST certificate 'Goods and Services Tax Network' watermark fragments.
    The watermark appears as isolated 1-3 character syllables interspersed in the
    extracted text (e.g. x, Ta, es, ic, rv, Se, d, an, ds, oo, G).
    Strategy: remove tokens that are 1-3 chars, all-alpha, and all chars belong
    to the watermark character set, when surrounded by longer real-word neighbors.
    """
    if not text:
        return text
    WM_CHARS = set("goodservicstaxnewrk")
    result_lines = []
    for line in text.splitlines():
        tokens = line.split()
        cleaned = []
        for i, tok in enumerate(tokens):
            tok_alpha = re.sub(r"[^a-zA-Z]", "", tok)
            is_wm_candidate = (
                1 <= len(tok) <= 3
                and len(tok_alpha) >= 1
                and all(c.lower() in WM_CHARS for c in tok_alpha)
                and tok_alpha.isalpha()
            )
            if is_wm_candidate:
                prev_alpha_len = (
                    len(re.sub(r"[^a-zA-Z]", "", tokens[i - 1])) if i > 0 else 0
                )
                next_alpha_len = (
                    len(re.sub(r"[^a-zA-Z]", "", tokens[i + 1]))
                    if i + 1 < len(tokens)
                    else 0
                )
                if prev_alpha_len > 3 and next_alpha_len > 3:
                    continue  # surrounded by real words — discard as watermark
            cleaned.append(tok)
        result_lines.append(" ".join(cleaned))
    return "\n".join(result_lines)


def constitution_code(written: str) -> str:
    """The client type for the constitution a GST certificate writes out."""
    _cmap = {
        "proprietorship": "proprietor",
        "proprietary": "proprietor",
        "sole proprietorship": "proprietor",
        "proprietor": "proprietor",
        "private limited company": "pvt_ltd",
        "private limited": "pvt_ltd",
        "pvt ltd": "pvt_ltd",
        "pvt. ltd.": "pvt_ltd",
        "limited liability partnership": "llp",
        "llp": "llp",
        "partnership firm": "partnership",
        "partnership": "partnership",
        "huf": "huf",
        "hindu undivided family": "huf",
        "trust": "trust",
        "public limited company": "pvt_ltd",
        "public limited": "pvt_ltd",
        "society": "other",
        "cooperative": "other",
    }
    lc_const = written.lower().strip()
    constitution = _cmap.get(lc_const, "")
    if not constitution:
        if "private limited" in lc_const or "pvt" in lc_const:
            constitution = "pvt_ltd"
        elif "llp" in lc_const or "limited liability" in lc_const:
            constitution = "llp"
        elif "proprietor" in lc_const or "sole " in lc_const:
            constitution = "proprietor"
        elif "partnership" in lc_const:
            constitution = "partnership"
        elif "huf" in lc_const or "hindu undivided" in lc_const:
            constitution = "huf"
        elif "trust" in lc_const:
            constitution = "trust"
        elif "public limited" in lc_const:
            constitution = "pvt_ltd"
        else:
            constitution = "other"
    return constitution


def _parse_gst_reg06_pdf(pdf_bytes: bytes) -> dict:
    """
    Parse a GST Form REG-06 PDF using pdfplumber + regex.
    Handles PDFs with diagonal 'Goods and Services Tax Network' watermark whose
    individual syllables (x, Ta, es, ic, rv, Se, d, an, ds, oo, G ...) bleed
    into the extracted text and contaminate address fields.
    Returns: gstin, legal_name, trade_name, constitution, constitution_raw,
             address, city, state, pin, full_address, registration_type,
             valid_from, partners[{name, designation}].
    """
    from io import BytesIO
    import pdfplumber

    _INDIAN_STATES = {
        "andhra pradesh",
        "arunachal pradesh",
        "assam",
        "bihar",
        "chhattisgarh",
        "goa",
        "gujarat",
        "haryana",
        "himachal pradesh",
        "jharkhand",
        "karnataka",
        "kerala",
        "madhya pradesh",
        "maharashtra",
        "manipur",
        "meghalaya",
        "mizoram",
        "nagaland",
        "odisha",
        "punjab",
        "rajasthan",
        "sikkim",
        "tamil nadu",
        "telangana",
        "tripura",
        "uttar pradesh",
        "uttarakhand",
        "west bengal",
        "andaman and nicobar islands",
        "andaman and nicobar",
        "chandigarh",
        "dadra and nagar haveli and daman and diu",
        "dadra and nagar haveli",
        "daman and diu",
        "delhi",
        "jammu and kashmir",
        "ladakh",
        "lakshadweep",
        "puducherry",
        "pondicherry",
        "uttaranchal",
        "orissa",
    }

    with pdfplumber.open(BytesIO(pdf_bytes)) as pdf:
        raw_pages = pdf_text.read(pdf_bytes, pdf.pages)

    # Apply watermark cleaning to every page
    pages = [_clean_gst_watermark(p) for p in raw_pages]
    page1 = pages[0] if pages else ""
    annexure_b = next(
        (
            p
            for p in pages
            if "Annexure B" in p
            or "Details of Managing" in p
            or "Details of Proprietor" in p
        ),
        "",
    )

    def _find(pat, text, group=1, flags=re.IGNORECASE | re.MULTILINE):
        m = re.search(pat, text, flags)
        return _strip_watermark(m.group(group).strip()) if m else ""

    # ── Core fields ──────────────────────────────────────────────────────────
    gstin = _find(r"Registration Number\s*[:\-]?\s*([A-Z0-9]{15})", page1)

    legal_name = _find(
        r"(?:^\d+\.\s+)?Legal Name\s+([A-Z][A-Z0-9 &.\-,]+?)(?=\s*\n\s*\d+\.|\Z)", page1
    )
    if not legal_name:
        legal_name = _find(r"Legal Name\s*\n\s*([A-Z][A-Z0-9 &.\-,]+)", page1)

    trade_name = _find(
        r"Trade Name,?\s*if any\s+([A-Z][A-Z0-9 &.\-,]+?)(?=\s*\n\s*\d+\.|\Z)", page1
    )
    if not trade_name:
        trade_name = _find(r"Trade Name.*?\n\s*([A-Z][A-Z0-9 &.\-,]+)", page1)

    const_raw = _find(
        r"Constitution of Business\s+([A-Za-z ]+?)(?=\s*\n\s*\d+\.|\Z)", page1
    )
    if not const_raw:
        const_raw = _find(r"Constitution of Business\s*\n\s*([A-Za-z ]+)", page1)

    constitution = constitution_code(const_raw)

    # ── Address: extract the raw address block after watermark cleaning ───────
    addr_block_m = re.search(
        r"Address of Principal Place of\s*(?:Business)?\s*(.+?)(?=\n\s*\d+\.\s+|Date of Liability|6\.\s|$)",
        page1,
        re.DOTALL | re.IGNORECASE,
    )
    addr_block_raw = ""
    if addr_block_m:
        chunk = addr_block_m.group(1) or ""
        chunk = re.sub(r"(?i)^Business\s*[:\-]?\s*", "", chunk.strip())
        chunk = re.sub(r"(?i)\nBusiness\s*[:\-]?\s*", " ", chunk)
        chunk = re.sub(
            r"(?i)^Address\s+of\s+Principal\s+Place\s+of\s+Business\s*[:\-]?\s*",
            "",
            chunk.strip(),
        )
        chunk = re.sub(r"^\d+\.\s+", "", chunk.strip())
        addr_block_raw = re.sub(r"\s+", " ", chunk).strip()

    address = city = state = pin = full_address = ""

    if addr_block_raw:
        # ── Structured label-bounded extraction ────────────────────────────────
        # After watermark cleaning, the address block looks like:
        # "Building No./Flat No.: 81 Name Of Premises/Building: SHRIJI NAGAR 2
        #  Road/Street: GODADARA Locality/Sub Locality: Limbayat
        #  City/Town/Village: Surat District: Surat State: Gujarat PIN Code: 394210"
        # Some 1-2 char WM residues may still remain between labels.

        ALL_LABELS = [
            r"Floor No\.",
            r"Building No\./Flat No\.",
            r"Name Of Premises/Building",
            r"Road/Street(?:/Lane)?",
            r"Locality/Sub Loc(?:ality)?",
            r"City/Town/Village",
            r"District",
            r"State",
            r"PIN Code",
        ]

        def _lbl(start_pat, stop_pats, text):
            """Extract value between start label and first stop label."""
            stop_re = "|".join(stop_pats)
            m = re.search(
                start_pat
                + r"[:\s]+(?:[A-Za-z]{1,3}\s+)?(.+?)(?=\s+(?:"
                + stop_re
                + r")|$)",
                text,
                re.IGNORECASE | re.DOTALL,
            )
            if not m:
                return ""
            val = m.group(1).strip()
            val = re.sub(r"\s+[A-Za-z]{1,3}\s*$", "", val).strip()
            val = re.sub(r"^[A-Za-z]{1,3}\s+(?=[A-Z0-9])", "", val).strip()
            return _strip_watermark(val)

        floor = _lbl(r"Floor No\.", ALL_LABELS[2:], addr_block_raw)
        building = _lbl(r"Building No\./Flat No\.", ALL_LABELS[2:], addr_block_raw)
        premises = _lbl(r"Name Of Premises/Building", ALL_LABELS[3:], addr_block_raw)
        road = _lbl(r"Road/Street(?:/Lane)?", ALL_LABELS[4:], addr_block_raw)
        locality = _lbl(r"Locality/Sub Loc(?:ality)?", ALL_LABELS[5:], addr_block_raw)
        city_lbl = _lbl(r"City/Town/Village", ALL_LABELS[6:], addr_block_raw)
        district = _lbl(r"District", ALL_LABELS[7:], addr_block_raw)
        state_lbl = _lbl(r"State", ALL_LABELS[8:], addr_block_raw)
        pin_lbl = _find(r"PIN Code[:\s]+(\d{6})", addr_block_raw)

        if any([building, premises, road, city_lbl, state_lbl, pin_lbl]):
            addr_parts = [x for x in [floor, building, premises, road, locality] if x]
            address = ", ".join(addr_parts)
            city = city_lbl or district
            state = state_lbl
            pin = pin_lbl
            full_address = ", ".join(x for x in [address, city, state, pin] if x)
        else:
            # ── Fallback: comma-separated inline address ────────────────────
            full_address = addr_block_raw
            raw = re.sub(
                r"(?i)(signature not verified|digitally signed|date:.*|goods and services tax.*)",
                "",
                addr_block_raw,
            ).strip()
            parts = [p.strip() for p in re.split(r",\s*", raw) if p.strip()]
            parts = [
                re.sub(r"(?i)^address\s*[:\-]\s*", "", p).strip()
                for p in parts
                if p.strip()
            ]

            for i, p in enumerate(parts):
                if re.match(r"^\d{6}$", re.sub(r"\s+", "", p)):
                    pin = re.sub(r"\s+", "", p)
                    parts = parts[:i] + parts[i + 1 :]
                    break

            for i in range(len(parts) - 1, -1, -1):
                if parts[i].lower().strip() in _INDIAN_STATES:
                    state = parts[i].strip().title()
                    parts = parts[:i] + parts[i + 1 :]
                    break

            if parts:
                last = parts[-1].strip()
                prev = parts[-2].strip() if len(parts) > 1 else ""
                if last.lower() == prev.lower():
                    parts = parts[:-1]
                city = parts[-1].strip() if parts else ""
                if city:
                    parts = parts[:-1]
            address = ", ".join(p for p in parts if p)

    # ── Other fields ──────────────────────────────────────────────────────────
    reg_type = _find(r"Type of Registration\s*[\n\r]+\s*([A-Za-z ]+)", page1)
    if not reg_type:
        reg_type = _find(r"Type of Registration\s+([A-Za-z ]+)", page1)
    valid_from = _find(r"Period of Validity\s+From\s+(\d{2}/\d{2}/\d{4})", page1)

    # ── Partners / Directors (Annexure B) ─────────────────────────────────────
    partners = []
    if annexure_b:
        clean_lines = [
            ln
            for ln in annexure_b.split("\n")
            if not re.fullmatch(r"\s*[a-zA-Z]{1,2}\s*", ln)
        ]
        clean = _clean_gst_watermark("\n".join(clean_lines))
        clean = re.sub(r"(?m)^[a-zA-Z]\s+(Designation/Status)", r"\1", clean)

        entries = re.findall(
            r"\d+\s+Name\s+([A-Z][A-Z \-]+?)\s*\n\s*Designation/Status\s+([A-Za-z /]+)",
            clean,
            re.IGNORECASE,
        )
        if not entries:
            entries = re.findall(
                r"Name\s+([A-Z][A-Z \-]+?)\s*\n\s*Designation(?:/Status)?\s+([A-Za-z /]+)",
                clean,
                re.IGNORECASE,
            )
        for name, desig in entries:
            name_clean = _strip_watermark(name.strip())
            desig_clean = _strip_watermark(desig.strip())
            if name_clean:
                partners.append({"name": name_clean, "designation": desig_clean})

    return {
        "gstin": gstin,
        "legal_name": legal_name,
        "trade_name": trade_name,
        "constitution": constitution,
        "constitution_raw": const_raw,
        "address": address,
        "city": city,
        "state": state,
        "pin": pin,
        "full_address": full_address,
        "registration_type": reg_type,
        "valid_from": valid_from,
        "partners": partners,
    }


# ==============================================================
# # UDYAM CERTIFICATE PDF PARSER
# ==============================================================
_OCR_MAX_PAGES = 4


def _pdf_page_texts(pdf_bytes: bytes, max_pages: int = 0) -> list:
    """Text of each page of a PDF. A PDF that is only pictures (a scanned certificate, or one saved with "Print to
    PDF" as an image, as the Udyam portal's print often is) has no text: its first pages are then read with OCR
    (tesseract, installed on the server). Returns [] when nothing can be read."""
    import shutil
    import subprocess
    import tempfile
    import os
    import pdfplumber

    pages: list = []
    try:
        with pdfplumber.open(BytesIO(pdf_bytes)) as pdf:
            todo = pdf.pages[:max_pages] if max_pages else pdf.pages
            pages = [p.extract_text() or "" for p in todo]
    except Exception:
        pages = []
    pages = pdf_text.repaired(pdf_bytes, pages)
    if sum(len(t.strip()) for t in pages) >= 40 or not shutil.which("tesseract") or not shutil.which("pdftoppm"):
        return pages
    n = min(max_pages or _OCR_MAX_PAGES, _OCR_MAX_PAGES)
    out: list = []
    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, "in.pdf")
        with open(src, "wb") as fh:
            fh.write(pdf_bytes)
        try:
            subprocess.run(["pdftoppm", "-r", str(page_draw.dpi_for(pdf_bytes, 200, 1, n)), "-png", "-f", "1", "-l", str(n), src, os.path.join(tmp, "p")],
                           capture_output=True, timeout=120, check=False)
        except Exception:
            return pages
        for img in sorted(f for f in os.listdir(tmp) if f.startswith("p") and f.endswith(".png")):
            try:
                out.append(subprocess.run(["tesseract", os.path.join(tmp, img), "-", "--psm", "4"],
                                          capture_output=True, text=True, timeout=120).stdout or "")
            except Exception:
                out.append("")
        drawn = sorted(os.path.join(tmp, f) for f in os.listdir(tmp) if f.startswith("p") and f.endswith(".png"))
        out = ocr_backup.improve(drawn, out)
    return out if any(t.strip() for t in out) else pages


def _parse_udyam_pdf(pdf_bytes: bytes, pages: list = None) -> dict:
    """
    Parse a Udyam Registration Certificate PDF.
    Handles single-column and two-column (side-by-side field) layouts.
    Returns: udyam_number, enterprise_name, msme_type, major_activity,
             mobile, email, date_of_incorporation, address, city, state, pin,
             social_category, pan.
    """
    if pages is None:
        pages = _pdf_page_texts(pdf_bytes)

    full_text = "\n".join(pages)

    def _find(pat, text, group=1, flags=re.IGNORECASE | re.MULTILINE | re.DOTALL):
        m = re.search(pat, text, flags)
        return m.group(group).strip() if m else ""

    # Udyam registration number
    udyam_number = _find(r"(UDYAM-[A-Z]{2}-\d{2}-\d+)", full_text)

    # Enterprise name — strip M/S prefix
    enterprise_name_raw = _find(r"NAME OF ENTERPRISE\s+([^\n]+)", full_text)
    if not enterprise_name_raw:
        enterprise_name_raw = _find(
            r"Name of Enterprise\s*[:\-]?\s*([^\n]+)", full_text
        )
    enterprise_name = re.sub(
        r"(?i)^M[/\.]?S[/\.]?\s+", "", enterprise_name_raw.strip()
    ).strip()

    # MSME type — most recent classification year entry
    type_matches = re.findall(
        r"\d{4}-\d{2,4}[\s|\]\[]+(Micro|Small|Medium)", full_text, re.IGNORECASE
    )
    msme_type = (
        type_matches[0].title()
        if type_matches
        else _find(r"\b(Micro|Small|Medium)\b", full_text)
    )

    # Major activity
    major_activity = _find(r"MAJOR ACTIVITY\s+([^\n]+)", full_text)
    if not major_activity:
        major_activity = _find(r"Major Activity\s*[:\-]?\s*([^\n]+)", full_text)

    # Social category
    social_category = _find(
        r"SOCIAL CATEGORY OF\s*\n\s*([A-Z][A-Z ]+?)(?=\s*\n\s*ENTREPRENEUR|\s*ENTREPRENEUR)",
        full_text,
    )
    if not social_category:
        social_category = _find(r"Social Category.*?([A-Z][A-Z ]+?)(?=\n)", full_text)

    # Mobile — prefer 10-digit Indian mobile number
    mobile = _find(r"Mobile(?:\s*No\.?)?\s*[:\-]?\s*(\d{10})", full_text)

    # Email
    email = _find(
        r"Email(?:[\s:]|\s*Id)?\s*[:\-]?\s*([\w.+\-]+@[\w.\-]+\.\w+)", full_text
    )

    # PAN
    pan = _find(r"\bPAN\s+([A-Z]{5}\d{4}[A-Z])\b", full_text)
    if not pan:
        pan = _find(r"\bPAN\b[:\s]+([A-Z]{5}\d{4}[A-Z])\b", full_text)

    # Date of incorporation / registration
    doi_raw = _find(
        r"DATE OF (?:INCORPORATION|REGISTRATION)[^\n]*\n[^\n]*\n\s*(\d{2}/\d{2}/\d{4})",
        full_text,
    )
    if not doi_raw:
        doi_raw = _find(
            r"Date of Incorporation\s*[:\-]?\s*(\d{2}/\d{2}/\d{4})", full_text
        )
    date_of_incorporation = ""
    if doi_raw:
        try:
            from dateutil import parser as date_parser

            date_of_incorporation = date_parser.parse(doi_raw, dayfirst=True).strftime(
                "%Y-%m-%d"
            )
        except Exception:
            date_of_incorporation = doi_raw

    # ── Address — two-column pdfplumber layout ─────────────────────────────────
    # Fields appear as: "LABEL VALUE   LABEL VALUE" on same line (two columns merged)
    # E.g.: "Flat/Door/Block No. PLOT NO. A-8-9-10-11   Name of Premises/ Building DIAMOND ESTATE"

    def _addr_val(label_pat, text, stop_pats=None):
        if stop_pats:
            stop = "|".join(stop_pats)
            m = re.search(
                label_pat + r"\s+([^\n]+?)(?=\s{2,}(?:" + stop + r")\s|\n|$)",
                text,
                re.IGNORECASE,
            )
            if not m:
                m = re.search(
                    label_pat + r"\s+(.+?)(?=\s+(?:" + stop + r")\s|\n|$)",
                    text,
                    re.IGNORECASE | re.DOTALL,
                )
        else:
            m = re.search(label_pat + r"\s+([^\n]+)", text, re.IGNORECASE)
        return m.group(1).strip().rstrip(",") if m else ""

    flat_no = _addr_val(
        r"Flat/Door/Block No\.?",
        full_text,
        stop_pats=[r"Name of Premises", r"Building", r"Village/Town"],
    )
    premises = _addr_val(
        r"Name of Premises/?\s*Building",
        full_text,
        stop_pats=[r"Village/Town", r"Block", r"Road/Street"],
    )
    village = _addr_val(
        r"Village/Town",
        full_text,
        stop_pats=[r"Block\b", r"Road/Street", r"City\b", r"State\b"],
    )
    block_val = _addr_val(
        r"\bBlock\b",
        full_text,
        stop_pats=[r"Road/Street", r"City\b", r"State\b", r"Flat/Door"],
    )
    if len(block_val) <= 1:
        block_val = ""
    road = _addr_val(
        r"Road/Street(?:/Lane)?",
        full_text,
        stop_pats=[r"City\b", r"State\b", r"District\b"],
    )

    city_m = re.search(
        r"\bCity\s+([A-Z][A-Z0-9 ]+?)(?=\s+State\b|\s+District\b|\s*$)",
        full_text,
        re.IGNORECASE | re.MULTILINE,
    )
    city = city_m.group(1).strip().title() if city_m else ""

    state_m = re.search(
        r"\bState\s+([A-Z][A-Z ]+?)(?=\s+District\b|\s*,|\s*$)",
        full_text,
        re.IGNORECASE | re.MULTILINE,
    )
    state = state_m.group(1).strip().title() if state_m else ""

    pin_m = re.search(r"\bPin\s*[:\-,]?\s*(\d{6})", full_text, re.IGNORECASE)
    pin = pin_m.group(1) if pin_m else ""
    if not pin:
        pin_m2 = re.search(r",\s*(\d{6})\b", full_text)
        pin = pin_m2.group(1) if pin_m2 else ""

    district_m = re.search(
        r"\bDistrict\s+([A-Z][A-Z ]+?)(?=\s*,|\s+Pin|\s*$)",
        full_text,
        re.IGNORECASE | re.MULTILINE,
    )
    district = district_m.group(1).strip().title() if district_m else ""
    if not city and district:
        city = district

    addr_parts_raw = [flat_no, premises, block_val, village, road]
    seen_lower = set()
    addr_parts = []
    for p in addr_parts_raw:
        p = p.strip().rstrip(",")
        if not p or len(p) <= 1:
            continue
        if p.lower() in seen_lower:
            continue
        seen_lower.add(p.lower())
        addr_parts.append(p)
    address = ", ".join(addr_parts)

    # ── Read as pictures (OCR) ─────────────────────────────────────────────────
    # A scanned or image-only certificate comes back from OCR as table lines with "|" between columns and labels
    # next to their values; the rules above were written for text PDFs. Where they missed, take the value the
    # certificate can only hold.
    near = lambda label, pat, span=220: _find(label + r".{0,%d}?" % span + pat, full_text)  # noqa: E731
    act = near(r"MAJOR ACTIVITY", r"\b(Trading|Manufacturing|Services)\b")
    if act and not re.fullmatch(r"\s*(trading|manufacturing|services)\b.*", major_activity or "", re.I):
        major_activity = act
    cat = near(r"SOCIAL CATEGORY", r"\b(GENERAL|OBC|SC|ST|EWS)\b")
    if cat and (not social_category or social_category.strip().upper() not in ("GENERAL", "OBC", "SC", "ST", "EWS")):
        social_category = cat
    if not date_of_incorporation:
        d = near(r"DATE OF INCORPORATION", r"(\d{2}/\d{2}/\d{4})", 120)
        if d:
            try:
                from dateutil import parser as date_parser
                date_of_incorporation = date_parser.parse(d, dayfirst=True).strftime("%Y-%m-%d")
            except Exception:
                date_of_incorporation = d
    labels = r"(?:District|City|Pin|State|Block|Mobile|Email)"
    if not state or re.fullmatch(labels, state, re.I):
        st = _find(r"\bState\s*\|?\s*([A-Za-z][A-Za-z ]{1,30}?)\s*(?=\||\s+District\b|,|\n|$)", full_text)
        state = st.title() if st and not re.fullmatch(labels, st, re.I) else ""
    if re.search(r"Name of|Premises|\||\bCity\b|\bPin\b|\bState\b", address or ""):
        flat = _find(r"Flat/Door/Block\s*(?:No\.?)?\s*\|?\s*([A-Z0-9][\w\-/.]{0,24})", full_text)
        prem = _find(r"Premises/?\s*(?:Building)?\s*\|?\s*([A-Za-z0-9][^\n|]{2,60})", full_text)
        road_o = _find(r"Road/Street(?:/Lane)?\s*\|?\s*([A-Za-z0-9][^\n|]{1,40}?)\s*(?:\||\s+City\b|\n)", full_text)
        parts, seen = [], set()
        for part in (flat, prem, road_o):
            part = re.sub(r"[_|]+", " ", part or "").strip(" ,.")
            if len(part) > 1 and part.lower() not in seen and not re.search(r"Name of|Premises|Building|\bNo\.?$", part, re.I):
                seen.add(part.lower())
                parts.append(part)
        address = ", ".join(parts)

    return {
        "udyam_number": udyam_number,
        "enterprise_name": enterprise_name,
        "msme_type": msme_type,
        "major_activity": major_activity.strip().title() if major_activity else "",
        "social_category": social_category.strip() if social_category else "",
        "mobile": mobile,
        "email": email,
        "date_of_incorporation": date_of_incorporation,
        "pan": pan,
        "address": address,
        "city": city,
        "state": state,
        "pin": pin,
    }

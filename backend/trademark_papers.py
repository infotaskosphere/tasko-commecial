"""Papers (PAN, Aadhaar, GST, Udyam and other certificates, ITR) → the details a trademark document asks for.

Nothing is stored and no card or account number is returned: PAN is only used to tell a person from a company.
Plain functions with no database and no web server, so they run in a process of their own
(trademark_papers_worker.py) and can later run inside the desktop software.
"""
from __future__ import annotations

import io
import re
from typing import Any, Dict, List, Optional

from backend import ocr_backup, page_draw
from backend import cert_readers
from backend import roc_reader_kyc as cards

IMAGES = (".jpg", ".jpeg", ".png")
ALLOWED = IMAGES + (".pdf",)
MAX_PAGES = 4

LABELS = {"aadhaar": "Aadhaar card", "pan": "PAN card", "gst": "GST certificate", "udyam": "Udyam certificate",
          "startup": "Startup India certificate", "incorporation": "Certificate of incorporation",
          "itr": "Income tax return", "tm_form": "Trademark application (TM-1 / TM-A)", "other": "Other document"}

# field key, label on screen
FIELDS = (("applicant_type", "Applicant type"), ("applicant_name", "Name of the applicant"),
          ("registered_office", "Registered office / principal place of business"),
          ("signatory_name", "Person signing"), ("signatory_address", "Residential address"),
          ("business", "Nature of business"), ("place", "Place"), ("mark", "Trademark"), ("class_no", "Class"),
          ("used_since", "Used since"))
TYPE_LABELS = {"company": "Company", "llp": "LLP", "firm": "Partnership firm", "proprietor": "Individual / Proprietor"}

_AADHAAR_NUMBER = re.compile(r"(?<!\d)\d{4}[ \-]?\d{4}[ \-]?\d{4}(?!\d)")
_PAN_NUMBER = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
_DATE = re.compile(r"\b(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})\b")
_NOT_NAMES = re.compile(r"government|india|income|tax|department|permanent|account|number|male|female|father|birth|dob|"
                        r"signature|address|authority|unique|identification|card|govt|proof|identity|citizenship", re.I)
_SUFFIX_COMPANY = re.compile(r"\b(private limited|pvt\.? ?ltd\.?|limited|ltd\.?)$", re.I)
_SUFFIX_LLP = re.compile(r"\b(llp|limited liability partnership)$", re.I)


def clean(value: Any) -> str:
    """One line, with anything that looks like a card number cut out."""
    text = _PAN_NUMBER.sub("", _AADHAAR_NUMBER.sub("", str(value or "")))
    return re.sub(r"\s+", " ", re.sub(r"\s*,[\s,]*", ", ", text)).strip(" ,.;:|-")[:300]


def _iso(day: str, month: str, year: str) -> str:
    if 1 <= int(month) <= 12 and 1 <= int(day) <= 31 and 1900 <= int(year) <= 2100:
        return f"{year}-{int(month):02d}-{int(day):02d}"
    return ""


def _title(name: str) -> str:
    name = clean(name)
    return name.title() if name.isupper() or name.islower() else name


def _person(line: str) -> str:
    """The line, if it is plainly a person's name in English."""
    text = re.sub(r"[^A-Za-z .']", " ", line or "").strip(" .'")
    words = text.split()
    if not 2 <= len(words) <= 5 or _NOT_NAMES.search(text) or sum(len(w) > 2 for w in words) < 2:
        return ""
    if not all(w[0].isupper() for w in words):
        return ""
    return _title(" ".join(words))


def classify(text: str) -> str:
    low = re.sub(r"\s+", " ", text.lower())
    if re.search(r"\b(form )?tm ?- ?(1|a)\b", low) and re.search(r"trade ?marks? act", low):
        return "tm_form"
    if "udyam registration" in low or re.search(r"udyam-[a-z]{2}-\d{2}-\d+", low):
        return "udyam"
    if "form gst reg" in low or re.search(r"\b\d{2}[a-z]{5}\d{4}[a-z]\dz[a-z0-9]\b", low):
        return "gst"
    if "startup india" in low or "recognized as a startup" in low or "recognised as a startup" in low:
        return "startup"
    if "certificate of incorporation" in low or re.search(r"certify that .{3,120} is incorporated", low):
        return "incorporation"
    if "income tax return" in low or "computation of total income" in low or "name of assessee" in low:
        return "itr"
    if "permanent account number" in low and ("income tax department" in low or "govt. of india" in low):
        return "pan"
    if "aadhaar" in low or "unique identification authority" in low:
        return "aadhaar"
    if "income tax department" in low:
        return "pan"
    return "other"


def _gst_from_text(text: str) -> Dict[str, str]:
    """A GST certificate that is a photo or a scan: the same boxes, from what OCR saw."""
    def after(label: str) -> str:
        m = re.search(label + r"[^\S\n]*[:|\-]?[^\S\n]*([^\n|]{2,120})", text, re.I)
        return clean(m[1]) if m else ""

    address = ""
    m = re.search(r"Address of Principal Place of\s*(?:Business)?(.*?)(?:\n\s*\d\.\s*Date of Liability|Date of Liability|Period of Validity|Type of Registration|$)",
                  text, re.I | re.S)
    if m:
        address = clean(re.sub(r"(?im)^\s*(business|floor no\.?|building no\.?/flat no\.?|name of premises/building|road/street|city/town/village|locality/sub locality|nearby landmark|district|state|pin code)\s*[:|]?", " ", m[1]))
    return {"legal_name": after(r"Legal Name"), "trade_name": after(r"Trade Name(?:, if any)?"),
            "constitution_raw": after(r"Constitution of Business"), "full_address": address,
            "valid_from": (re.search(r"From\s+(\d{2}/\d{2}/\d{4})", text) or [None, ""])[1]}


def _type_of(constitution: str) -> str:
    low = constitution.lower()
    if "llp" in low or "limited liability" in low:
        return "llp"
    if "partnership" in low:
        return "firm"
    if "propriet" in low or "individual" in low:
        return "proprietor"
    if "limited" in low or "company" in low:
        return "company"
    return ""


def _type_from_name(name: str) -> str:
    return "llp" if _SUFFIX_LLP.search(name) else "company" if _SUFFIX_COMPANY.search(name) else ""


def _city(address: str) -> str:
    """The town named last before the state or PIN."""
    parts = [p.strip() for p in re.sub(r"\b\d{6}\b", "", address).split(",") if p.strip(" -.")]
    skip = re.compile(r"^(india|gujarat|maharashtra|rajasthan|delhi|karnataka|tamil nadu|telangana|uttar pradesh|"
                      r"madhya pradesh|west bengal|haryana|punjab|kerala|bihar|goa|odisha|assam|jharkhand|91.*|\d+.*)$", re.I)
    for part in reversed(parts):
        part = re.sub(r"^(dist|district|city|po)\s*[:\-]\s*", "", part, flags=re.I).strip(" -.")
        if part and not skip.match(part) and not re.search(r"\d", part):
            return _title(re.sub(r"\s+city$", "", part, flags=re.I))
    return ""


def _pan(text: str, lines: List[str]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    number = _PAN_NUMBER.search(text.upper())
    if number:
        out["applicant_type"] = {"P": "proprietor", "C": "company", "F": "firm"}.get(number[0][3], "")
    name = ""
    for i, line in enumerate(lines):
        m = re.search(r"(?:^|/|\|)\s*Name\b\s*[:|]?\s*(.*)$", line, re.I)
        if m and not re.search(r"father", line, re.I):
            name = _person(m[1]) or (_person(lines[i + 1]) if i + 1 < len(lines) else "")
            if name:
                break
    if not name:                                  # the older card: the name stands above the father's name
        start = next((i for i, x in enumerate(lines) if re.search(r"income\s*tax|govt", x, re.I)), 0)
        name = next((n for n in (_person(x) for x in lines[start + 1:]) if n), "")
    if name and out.get("applicant_type") in (None, "", "proprietor"):
        out["signatory_name"] = name
    return out


def _aadhaar(lines: List[str], sources: List[List[Dict[str, Any]]]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for i, line in enumerate(lines):
        if re.search(r"\b(DOB|Date of Birth|Year of Birth)\b", line, re.I):
            name = next((n for n in (_person(x) for x in reversed(lines[max(0, i - 3):i])) if n), "")
            if name:
                out["signatory_name"] = name
                break
    found = [x for source in sources for x in cards.addresses_in(source)]
    if found:
        # the reading both passes agree on: the other language beside the address comes out as different noise each time
        seen = cards._seen_words(sources)
        out["signatory_address"] = clean(max(found, key=lambda x: (cards._agreement(x[0], seen), len(x[0])))[0])
    return out


def _itr(text: str) -> Dict[str, str]:
    def row(label: str) -> str:
        m = re.search(r"(?im)^\s*" + label + r"\s*[:|]?\s*(.{3,200})$", text)
        return clean(m[1]) if m else ""

    out: Dict[str, str] = {}
    name = row(r"(?:NAME OF ASSESSEE|Name)")
    address = row(r"RESIDENTIAL ADDRESS")
    if not address:                       # the acknowledgement: the address wraps around its label, above "Status"
        m = re.search(r"(?ims)^\s*Name\s+[^\n]+\n(.*?)^\s*Status\b", text)
        if m:
            address = clean(re.sub(r"(?im)^\s*Address\b", " ", m[1]).replace("\n", " "))
            address = clean(re.sub(r"\b(?:\d{2}-\s*)?(?:INDIA)\b,?|\b\d{2}-(?=[A-Z])", " ", address, flags=re.I))
    status = row(r"Status").lower()
    if name and ("individual" in status or re.search(r"PAN\s*[:|]?\s*[A-Z]{3}P", text)):
        out["signatory_name"] = _title(re.split(r"\s{2,}|\bPAN\b", name)[0])
        if address:
            out["signatory_address"] = address
    return out


def _tm_form(text: str) -> Dict[str, str]:
    """A trademark application already filed (TM-1, or today's TM-A): the mark, its class and use, and the applicant.
    The agent's own name and address further down the form are not read."""
    body = re.split(r"(?i)all communications relating", text)[0]

    start = r"(?im)^[^A-Za-z0-9\n]*"                    # a line may be indented, or begin with a speck from the scan

    def row(label: str) -> str:
        m = re.search(start + r"(?:" + label + r")\s*[:;]\s*(.+)$", body)
        return clean(m[1]) if m else ""

    out: Dict[str, str] = {}
    out["mark"] = row(r"(?:Word )?Mark|Trade ?Mark")
    classes = re.search(start + r"Class(?:es)?\s*[:;=\-–—]?\s*(\d{1,2}(?:\s*,\s*\d{1,2})*)\b", body)
    if classes:
        out["class_no"] = ", ".join(n for n in re.findall(r"\d+", classes[1]) if 1 <= int(n) <= 45)
    since = re.search(r"(?i)(?:\bused\b[^.\d]{0,60}?\bsince|User(?: Detail)?\s*[:;]|date of (?:first )?use\s*[:;]?)\s*(\d{1,2})\s*[-/.]\s*(\d{1,2})\s*[-/.]\s*(\d{4})", body)
    if since:
        out["used_since"] = _iso(*since.groups())

    person = row(r"Name of (?:the )?Applicant")
    trading = row(r"Trading As")
    proprietor = bool(re.search(r"(?i)propriet|individual", person)) or bool(re.search(r"(?i)sole propriet", body))
    person = clean(re.sub(r"(?i)\(?\s*(?:sole\s+)?propriet(?:or|rix)\s*\)?", " ", person))
    if proprietor:
        out["applicant_type"], out["applicant_name"], out["signatory_name"] = "proprietor", trading or person, _title(person)
    elif person:
        out["applicant_type"], out["applicant_name"] = _type_from_name(person), person
    address = re.search(r"(?ims)^[^A-Za-z0-9\n]*Address\s*[:;]\s*(.+?)(?=^[^A-Za-z0-9\n]*(?:Who claim|Class|Mark|Goods|Trading|Trade Desc|Nationality|User|Dated)\b|\Z)", body)
    if address:
        out["registered_office"] = clean(address[1].replace("\n", " "))
    return out


def read_one(name: str, text: str, raw: bytes, sources: Optional[List[List[Dict[str, Any]]]] = None) -> Dict[str, Any]:
    """What one file gives: {kind, values, dated}. `text` is what the file says, `sources` its OCR lines."""
    kind = classify(text)
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    values: Dict[str, str] = {}
    dated = ""
    if kind == "gst":
        data: Dict[str, Any] = {}
        if name.lower().endswith(".pdf"):
            try:
                data = cert_readers._parse_gst_reg06_pdf(raw)
            except Exception:
                data = {}
        if not (data.get("legal_name") and data.get("full_address")):
            read = _gst_from_text(text)
            data = {**read, **{k: v for k, v in data.items() if v}}
        values["applicant_type"] = _type_of(str(data.get("constitution_raw") or data.get("constitution") or ""))
        legal, trade = clean(data.get("legal_name")), clean(data.get("trade_name"))
        if values["applicant_type"] == "proprietor":
            values["applicant_name"], values["signatory_name"] = trade, _title(legal)
        else:
            values["applicant_name"] = legal or trade
        values["registered_office"] = clean(data.get("full_address") or data.get("address"))
        m = _DATE.search(str(data.get("valid_from") or ""))
        dated = _iso(*m.groups()) if m else ""
    elif kind == "udyam":
        data = cert_readers._parse_udyam_pdf(raw, [text])
        firm = clean(data.get("enterprise_name"))
        values["applicant_name"] = firm
        values["applicant_type"] = _type_from_name(firm)
        address = [data.get("address"), data.get("city"), data.get("state"), data.get("pin")]
        values["registered_office"] = clean(", ".join(str(x) for x in address if x)) if data.get("address") else ""
        activity = clean(data.get("major_activity"))
        values["business"] = f"{activity} business" if activity else ""
        dated = str(data.get("date_of_incorporation") or "")[:10]
    elif kind == "startup":
        whole = re.sub(r"\s+", " ", text)
        m = re.search(r"certify that\s+(.+?)\s+incorporated as an? (.+?) on\s+(\d{1,2})-(\d{1,2})-(\d{4})", whole, re.I)
        if m:
            values["applicant_name"], values["applicant_type"] = clean(m[1]), _type_of(m[2])
            dated = _iso(m[3], m[4], m[5])
        m = re.search(r"working in\s*[‘'\"]?(.+?)[’'\"]?\s*Industry", whole, re.I)
        if m:
            values["business"] = clean(m[1]) + " business"
    elif kind == "incorporation":
        whole = re.sub(r"\s+", " ", text)
        m = re.search(r"certify that\s+(.+?)\s+(?:is|was)\s+(?:this day\s+)?incorporated", whole, re.I)
        if m:
            values["applicant_name"] = clean(m[1])
            values["applicant_type"] = "llp" if "LLPIN" in text.upper() else _type_from_name(values["applicant_name"]) or "company"
        m = re.search(r"Mailing Address as per record.*?office\s*:\s*(.+?)(?:\*\s*as issued|$)", whole, re.I)
        if m:
            address = m[1]
            if values.get("applicant_name"):
                address = re.sub(re.escape(values["applicant_name"]), "", address, flags=re.I)
            values["registered_office"] = clean(address)
    elif kind == "itr":
        values = _itr(text)
    elif kind == "tm_form":
        values = _tm_form(text)
        m = re.search(r"(?i)Dated(?: this)?\s*[:;]?\s*(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})", text)
        dated = _iso(*m.groups()) if m else ""
    elif kind == "pan":
        values = _pan(text, lines)
    elif kind == "aadhaar":
        values = _aadhaar(lines, sources or [[{"text": x} for x in lines]])
    return {"kind": kind, "values": {k: v for k, v in values.items() if v}, "dated": dated}


def _page_ocr(raw: bytes) -> str:
    """A photograph of a whole page (a certificate), read as one."""
    import pytesseract
    return pytesseract.image_to_string(page_draw.photo(raw, 2400, "L"), config="--psm 4", timeout=90)


def text_of(name: str, raw: bytes):
    """(text, OCR line sources) of a file. A certificate is read as whole pages; a PAN or Aadhaar card, which is
    small on its page, block by block (roc_reader_kyc)."""
    if name.lower().endswith(".pdf"):
        whole = "\n".join(cert_readers._pdf_page_texts(raw, MAX_PAGES))
    else:
        whole = _page_ocr(raw)
    if classify(whole) not in ("aadhaar", "pan", "other"):
        return whole, None
    sources = cards.card_sources(name, raw)
    seen = "\n".join(line["text"] for source in sources for line in source)
    return (whole + "\n" + seen).strip(), sources


def _second_reading(name: str, raw: bytes) -> str:
    """A photo, or a PDF that is only pictures, read by the backup reader; "" for any other file."""
    if not ocr_backup.available():
        return ""
    pictures: List[Any] = []
    try:
        if not name.lower().endswith(".pdf"):
            pictures.append(page_draw.photo(raw, ocr_backup.MAX_SIDE))
        else:
            import pdfplumber
            from pdf2image import convert_from_bytes
            with pdfplumber.open(io.BytesIO(raw)) as pdf:
                if _has_text_layer(pdf.pages[:MAX_PAGES]):
                    return ""
            for number in range(1, MAX_PAGES + 1):     # kept small: the backup reader never looks closer than this
                for picture in convert_from_bytes(raw, dpi=page_draw.dpi_for(raw, 200, number), first_page=number,
                                                  last_page=number, thread_count=1):
                    picture.thumbnail((ocr_backup.MAX_SIDE, ocr_backup.MAX_SIDE))
                    pictures.append(picture)
    except Exception:                                  # the first reading must still stand
        return ""
    return "\n".join(ocr_backup.as_text(lines) for lines in ocr_backup.read(pictures)).strip()


def from_a_scan(raw: bytes, parse, first: Dict[str, Any]) -> Dict[str, Any]:
    """For a certificate PDF that is only pictures: `parse` what the backup reader sees too, and keep whichever of the
    two fills more boxes (`first` for a PDF with text of its own)."""
    again = _second_reading("scan.pdf", raw)
    if not again:
        return first
    second = parse(again)
    filled = lambda data: sum(bool(value) for value in data.values())
    return second if filled(second) and filled(second) >= filled(first) else first


def scanned_gst(raw: bytes, pages: List[str]) -> Dict[str, str]:
    """The boxes of a scanned GST certificate, for the client's record."""
    text = "\n".join(pages)
    out = {key: clean(value) for key, value in from_a_scan(raw, _gst_from_text, _gst_from_text(text)).items() if value}
    if written := out.get("constitution_raw"):
        out["constitution"] = cert_readers.constitution_code(written)
    if number := re.search(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b", text):
        out["gstin"] = number[0]
    if address := out.get("full_address"):
        out["address"] = address
        if pin := re.search(r"\b\d{6}\b", address):
            out["pin"] = pin[0]
    return out


def _has_text_layer(sheets) -> bool:
    return any(not ocr_backup.weak(sheet.extract_text() or "") for sheet in sheets)


# ── putting the files together ───────────────────────────────────────────────

_PREFER = {
    "applicant_type": ("gst", "incorporation", "startup", "udyam", "pan"),
    "applicant_name": ("incorporation", "gst", "startup", "udyam"),
    "registered_office": ("gst", "udyam", "incorporation"),
    "signatory_name": ("aadhaar", "pan", "itr", "gst"),
    "signatory_address": ("aadhaar", "itr"),
    "business": ("udyam", "startup"),
}


def same(field: str, a: str, b: str) -> bool:
    words = lambda x: set(re.findall(r"[a-z0-9]+", x.lower().replace("private", "pvt").replace("limited", "ltd")))
    first, second = words(a), words(b)
    if not first or not second:
        return False
    if field in ("registered_office", "signatory_address"):
        pins = [set(re.findall(r"\b\d{6}\b", x)) for x in (a, b)]
        if pins[0] and pins[1] and not pins[0] & pins[1]:
            return False
        return len(first & second) >= 0.6 * min(len(first), len(second))
    if field == "business":
        return bool(first & second - {"business"})
    return first == second or (field == "signatory_name" and len(first & second) >= 2)


def merge(read: List[Dict[str, Any]]) -> Dict[str, Any]:
    """`read`: [{file, kind, values, dated}]. One value per field with where it came from, and every other value the
    papers give for it, for the person to choose from."""
    fields: List[Dict[str, Any]] = []
    chosen: Dict[str, str] = {}
    for key, label in FIELDS:
        order = _PREFER.get(key, ())
        options: List[Dict[str, Any]] = []
        for one in sorted(read, key=lambda x: order.index(x["kind"]) if x["kind"] in order else len(order)):
            value = one["values"].get(key)
            if not value:
                continue
            had = next((o for o in options if o["value"] == value or (key != "applicant_type" and same(key, o["value"], value))), None)
            if had is None:
                options.append(had := {"value": value, "from": []})
            if LABELS[one["kind"]] not in had["from"]:
                had["from"].append(LABELS[one["kind"]])
        if key == "applicant_type" and options and chosen.get("applicant_type") is None:
            options = options[:1] if any(x["kind"] in ("gst", "incorporation", "startup") for x in read
                                         if x["values"].get(key)) else options
        if key == "place" and not options:
            source = chosen.get("registered_office") or chosen.get("signatory_address")
            town = _city(source) if source else ""
            if town:
                held = next(f for f in fields if f["value"] == source)
                options = [{"value": town, "from": held["from"]}]
        if not options:
            continue
        chosen[key] = options[0]["value"]
        fields.append({"key": key, "label": label, "value": options[0]["value"], "from": options[0]["from"],
                       "choices": options if len(options) > 1 else []})
    dated = sorted((x["dated"], LABELS[x["kind"]]) for x in read if re.fullmatch(r"\d{4}-\d{2}-\d{2}", x.get("dated") or ""))
    return {"fields": fields, "oldest": {"date": dated[0][0], "document": dated[0][1]} if dated else None}


def read_file(name: str, raw: bytes) -> tuple:
    """(what was found or None, what to say about the file)."""
    try:
        text, sources = text_of(name, raw)
        one = read_one(name, text, raw, sources)
        # A shadowed or tilted photo can be half read and still sound sure, so a picture is read twice and the
        # reading that gives more details is kept. On a level tie the second one, except for a PAN or Aadhaar
        # card, which the first reads block by block.
        if again := _second_reading(name, raw):
            second = read_one(name, again, raw)
            card = one["kind"] in ("pan", "aadhaar") and bool(one["values"])
            if second["values"] and len(second["values"]) >= len(one["values"]) + card:
                one, text = second, again
    except Exception as exc:                          # one bad file must not lose the others
        return None, {"file": name, "kind": "", "note": f"Could not be opened ({type(exc).__name__}). Is it password-protected or damaged?"}
    if one["values"]:
        return {"file": name, **one}, {"file": name, "kind": LABELS[one["kind"]], "note": ""}
    why = "Nothing for the trademark documents was found in it." if text.strip() else "No text could be read from it."
    return None, {"file": name, "kind": LABELS[one["kind"]] if one["kind"] != "other" else "", "note": why}


def together(results: List[tuple]) -> Dict[str, Any]:
    """`results`: what read_file gave for each file."""
    return {**merge([found for found, _ in results if found]), "files": [note for _, note in results]}


def read_all(files: List[tuple]) -> Dict[str, Any]:
    """files: [(name, bytes)]."""
    return together([read_file(name, raw) for name, raw in files])

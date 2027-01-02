"""Readers for files downloaded from the GST portal other than JSON.

* GSTR-1 / GSTR-1A PDF  -> the same shape as ``parsers.parse_gstr1`` (table-level records, one per table and month)
* GSTR-3B PDF           -> the same shape as ``parsers.parse_gstr3b`` (one summary per month)
* GSTR-2B PDF           -> ITC summary only (kept for reference; invoice matching needs the JSON or Excel)
* GSTR-2B Excel         -> invoice-level records, the same shape as ``parsers.parse_gstr2b``
* Archives              -> ZIP, RAR, 7z and TAR, nested folders and archives inside archives

Every reader is defensive: a file it cannot read yields warnings, never an exception, and each PDF is
checked against its own printed totals so a misread figure is reported rather than silently used.
"""
from __future__ import annotations

import ctypes
import gc
import io
import logging
import os
import re
import shutil
import statistics
import subprocess
import tarfile
import tempfile
import zipfile
from datetime import date
from typing import Any, Callable, Dict, List, Optional, Tuple
from backend import ocr_backup, page_draw
from backend import pdf_text

log = logging.getLogger(__name__)

AMT = ("txval", "iamt", "camt", "samt", "csamt")
TAX = ("iamt", "camt", "samt", "csamt")
MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"]
_MON_RE = re.compile(r"\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b", re.I)
_GSTIN_RE = re.compile(r"\b([0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][0-9A-Z]Z[0-9A-Z])\b")
_AMOUNT_RE = re.compile(r"^\(?[-−–]?\s*₹?\s*[-−–]?\d[\d,]*\.\d{1,2}\)?$")
_DASH = {"-", "–", "—", "−", "NA", "N/A", "na", "n/a"}

MAX_MEMBERS = 3000
MAX_MEMBER_BYTES = 60 * 1024 * 1024
MAX_TOTAL_BYTES = 400 * 1024 * 1024


class ArchiveError(Exception):
    pass


# ── small helpers ────────────────────────────────────────────────────────────


def r2(v: float) -> float:
    return round(float(v or 0) + 0.0, 2)


def zero() -> Dict[str, float]:
    return {k: 0.0 for k in AMT}


def amount(cell: Any) -> Optional[float]:
    """'60,51,664.91' -> 6051664.91, '(1,200.00)' / '-84,158.52' -> negative, '-' / '' -> None."""
    if cell is None:
        return None
    if isinstance(cell, (int, float)):
        return float(cell)
    s = str(cell).strip().replace("₹", "").replace("Rs.", "").replace(" ", " ").strip()
    if not s or s in _DASH:
        return None
    neg = s.startswith("(") and s.endswith(")")
    s = s.strip("()").replace(",", "").replace(" ", "")
    s = s.replace("−", "-").replace("–", "-").replace("—", "-")
    if s.count("-") == 1 and s.startswith("-"):
        neg, s = True, s[1:]
    try:
        v = float(s)
    except ValueError:
        return None
    return -v if neg else v


def is_amount_token(tok: str) -> bool:
    t = tok.strip()
    return t in ("-", "–", "—") or bool(_AMOUNT_RE.match(t))


def norm(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "").replace("\n", " ")).strip()


def _fy_period(month_idx: int, fy_start: int) -> str:
    year = fy_start if month_idx >= 4 else fy_start + 1
    return f"{month_idx:02d}{year}"


def period_from_text(text: str, filename: str = "") -> str:
    """Return period MMYYYY from 'Financial year 2025-26' + 'Tax period April' (quarters -> last month)."""
    t = norm(text)
    fy = re.search(r"(?:financial\s+)?year\s*[:\-]?\s*(20\d{2})\s*[-–/]\s*(\d{2,4})", t, re.I)
    per = re.search(r"(?:tax\s+)?period\s*[:\-]?\s*((?:[A-Za-z]{3,9}[\s\-–,/]*(?:to|-|–)?\s*){1,3})", t, re.I)
    if fy and per:
        months = [m.group(1).lower()[:3] for m in _MON_RE.finditer(per.group(1))]
        if months:
            idx = [m[:3] for m in MONTHS].index(months[-1]) + 1
            return _fy_period(idx, int(fy.group(1)))
    m = re.search(r"(?<!\d)(0[1-9]|1[0-2])(20\d{2})(?!\d)", filename or "")
    if m:
        return f"{m.group(1)}{m.group(2)}"
    m = re.search(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*[\s\-']*(20\d{2}|\d{2})\b", t, re.I)
    if m:
        idx = [x[:3] for x in MONTHS].index(m.group(1).lower()[:3]) + 1
        y = int(m.group(2))
        return f"{idx:02d}{y + 2000 if y < 100 else y}"
    return ""


def first_day(period: str) -> str:
    try:
        return date(int(period[2:]), int(period[:2]), 1).isoformat()
    except Exception:
        return ""


def gstin_in(text: str) -> str:
    m = re.search(r"GSTIN[^A-Z0-9]{0,20}([0-9]{2}[A-Z0-9]{13})", text or "")
    if m and _GSTIN_RE.match(m.group(1)):
        return m.group(1)
    m = _GSTIN_RE.search(text or "")
    return m.group(1) if m else ""


# ── archives ─────────────────────────────────────────────────────────────────


def is_office_zip(content: bytes) -> bool:
    """True when a ZIP is really an Office / OpenDocument file (xlsx, docx, ods ...), whatever it is called.
    Tally and Busy save registers as "Sales_Register.xls" that are xlsx inside; opening those as archives
    unpacks the workbook's XML parts and the register is lost."""
    if content[:4] != b"PK\x03\x04":
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            names = set(z.namelist())
    except (zipfile.BadZipFile, OSError, ValueError):
        return False
    if "[Content_Types].xml" in names and any(n.startswith(("xl/", "word/", "ppt/")) for n in names):
        return True
    return "mimetype" in names and "content.xml" in names  # OpenDocument (.ods)


def archive_kind(name: str, content: bytes) -> str:
    low = (name or "").lower()
    head = content[:8]
    if low.endswith((".xlsx", ".xlsm", ".xltx", ".docx", ".pptx", ".ods")):
        return ""
    if is_office_zip(content):
        return ""
    if head[:4] == b"PK\x03\x04" or low.endswith(".zip"):
        return "zip"
    if head[:7] == b"Rar!\x1a\x07\x00" or head[:8] == b"Rar!\x1a\x07\x01\x00" or low.endswith(".rar"):
        return "rar"
    if head[:6] == b"7z\xbc\xaf\x27\x1c" or low.endswith(".7z"):
        return "7z"
    if low.endswith((".tar", ".tgz", ".tar.gz", ".tar.bz2", ".tbz2", ".tar.xz")):
        return "tar"
    return ""


def _skip_member(path: str) -> bool:
    base = path.replace("\\", "/").rsplit("/", 1)[-1]
    return (not base or "__MACOSX" in path or base.startswith((".", "~$")) or base.lower() in ("thumbs.db", "desktop.ini"))


def _with_tempfile(content: bytes, suffix: str, fn: Callable[[str], List[Tuple[str, bytes]]]) -> List[Tuple[str, bytes]]:
    fd, path = tempfile.mkstemp(suffix=suffix)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(content)
        return fn(path)
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def _rar_unrar_cffi(content: bytes) -> List[Tuple[str, bytes]]:
    from unrar.cffi import rarfile as unrar  # bundled UnRAR library (pip: unrar2-cffi)

    def run(path: str) -> List[Tuple[str, bytes]]:
        rf = unrar.RarFile(path)
        out = []
        for info in rf.infolist():
            name = info.filename
            if name.endswith("/") or getattr(info, "file_size", 0) > MAX_MEMBER_BYTES or _skip_member(name):
                continue
            if getattr(info, "is_dir", None) and info.is_dir():
                continue
            out.append((name, rf.read(name)))
        return out

    return _with_tempfile(content, ".rar", run)


def _libarchive(content: bytes) -> List[Tuple[str, bytes]]:
    import libarchive  # pip: libarchive-c (needs the system libarchive)

    out = []
    with libarchive.memory_reader(content) as arc:
        for entry in arc:
            if not entry.isfile or entry.size > MAX_MEMBER_BYTES or _skip_member(entry.pathname):
                continue
            out.append((entry.pathname, b"".join(entry.get_blocks())))
    return out


def _seven_zip_binary(content: bytes, suffix: str) -> List[Tuple[str, bytes]]:
    tool = shutil.which("7zz") or shutil.which("7z") or shutil.which("7za") or shutil.which("7zr")
    if not tool:
        raise ArchiveError("no 7-Zip binary")

    def run(path: str) -> List[Tuple[str, bytes]]:
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run([tool, "x", "-y", "-bd", f"-o{tmp}", path], check=True, capture_output=True, timeout=180)
            out = []
            for root, _dirs, files in os.walk(tmp):
                for f in files:
                    full = os.path.join(root, f)
                    rel = os.path.relpath(full, tmp)
                    if os.path.getsize(full) <= MAX_MEMBER_BYTES and not _skip_member(rel):
                        with open(full, "rb") as fh:
                            out.append((rel, fh.read()))
            return out

    return _with_tempfile(content, suffix, run)


def _rarfile(content: bytes) -> List[Tuple[str, bytes]]:
    import rarfile  # needs unrar/unar/bsdtar on PATH for compressed members

    out = []
    with rarfile.RarFile(io.BytesIO(content)) as rf:
        for info in rf.infolist():
            if info.is_dir() or info.file_size > MAX_MEMBER_BYTES or _skip_member(info.filename):
                continue
            out.append((info.filename, rf.read(info)))
    return out


def extract_archive(name: str, content: bytes) -> Optional[List[Tuple[str, bytes]]]:
    """(member path, bytes) for every file in an archive, or None when *content* is not an archive.

    Raises ArchiveError when it is an archive that cannot be opened (damaged, password-protected,
    or a format no installed library can read)."""
    kind = archive_kind(name, content)
    if not kind:
        return None
    members: List[Tuple[str, bytes]] = []
    if kind == "zip":
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as z:
                for info in z.infolist():
                    if info.is_dir() or info.file_size > MAX_MEMBER_BYTES or _skip_member(info.filename):
                        continue
                    if info.flag_bits & 0x1:
                        raise ArchiveError("The ZIP is password-protected. Remove the password and upload again.")
                    raw_name = info.filename
                    if not (info.flag_bits & 0x800):  # legacy cp437 names from Windows "Send to ZIP"
                        try:
                            raw_name = raw_name.encode("cp437").decode("utf-8")
                        except (UnicodeEncodeError, UnicodeDecodeError):
                            pass
                    members.append((raw_name, z.read(info)))
        except zipfile.BadZipFile:
            if name.lower().endswith(".zip"):
                raise ArchiveError("The ZIP file is damaged or incomplete. Download it again and re-upload.")
            return None
    elif kind == "tar":
        try:
            with tarfile.open(fileobj=io.BytesIO(content), mode="r:*") as t:
                for m in t.getmembers():
                    if not m.isfile() or m.size > MAX_MEMBER_BYTES or _skip_member(m.name):
                        continue
                    fh = t.extractfile(m)
                    if fh:
                        members.append((m.name, fh.read()))
        except tarfile.TarError as exc:
            raise ArchiveError(f"The TAR archive could not be opened ({exc}).")
    else:
        readers: List[Callable[[], List[Tuple[str, bytes]]]] = []
        if kind == "rar":
            readers.append(lambda: _rar_unrar_cffi(content))
        readers.append(lambda: _libarchive(content))
        readers.append(lambda: _seven_zip_binary(content, "." + kind))
        if kind == "rar":
            readers.append(lambda: _rarfile(content))
        errors = []
        for reader in readers:
            try:
                members = reader()
                if members:
                    break
                errors.append("no files")
            except ArchiveError as exc:
                errors.append(str(exc))
            except Exception as exc:  # missing library, damaged archive ...
                errors.append(f"{type(exc).__name__}: {exc}")
        else:
            log.warning("archive %s could not be opened: %s", name, errors)
            if any("password" in e.lower() or "encrypt" in e.lower() for e in errors):
                raise ArchiveError(f"The {kind.upper()} file is password-protected. Remove the password and upload again.")
            raise ArchiveError(f"The {kind.upper()} file could not be opened. Re-save it as a ZIP and upload again.")
    if len(members) > MAX_MEMBERS:
        raise ArchiveError(f"The archive has {len(members)} files; the limit is {MAX_MEMBERS}.")
    if sum(len(b) for _, b in members) > MAX_TOTAL_BYTES:
        raise ArchiveError("The archive is larger than 400 MB once extracted.")
    return [(p.replace("\\", "/").lstrip("/"), b) for p, b in members]


# ── PDF plumbing ─────────────────────────────────────────────────────────────


_LIBC: Any = None


def release_memory(full: bool = True) -> None:
    """Give memory freed by PDF parsing back to the operating system.

    pdfplumber builds a large object per character; once a file is parsed those objects are garbage, but
    CPython/glibc keep the freed heap reserved, so a server reading a set of portal PDFs grew by ~85 MB and
    never shrank (on a 512 MB instance that ended in an out-of-memory restart). A collection plus
    malloc_trim returns it: the 30-PDF SPECTEVO set now holds ~26 MB instead of ~85 MB."""
    global _LIBC
    if full:  # a full collection is slow on a big heap — once per uploaded file, not per PDF page/file
        gc.collect()
    try:
        if _LIBC is None:
            _LIBC = ctypes.CDLL("libc.so.6")
        _LIBC.malloc_trim(0)
    except Exception:  # not glibc (macOS / musl) — the gc pass alone still helps
        _LIBC = False




class PdfText:
    """Watermark-free text and table rows of a PDF, with an OCR fallback for scanned pages."""

    def __init__(self, content: bytes):
        self.tables: List[List[List[Optional[str]]]] = []
        self.lines: List[str] = []
        self.text = ""
        self.pages = 0
        self.error = ""
        self.ocr = False
        self._read(content)

    def _read(self, content: bytes) -> None:
        try:
            import pdfplumber
        except Exception:  # pragma: no cover - dependency is in requirements
            self.error = "PDF support is not installed on the server."
            return
        try:
            pdf = pdfplumber.open(io.BytesIO(content))
        except Exception as exc:
            name = type(exc).__name__.lower()
            self.error = ("The PDF is password-protected. Open it, print/save it without a password and upload again."
                          if "password" in name or "encrypt" in str(exc).lower() else "The PDF is damaged or not a PDF.")
            return
        texts = []
        try:
            self.pages = len(pdf.pages)
            for page in pdf.pages[:60]:
                try:
                    sizes = [c.get("size", 0) for c in page.chars]
                    body = statistics.median(sizes) if sizes else 10
                    limit = max(30.0, body * 3)

                    def keep(obj, limit=limit):
                        if obj.get("object_type") != "char":
                            return True
                        return obj.get("size", 0) < limit and obj.get("upright", True) is not False

                    clean = page.filter(keep)
                    t = clean.extract_text() or ""
                    texts.append(t)
                    try:
                        for tb in clean.extract_tables() or []:
                            self.tables.append([[None if c is None else norm(c) for c in row] for row in tb if row])
                    except Exception:
                        pass
                except Exception as exc:  # one bad page does not lose the rest
                    log.info("pdf page skipped: %s", exc)
        finally:
            pdf.close()
            del pdf
            release_memory()  # full pass: ~0.1 s per PDF, keeps peak memory ~50 MB lower
        self.text = "\n".join(texts)
        if len(self.text.strip()) < 40:
            self._ocr(content)
        self.lines = [norm(l) for l in self.text.splitlines() if norm(l)]

    def _ocr(self, content: bytes) -> None:
        if not shutil.which("tesseract"):
            self.error = "This PDF is a scanned image without text. Download the PDF again from the GST portal (not a scan) and upload it."
            return
        try:
            import pytesseract
            from pdf2image import convert_from_bytes

            texts = []
            for number in range(1, 13):                 # a page at a time: twelve together took 300 MB
                images = convert_from_bytes(content, dpi=page_draw.dpi_for(content, 300, number), first_page=number, last_page=number)
                if not images:
                    break
                texts.append(ocr_backup.one(images[0], pytesseract.image_to_string(images[0])))
            self.text = "\n".join(texts)
            self.ocr = True
        except Exception as exc:
            self.error = f"This PDF is a scanned image and could not be read ({type(exc).__name__})."

    # rows as (label, [cells after the label]) — from tables when the PDF has them, else from text lines
    def table_rows(self) -> List[List[Optional[str]]]:
        return [row for tb in self.tables for row in tb]

    def text_rows(self) -> List[Tuple[str, List[str]]]:
        """Split each text line into a label and the run of amounts at its end. A line made only of amounts
        takes the label of the text line before it (portal PDFs wrap long descriptions)."""
        out: List[Tuple[str, List[str]]] = []
        pending = ""
        for line in self.lines:
            toks = line.split(" ")
            i = len(toks)
            while i > 0 and is_amount_token(toks[i - 1]):
                i -= 1
            nums = toks[i:]
            label = " ".join(toks[:i]).strip()
            if nums and any(t not in ("-", "–", "—") for t in nums):
                out.append((label or pending, nums))
                pending = ""
            else:
                out.append((line, []))
                pending = line
        return out


_FORM_RE = re.compile(r"\bgstr[\s-]*(1a|3b|2b|2a|9c|9|1)\b", re.I)


def _kind_of(text: str) -> str:
    """The form named in the PDF's title. Only the first lines are looked at, because returns refer to other
    forms in their body (a GSTR-9 mentions GSTR-1 and GSTR-3B; a 2B advises on GSTR-3B tables)."""
    head = norm(text[:800])
    m = _FORM_RE.search(head)
    if not m:
        return ""
    return {"1a": "GSTR1A", "3b": "GSTR3B", "2b": "GSTR2B", "2a": "GSTR2A", "9c": "GSTR9C", "9": "GSTR9", "1": "GSTR1"}[m.group(1).lower()]


def first_page_text(content: bytes) -> str:
    """Text of page 1 only — enough to find the GSTIN when routing files in a bulk upload."""
    try:
        import pdfplumber

        with pdfplumber.open(io.BytesIO(content)) as pdf:
            return pdf_text.read(content, pdf.pages[:1])[0] if pdf.pages else ""
    except Exception:
        return ""


def detect_portal_pdf(content: bytes) -> Tuple[str, Optional[PdfText]]:
    pt = PdfText(content)
    return (_kind_of(pt.text) if pt.text else ""), pt


def _header_info(pt: PdfText, filename: str) -> Dict[str, Any]:
    t = pt.text
    info: Dict[str, Any] = {"gstin": gstin_in(t), "period": period_from_text(t, filename)}
    m = re.search(r"Legal name of the registered person\s*(.+)", t)
    if m:
        info["legal_name"] = norm(m.group(1))
    m = re.search(r"\bARN\b\s*[:\-]?\s*([A-Z]{2}[0-9A-Z]{10,16})", t)
    if m:
        info["arn"] = m.group(1)
    m = re.search(r"(?:ARN date|Date of ARN)\s*[:\-]?\s*(\d{2}[/-]\d{2}[/-]\d{4})", t, re.I)
    if m:
        info["arn_date"] = m.group(1)
    return info


# ── GSTR-1 / GSTR-1A PDF ─────────────────────────────────────────────────────

# section codes, matched against the description row that starts each table of the PDF
_G1_SECTIONS: List[Tuple[str, str]] = [
    (r"^4A\b", "B2B"), (r"^4B\b", "RCM"), (r"^5\s*[-–]", "B2CL"), (r"^6A\b", "EXP"), (r"^6B\b", "SEZ"), (r"^6C\b", "DE"),
    (r"^7\s*[-–]", "B2CS"), (r"^8\s*[-–]", "NIL"), (r"^9A\b", "AMD"),
    (r"^9B\b.*(CDNUR|unregistered)", "CDNUR"), (r"^9B\b", "CDNR"),
    (r"^9C\b.*(CDNURA|unregistered)", "AMD_CDNUR"), (r"^9C\b", "AMD_CDNR"), (r"^10\s*[-–]", "AMD_B2CS"),
    (r"^11A\s*\(1\)", "ADV"), (r"^11B\s*\(1\)", "ADJ"), (r"^11A\s*[-–]\s*amend", "AMD_ADV"), (r"^11B\s*[-–]\s*amend", "AMD_ADJ"),
    (r"^12\s*[-–]", "HSN"), (r"^13\s*[-–]", "DOCS"), (r"^14A\b", "AMD_ECO"), (r"^14\s*[-–]", "ECO_TCS"),
    (r"^15A\b", "AMD_95"), (r"^15\s*[-–]", "S95"),
]


def _g1_section(label: str) -> Optional[str]:
    for pat, key in _G1_SECTIONS:
        if re.search(pat, label, re.I):
            return key
    return None


def _sub_cat(label: str) -> Optional[str]:
    """Category named at the end of a heading or sub-heading ('... - B2B Reverse charge')."""
    low = label.lower()
    if "reverse charge" in low:
        return "RCM_OUT"
    if "sezwp/sezwop" in low or "table 6b" in low or "sez unit" in low:
        return "SEZ"
    if "– de" in low or "- de" in low or "deemed" in low or "table 6c" in low:
        return "DE"
    if "b2cl" in low or "table 5 " in low or "table 5)" in low or "lakh" in low:
        return "B2CL"
    if "export" in low or "table 6a" in low:
        return "EXP"
    if "b2c" in low or "table 7" in low:
        return "B2CS"
    if "b2b" in low or "table 4" in low:
        return "B2B"
    return None


def _g1_values_from_cells(cells: List[Optional[str]], cols: Dict[str, int]) -> Optional[Dict[str, Optional[float]]]:
    vals = {k: amount(cells[i]) if i < len(cells) else None for k, i in cols.items()}
    if all(v is None for v in vals.values()):
        return None
    return vals


def _g1_values_from_tokens(nums: List[str]) -> Optional[Dict[str, Optional[float]]]:
    v = [amount(t) for t in nums]
    if len(v) >= 5:
        v = v[-5:]
        return dict(zip(AMT, v))
    if len(v) == 3:
        return {"txval": v[0], "iamt": v[1], "camt": None, "samt": None, "csamt": v[2]}
    if len(v) == 1:
        return {"txval": v[0], "iamt": None, "camt": None, "samt": None, "csamt": None}
    if len(v) == 2:
        return {"txval": v[0], "iamt": v[1], "camt": None, "samt": None, "csamt": None}
    if len(v) == 4:
        return {"txval": v[0], "iamt": v[1], "camt": v[2], "samt": v[3], "csamt": None}
    return None


def _g1_rows(pt: PdfText) -> List[Tuple[str, Optional[Dict[str, Optional[float]]]]]:
    """(label, values or None for headings) in reading order."""
    rows: List[Tuple[str, Optional[Dict[str, Optional[float]]]]] = []
    trows = pt.table_rows()
    cols = {"txval": 3, "iamt": 4, "camt": 5, "samt": 6, "csamt": 7}
    numeric = 0
    for cells in trows:
        if not cells or not any(cells):
            continue
        low = [(c or "").lower() for c in cells]
        if any("integrated tax" in c for c in low) and any(c.startswith("value") for c in low):
            for i, c in enumerate(low):
                if c.startswith("value"):
                    cols["txval"] = i
                elif "integrated" in c:
                    cols["iamt"] = i
                elif "central" in c:
                    cols["camt"] = i
                elif "state" in c:
                    cols["samt"] = i
                elif c.startswith("cess"):
                    cols["csamt"] = i
            continue
        label = cells[0] or ""
        vals = _g1_values_from_cells(cells, cols) if len(cells) > 3 else None
        if vals is None and len(cells) >= 2 and len(cells) <= 3:
            # two-column layouts: label | value
            v = amount(cells[-1])
            vals = {"txval": v, "iamt": None, "camt": None, "samt": None, "csamt": None} if v is not None else None
        if vals is not None:
            numeric += 1
        rows.append((label, vals))
    if numeric >= 3:
        return rows
    # text layout (no ruled tables)
    rows = []
    prev = ""
    for label, nums in pt.text_rows():
        if not nums:
            rows.append((label, None))
            prev = label
            continue
        # drop "No. of records" and "Document Type" words from the label
        lab = re.sub(r"(^|\s+)\d+\s*(Invoice|Note|Net Value|Document(?:/Net Value)?|NA|All Documents)?\s*$", "", label, flags=re.I).strip()
        rows.append((lab or prev, _g1_values_from_tokens(nums)))
    return rows


def _clean_vals(vals: Optional[Dict[str, Optional[float]]]) -> Dict[str, float]:
    return {k: r2((vals or {}).get(k) or 0.0) for k in AMT}


def _nonzero(v: Dict[str, float]) -> bool:
    return any(abs(v.get(k) or 0) >= 0.005 for k in AMT)


def parse_gstr1_pdf(pt: PdfText, filename: str, make_rec: Callable[..., dict], form: str = "GSTR1") -> Dict[str, Any]:
    info = _header_info(pt, filename)
    period = info.get("period") or ""
    warnings: List[str] = []
    if not period:
        warnings.append("Could not find the tax period in the PDF; name the file like GSTR1_<GSTIN>_MMYYYY.pdf and upload again.")
    tag = "G1A" if form == "GSTR1A" else "G1"
    records: List[dict] = []
    nil = {"exempt": 0.0, "nil": 0.0, "nongst": 0.0}
    adv, adj = zero(), zero()
    amendments: List[dict] = []
    total_liab: Optional[Dict[str, float]] = None
    hsn_total: Optional[Dict[str, float]] = None
    eco_tcs = zero()
    section: Optional[str] = None
    sub: Optional[str] = None
    heading = ""
    seen_sub: Dict[str, bool] = {}
    section_totals: Dict[str, Dict[str, float]] = {}

    def add(cat: str, doc: str, vals: Dict[str, float], table: str, rcm: bool = False) -> None:
        if not _nonzero(vals):
            return
        records.append(make_rec("gstr1", period=period, cat=cat, doc=doc, inv_no=f"PDF-{tag}-{period}-{table}",
                                date=first_day(period), rcm=rcm, summary=True, name=f"GSTR-1 Table {table} (PDF total)",
                                **vals))

    def add_note(cat: str, vals: Dict[str, float], table: str, rcm: bool = False) -> None:
        if not _nonzero(vals):
            return
        net = vals["txval"] + sum(vals[k] for k in TAX)
        if net < 0:
            add(cat, "CN", {k: r2(-vals[k]) for k in AMT}, table, rcm)
        else:
            add(cat, "DN", vals, table, rcm)

    def amend(cat: str, vals: Dict[str, float], table: str) -> None:
        if _nonzero(vals):
            amendments.append({"period": period, "table": table, "cat": cat, **vals})

    for label, raw in _g1_rows(pt):
        lab = norm(label)
        low = lab.lower()
        if raw is None:
            sec = _g1_section(lab)
            if sec:
                section, heading, sub = sec, lab, _sub_cat(lab)
            elif section in ("CDNR", "AMD_CDNR") and ("notes issued" in low or "credit / debit" in low or "credit/debit" in low):
                sub = _sub_cat(lab)
            continue
        vals = _clean_vals(raw)
        if low.startswith("total liability"):
            total_liab = vals
            continue
        if section is None:
            continue
        is_total = low.startswith("total") or low == ""
        if section == "B2B" and is_total:
            add("B2B", "INV", vals, "4A")
        elif section == "RCM" and is_total:
            add("RCM_OUT", "INV", vals, "4B", rcm=True)
        elif section == "B2CL" and is_total:
            add("B2CL", "INV", vals, "5")
        elif section in ("EXP", "SEZ"):
            wp, wop = ("EXPWP", "EXPWOP") if section == "EXP" else ("SEZWP", "SEZWOP")
            tbl = "6A" if section == "EXP" else "6B"
            if re.search(rf"\b{wop.lower()}\b", low):
                seen_sub[section] = True
                add(wop, "INV", {**vals, "iamt": 0.0, "camt": 0.0, "samt": 0.0, "csamt": 0.0}, f"{tbl}-{wop}")
            elif re.search(rf"\b{wp.lower()}\b", low):
                seen_sub[section] = True
                add(wp, "INV", vals, f"{tbl}-{wp}")
            elif is_total:
                section_totals[section] = vals
        elif section == "DE" and is_total:
            add("DE", "INV", vals, "6C")
        elif section == "B2CS" and is_total:
            add("B2CS", "INV", vals, "7")
        elif section == "NIL":
            if re.search(r"\bnil\b", low) and "total" not in low:
                nil["nil"] += vals["txval"]
            elif "exempt" in low:
                nil["exempt"] += vals["txval"]
            elif "non" in low and "gst" in low:
                nil["nongst"] += vals["txval"]
        elif section == "AMD" and "differential" in low:
            cat = _sub_cat(heading) or "B2B"
            cat = {"EXP": "EXPWP", "SEZ": "SEZWP"}.get(cat, cat)
            amend(cat, vals, "9A")
        elif section == "CDNR" and "net total" in low:
            cat = sub or "B2B"
            cat = {"SEZ": "SEZWP" if any(vals[k] for k in TAX) else "SEZWOP"}.get(cat, cat)
            add_note(cat, vals, f"9B-CDNR-{cat}", rcm=(cat == "RCM_OUT"))
        elif section == "CDNUR" and low.startswith("-"):
            cat = "EXPWOP" if "expwop" in low else "EXPWP" if "expwp" in low else "B2CL"
            add_note(cat, vals, f"9B-CDNUR-{cat}")
        elif section in ("AMD_CDNR", "AMD_CDNUR") and "differential" in low:
            amend("B2B" if section == "AMD_CDNR" else "B2CL", vals, "9C")
        elif section == "AMD_B2CS" and "differential" in low:
            amend("B2CS", vals, "10")
        elif section == "ADV" and is_total:
            for k in AMT:
                adv[k] += vals[k]
        elif section == "ADJ" and is_total:
            for k in AMT:
                adj[k] += vals[k]
        elif section == "AMD_ADV" and low == "total":
            for k in AMT:
                adv[k] += vals[k]
        elif section == "AMD_ADJ" and low == "total":
            for k in AMT:
                adj[k] += vals[k]
        elif section == "HSN" and is_total:
            hsn_total = vals
        elif section == "ECO_TCS" and is_total:
            eco_tcs = vals
        elif section == "ECO_TCS" and "9(5)" in low:
            add("ECO95_SUP", "INV", vals, "14b")
        elif section == "S95" and is_total:
            add("ECO", "INV", vals, "15")
        elif section == "AMD_95" and "differential" in low:
            amend("ECO", vals, "15A")
    # older layouts print only a total for exports / SEZ
    for sec, tot in section_totals.items():
        if sec in ("EXP", "SEZ") and not seen_sub.get(sec):
            wp, wop = ("EXPWP", "EXPWOP") if sec == "EXP" else ("SEZWP", "SEZWOP")
            add(wp if any(tot[k] for k in TAX) else wop, "INV", tot, "6A" if sec == "EXP" else "6B")

    # self-check against the PDF's own "Total Liability" line (tax heads only — the value line differs between layouts)
    if total_liab is not None:
        calc = zero()
        for r in records:
            if r["cat"] in ("RCM_OUT", "EXPWOP", "SEZWOP", "ECO", "ECO95_SUP"):
                continue
            sgn = -1 if r["doc"] == "CN" else 1
            for k in AMT:
                calc[k] += sgn * (r.get(k) or 0)
        for a in amendments:
            if a["cat"] in ("RCM_OUT", "EXPWOP", "SEZWOP", "ECO"):
                continue
            for k in AMT:
                calc[k] += a.get(k) or 0
        for k in AMT:
            calc[k] += adv[k] - adj[k]
        off = [k for k in TAX if abs(calc[k] - total_liab[k]) > 1.0]
        if off:
            warnings.append(f"GSTR-1 {period}: the tables read from the PDF add up to tax "
                            f"{r2(sum(calc[k] for k in TAX)):,.2f} but the PDF shows total liability "
                            f"{r2(sum(total_liab[k] for k in TAX)):,.2f}. Check this month against the portal or upload the JSON.")
    if not records and not any(nil.values()) and total_liab is None:
        warnings.append("No GSTR-1 tables were found in this PDF.")

    meta = {
        "source": "pdf", "form": "GSTR-1A" if form == "GSTR1A" else "GSTR-1", "summary_only": True,
        "periods": [period] if period else [], "hsn": [],
        "nil": {k: r2(v) for k, v in nil.items()},
        "advances": {k: r2(v) for k, v in adv.items()}, "advances_adjusted": {k: r2(v) for k, v in adj.items()},
        "amendments": amendments, "total_liability": total_liab, "hsn_total": hsn_total,
        "eco_tcs": {k: r2(v) for k, v in eco_tcs.items()},
        **{k: v for k, v in info.items() if k != "period"},
    }
    if pt.ocr:
        warnings.append("Read from a scanned image (OCR) — check the figures.")
    return {"records": records, "meta": meta, "warnings": warnings}


# ── GSTR-3B PDF ──────────────────────────────────────────────────────────────


def _amt5(nums: List[Optional[float]]) -> Dict[str, float]:
    n = (list(nums) + [None] * 5)[:5]
    return {k: r2(v or 0) for k, v in zip(AMT, n)}


def _amt4(nums: List[Optional[float]]) -> Dict[str, float]:
    n = (list(nums) + [None] * 4)[:4]
    return {"txval": 0.0, **{k: r2(v or 0) for k, v in zip(TAX, n)}}


def _rows_3b(pt: PdfText) -> List[Tuple[str, List[Optional[float]]]]:
    rows: List[Tuple[str, List[Optional[float]]]] = []
    trows = pt.table_rows()
    numeric = 0
    for cells in trows:
        if not cells or not cells[0]:
            continue
        nums_raw = cells[1:]
        if any(c and (amount(c) is not None) for c in nums_raw):
            numeric += 1
            # keep positions: '-' and '' -> None; collapse merged-cell Nones that pdfplumber adds after the label
            rows.append((cells[0], [amount(c) for c in nums_raw if c is not None]))
        else:
            rows.append((cells[0], []))
    if numeric >= 8:
        return rows
    rows = []
    for label, nums in pt.text_rows():
        rows.append((label, [amount(t) for t in nums]))
    return rows


def parse_gstr3b_pdf(pt: PdfText, filename: str) -> Dict[str, Any]:
    info = _header_info(pt, filename)
    period = info.get("period") or ""
    warnings: List[str] = []
    if not period:
        warnings.append("Could not find the tax period in the PDF; name the file like GSTR3B_<GSTIN>_MMYYYY.pdf and upload again.")
    out: Dict[str, Any] = {
        "period": period, "osup_det": zero(), "osup_zero": zero(), "osup_nil_exmp": zero(), "isup_rev": zero(),
        "osup_nongst": zero(), "eco": zero(), "itc_avl": {}, "itc_rev": {}, "itc_inelg": {}, "itc_net": zero(),
        "inward": {}, "interest_declared": zero(), "source": "pdf",
    }
    paid = {"cash": {k: 0.0 for k in AMT}, "itc": {k: 0.0 for k in AMT}, "interest": 0.0, "late_fee": 0.0,
            "itc_detail": {k: 0.0 for k in ("i_pdi", "i_pdc", "i_pds", "c_pdi", "c_pdc", "s_pdi", "s_pds", "cs_pdcs")}}
    has_payment = False
    found = set()
    itc_ctx = ""
    pay_ctx = ""
    net_payable: Dict[str, float] = {}
    for label, nums in _rows_3b(pt):
        low = norm(label).lower()
        low_c = re.sub(r"\(\s*([a-z0-9]+)\s*\)", r"(\1)", low)
        if not nums:
            if low_c.startswith("a. itc available") or low_c.startswith("(a) itc available"):
                itc_ctx = "A"
            elif low_c.startswith("b. itc reversed") or low_c.startswith("(b) itc reversed"):
                itc_ctx = "B"
            elif low_c.startswith("d.") or low_c.startswith("(d) ineligible"):
                itc_ctx = "D"
            elif low_c.startswith("(a) other than reverse charge"):
                pay_ctx = "A"
            elif low_c.startswith("(b) reverse charge"):
                pay_ctx = "B"
            elif "6.1" in low_c and "payment" in low_c:
                pay_ctx = "A"
            continue
        if low_c.startswith("a. itc available"):
            itc_ctx = "A"
            continue
        if low_c.startswith("b. itc reversed"):
            itc_ctx = "B"
            continue
        if low_c.startswith("c. net itc"):
            out["itc_net"] = _amt4(nums)
            found.add("itc_net")
            itc_ctx = "C"
            continue
        if low_c.startswith("d."):
            itc_ctx = "D"
            continue
        if low_c.startswith("(a) outward taxable"):
            out["osup_det"] = _amt5(nums); found.add("3.1a")
        elif low_c.startswith("(b) outward taxable"):
            out["osup_zero"] = _amt5(nums); found.add("3.1b")
        elif low_c.startswith("(c) other outward") or (low_c.startswith("(c)") and "nil" in low_c and "outward" in low_c):
            out["osup_nil_exmp"] = _amt5(nums[:1])
        elif low_c.startswith("(d) inward supplies"):
            out["isup_rev"] = _amt5(nums); found.add("3.1d")
        elif low_c.startswith("(e) non-gst") or low_c.startswith("(e) non gst"):
            out["osup_nongst"] = _amt5(nums[:1])
        elif low_c.startswith("(i) taxable supplies on which electronic commerce"):
            out["eco"] = _amt5(nums)
        elif re.match(r"^\(([1-5])\)", low_c) and itc_ctx in ("A", "B", "D"):
            n = re.match(r"^\(([1-5])\)", low_c).group(1)
            vals = _amt4(nums[-4:] if len(nums) >= 4 else nums)
            if itc_ctx == "A":
                ty = {"1": "IMPG", "2": "IMPS", "3": "ISRC", "4": "ISD", "5": "OTH"}[n]
                out["itc_avl"][ty] = vals
                found.add("4A")
            elif itc_ctx == "B" and n in ("1", "2"):
                out["itc_rev"]["RUL" if n == "1" else "OTH"] = vals
            elif itc_ctx == "D" and n in ("1", "2"):
                out["itc_inelg"]["RUL" if n == "1" else "OTH"] = vals
        elif low_c.startswith("from a supplier under composition") or low_c.startswith("from a supplier under compositon"):
            out["inward"]["GST"] = {"inter": r2(nums[0] or 0) if nums else 0.0, "intra": r2(nums[1] or 0) if len(nums) > 1 else 0.0}
        elif low_c.startswith("non gst supply") or low_c.startswith("non-gst supply"):
            out["inward"]["NONGST"] = {"inter": r2(nums[0] or 0) if nums else 0.0, "intra": r2(nums[1] or 0) if len(nums) > 1 else 0.0}
        elif low_c.startswith("interest paid") or low_c == "interest":
            out["interest_declared"] = _amt4(nums[-4:])
        elif pay_ctx and re.match(r"^(integrated|central|state|cess)", low_c):
            head = {"integrated": "iamt", "central": "camt", "state": "samt", "cess": "csamt"}[re.match(r"^(integrated|central|state|cess)", low_c).group(1)]
            v = [x or 0.0 for x in nums]
            if len(v) >= 10:
                payable, net, pi, pc, ps, pcs, cash, intr, lf = v[0], v[2], v[3], v[4], v[5], v[6], v[7], v[8], v[9]
            elif len(v) == 9:
                payable, pi, pc, ps, pcs, cash, intr, lf = v[0], v[1], v[2], v[3], v[4], v[6], v[7], v[8]
                net = payable
            elif len(v) == 8:
                payable, pi, pc, ps, pcs, cash, intr, lf = v
                net = payable
            else:
                continue
            has_payment = True
            paid["cash"][head] += cash
            paid["interest"] += intr
            paid["late_fee"] += lf
            if pay_ctx == "A":
                det = paid["itc_detail"]
                if head == "iamt":
                    det["i_pdi"] += pi; det["i_pdc"] += pc; det["i_pds"] += ps
                elif head == "camt":
                    det["c_pdi"] += pi; det["c_pdc"] += pc
                elif head == "samt":
                    det["s_pdi"] += pi; det["s_pds"] += ps
                else:
                    det["cs_pdcs"] += pcs
                net_payable[head] = net_payable.get(head, 0.0) + net - (pi + pc + ps + pcs) - cash
    det = paid["itc_detail"]
    paid["itc"]["iamt"] = det["i_pdi"] + det["i_pdc"] + det["i_pds"]
    paid["itc"]["camt"] = det["c_pdi"] + det["c_pdc"]
    paid["itc"]["samt"] = det["s_pdi"] + det["s_pds"]
    paid["itc"]["csamt"] = det["cs_pdcs"]
    paid = {"cash": {k: r2(v) for k, v in paid["cash"].items()}, "itc": {k: r2(v) for k, v in paid["itc"].items()},
            "interest": r2(paid["interest"]), "late_fee": r2(paid["late_fee"]),
            "itc_detail": {k: r2(v) for k, v in det.items()}}
    out["paid"] = paid
    out["has_payment"] = has_payment
    for ty in ("IMPG", "IMPS", "ISRC", "ISD", "OTH"):
        out["itc_avl"].setdefault(ty, zero())
    for ty in ("RUL", "OTH"):
        out["itc_rev"].setdefault(ty, zero())
        out["itc_inelg"].setdefault(ty, zero())
    # self-checks
    if "3.1a" not in found and "4A" not in found:
        warnings.append("No GSTR-3B tables were found in this PDF.")
    else:
        if "itc_net" in found:
            for k in TAX:
                calc = sum(v[k] for v in out["itc_avl"].values()) - sum(v[k] for v in out["itc_rev"].values())
                if abs(calc - out["itc_net"][k]) > 1.0:
                    warnings.append(f"GSTR-3B {period}: Table 4 does not add up (4A − 4B ≠ 4C for {k[:1].upper()}GST). Check the PDF.")
                    break
        bad = [k for k, v in net_payable.items() if abs(v) > 2.0]
        if bad:
            warnings.append(f"GSTR-3B {period}: Table 6.1 payment does not add up for {', '.join(bad)} — check the figures.")
    if pt.ocr:
        warnings.append("Read from a scanned image (OCR) — check the figures.")
    meta = {"periods": [out], "source": "pdf", "summary_only": True, **{k: v for k, v in info.items() if k != "period"}}
    return {"meta": meta, "warnings": warnings}


# ── GSTR-2B PDF (summary) ────────────────────────────────────────────────────


def parse_gstr2b_pdf(pt: PdfText, filename: str) -> Dict[str, Any]:
    info = _header_info(pt, filename)
    summary = []
    rows = pt.table_rows() or [[lab, *nums] for lab, nums in pt.text_rows()]
    part = ""
    for cells in rows:
        if not cells:
            continue
        txt = " ".join(c for c in cells if c and amount(c) is None)
        if re.search(r"\bpart\s*[ab]\b", txt, re.I):
            part = txt
        nums = [amount(c) for c in cells if c and amount(c) is not None]
        if len(nums) >= 4 and txt:
            summary.append({"part": norm(part), "heading": norm(txt), **_amt4(nums[-4:])})
    return {"meta": {"source": "pdf", "itc_summary": summary, "periods": [info["period"]] if info.get("period") else [],
                     **{k: v for k, v in info.items() if k != "period"}},
            "warnings": ["GSTR-2B PDF has only summary totals — it is kept for reference. For Table 8A and supplier-wise "
                         "matching upload the GSTR-2B JSON or Excel (same page on the portal)."]}


# ── GSTR-2B Excel from the portal ────────────────────────────────────────────

_2B_SHEETS = {
    "b2b": ("B2B", False), "b2ba": ("B2B", True), "b2b-cdnr": ("B2B", False), "b2b-cdnra": ("B2B", True),
    "isd": ("ISD", False), "isda": ("ISD", True), "impg": ("IMPG", False), "impgsez": ("IMPG", False),
}


def is_portal_2b_workbook(sheets: List[Tuple[str, List[List[Any]]]]) -> bool:
    names = {s.strip().lower() for s, _ in sheets}
    if "b2b" not in names:
        return False
    for _s, rows in sheets[:3]:
        for row in rows[:12]:
            if any(isinstance(c, str) and re.search(r"gstr[\s-]*2b", c, re.I) for c in row):
                return True
    return "itc available" in names or "read me" in names


def _flat_headers(rows: List[List[Any]], start: int, end: int) -> List[str]:
    width = max((len(r) for r in rows[start:end]), default=0)
    levels = []
    for r in rows[start:end]:
        cells = list(r) + [None] * (width - len(r))
        carried, last = [], None
        for c in cells:
            if c not in (None, ""):
                last = norm(c)
            carried.append(last)
        levels.append((cells, carried))
    names = []
    for j in range(width):
        parts = []
        for li, (cells, carried) in enumerate(levels):
            is_last = li == len(levels) - 1
            v = cells[j] if is_last else carried[j]
            if v not in (None, "") and (not parts or norm(v) != parts[-1]):
                parts.append(norm(v))
        names.append(" | ".join(parts).lower())
    return names


def _looks_like_data(row: List[Any]) -> bool:
    vals = [c for c in row if c not in (None, "")]
    if len(vals) < 3:
        return False
    for c in vals:
        if isinstance(c, (int, float)) and not isinstance(c, bool):
            return True
        if isinstance(c, str) and (_GSTIN_RE.match(c.strip()) or re.match(r"^\d{2}[/-]\d{2}[/-]\d{4}$", c.strip())):
            return True
        if hasattr(c, "year"):
            return True
    return False


def _find(names: List[str], *keys: str, last: bool = False, within: Optional[str] = None) -> Optional[int]:
    hits = [i for i, n in enumerate(names) if any(k in n for k in keys) and (within is None or within in n)]
    if not hits:
        return None
    return hits[-1] if last else hits[0]


def parse_gstr2b_excel(sheets: List[Tuple[str, List[List[Any]]]], filename: str, make_rec: Callable[..., dict],
                       parse_date: Callable[[Any], str], with_value: bool = False) -> Dict[str, Any]:
    """with_value: also give each record the invoice value printed in the sheet (used by Databridge)."""
    period, gstin, fy_start = "", "", None
    for _s, rows in sheets[:2]:
        for row in rows[:20]:
            cells = [norm(c) for c in row if c not in (None, "")]
            if len(cells) >= 2:
                k, v = cells[0].lower(), cells[1]
                if k.startswith("financial year"):
                    m = re.match(r"(20\d{2})", v)
                    fy_start = int(m.group(1)) if m else None
                elif k.startswith("tax period") and fy_start:
                    mm = _MON_RE.search(v)
                    if mm:
                        period = _fy_period([x[:3] for x in MONTHS].index(mm.group(1).lower()[:3]) + 1, fy_start)
                elif k == "gstin" and _GSTIN_RE.match(v):
                    gstin = v
    if not period:
        period = period_from_text("", filename)
    records: List[dict] = []
    per_sheet: Dict[str, int] = {}
    for title, rows in sheets:
        key = title.strip().lower()
        if key not in _2B_SHEETS:
            continue
        cat, amended = _2B_SHEETS[key]
        first = next((i for i, r in enumerate(rows) if i >= 3 and _looks_like_data(r)), None)
        if first is None:
            continue
        hstart = next((i for i in range(3, first) if sum(1 for c in rows[i] if c not in (None, "")) >= 2), max(first - 2, 0))
        names = _flat_headers(rows, hstart, first)
        c_gstin = _find(names, "gstin of supplier", "gstin of isd", "gstin of eco", last=True)
        c_name = _find(names, "trade/legal name", last=True)
        if cat == "ISD":  # ISD sheets also carry the original invoice number / date of the supplier: not the document
            c_no = _find(names, "isd document number", last=True)
            c_orig = _find(names, "document number") if amended else None
            c_type = _find(names, "isd document type", last=True)
            c_date = _find(names, "isd document date", last=True)
        elif cat == "IMPG":
            c_no, c_orig, c_type = _find(names, "bill of entry details | number"), None, None
            c_date = _find(names, "bill of entry details | date")
        else:
            c_no = _find(names, "invoice number", "note number", "document number", last=True)
            c_orig = _find(names, "invoice number", "note number", "document number") if amended else None
            c_type = _find(names, "note type", "document type", last=True)
            c_date = _find(names, "invoice date", "note date", "document date", last=True)
        c_port = _find(names, "port code")
        c_pos = _find(names, "place of supply", last=True)
        c_rcm = _find(names, "reverse charge", last=True)
        c_tx = _find(names, "taxable value", last=True)
        c_val = _find(names, "invoice value", "note value", last=True) if with_value else None
        grp = "tax amount" if any("tax amount" in n for n in names) else "amount of tax" if any("amount of tax" in n for n in names) else \
            "input tax distribution" if any("input tax distribution" in n for n in names) else None
        c_i = _find(names, "integrated tax", within=grp, last=bool(amended and grp is None))
        c_c = _find(names, "central tax", within=grp)
        c_s = _find(names, "state/ut tax", "state tax", within=grp)
        c_cs = _find(names, "cess", within=grp)
        c_itc = _find(names, "itc availability", "eligibility of itc", last=True)
        if c_no is None or c_i is None:
            continue

        def cell(row, i):
            return row[i] if i is not None and i < len(row) else None

        n = 0
        for row in rows[first:]:
            no = cell(row, c_no)
            if no in (None, "") or (isinstance(no, str) and no.strip().lower().startswith("total")):
                continue
            typ = str(cell(row, c_type) or "").lower()
            doc = "CN" if "credit" in typ else "DN" if "debit" in typ else "INV"
            inv_no = str(no).strip()
            if cat == "IMPG":
                inv_no = f"BOE-{str(cell(row, c_port) or '').strip()}-{inv_no}"
            itc = str(cell(row, c_itc) or "Yes").strip().lower()
            records.append(make_rec(
                "gstr2b", period=period, cat=cat, doc=doc, amended=amended,
                orig_inv=str(cell(row, c_orig) or "").strip() if c_orig is not None and c_orig != c_no else "",
                gstin=str(cell(row, c_gstin) or "").strip().upper(), name=str(cell(row, c_name) or "").strip(),
                inv_no=inv_no, date=parse_date(cell(row, c_date)), pos=str(cell(row, c_pos) or "").strip(),
                rcm=str(cell(row, c_rcm) or "No").strip().lower() in ("yes", "y"),
                itc_avl=not (itc.startswith("no") or itc == "n"),
                txval=0 if cat == "ISD" else amount(cell(row, c_tx)) or 0, iamt=amount(cell(row, c_i)) or 0,
                camt=amount(cell(row, c_c)) or 0, samt=amount(cell(row, c_s)) or 0, csamt=amount(cell(row, c_cs)) or 0,
                **({"val": amount(cell(row, c_val)) or 0} if with_value else {})))
            n += 1
        per_sheet[title] = n
    warnings = []
    if not period:
        warnings.append("Could not find the 2B tax period in the workbook (Read me sheet).")
    meta = {"periods": [period] if period else [], "source": "portal_excel", "sheets": per_sheet}
    if gstin:
        meta["gstin"] = gstin
    return {"records": records, "meta": meta, "warnings": warnings}

"""ROC Sphere → Pvt Annual Compliance: upload the year's papers, check what was read, then save.

Reading a long scan takes a while, so an upload starts a job that the screen asks about. The job lives in this
server's memory for an hour and is never written to the database: the files are read and discarded, and only the
details the person approves are saved (to the ROC company and, by the rules below, the client record).
Client record rules: blank details are filled; a different value changes only when ticked; the saved email stays;
directors are added, never removed.
"""
from __future__ import annotations

import re
import asyncio
import hashlib
import json
import logging
import os
import pickle
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from typing import Annotated, Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field, field_validator

from backend import roc_filed_forms
from backend import roc_meeting_link
from backend import roc_other_papers
from backend import roc_reader_ai
from backend import roc_reader_learn as learn
from backend import roc_reader_review as review_of
from backend import roc_sphere
from backend.roc_parts import need_part, part_of
from backend import server_memory
from backend.roc_errors import ExplainedRoute
from backend.dependencies import check_module_permission, db
from backend.models import User

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/roc-sphere/reader", tags=["ROC document reading"], route_class=ExplainedRoute)
VIEW = check_module_permission("roc_sphere", "view")
EDIT = check_module_permission("roc_sphere", "edit")

MAX_FILE = 25 * 1024 * 1024
MAX_CARD = 8 * 1024 * 1024
MAX_CARDS = 30
MAX_ALL_CARDS = 40 * 1024 * 1024
MAX_IN_SLOT = 10                      # files added to one upload card
KEEP_SECONDS = 3600
MAX_JOBS = 12
READ_LIMIT = 20 * 60                           # a reading that takes longer than this is stopped
WORKER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "roc_reader_worker.py")
JOBS: Dict[str, Dict[str, Any]] = {}
_ONE_AT_A_TIME = asyncio.Semaphore(1)          # OCR uses a whole processor core
_RUNNING: set = set()
LEARNED = "roc_reader_learned"
AI_SETTING = "roc_ai_reader"


async def _learned() -> Dict[str, Any]:
    """What earlier corrections taught the reader: one small record for the firm."""
    try:
        saved = await db.roc_doc_settings.find_one({"type": LEARNED}, {"_id": 0}) or {}
    except Exception:                                    # reading the papers matters more
        logger.warning("roc reader: what was learnt could not be loaded", exc_info=True)
        saved = {}
    return {key: saved.get(key) or {} for key in learn.empty()}


async def _learn(result: Dict[str, Any], values: Dict[str, Any], directors: List[Dict[str, Any]]) -> None:
    """Keeps what the person corrected, for the papers read next."""
    try:
        known = await _learned()
        read = {r["key"]: r["current"] for r in result.get("figures", []) + result.get("balance", [])}
        typed = {k[4:]: review_of.to_number(v) for k, v in values.items() if k.startswith("row:") and str(v).strip()}
        words = known["words"]
        for person in (result.get("kyc") or {}).get("people", []):
            final = next((d.get("address") for d in directors if d.get("name") == person["director"]), "")
            if final:
                words = learn.learn_words(person.get("address_read", ""), final, words)
        entry = {"labels": learn.learn_labels(result.get("lines", []), typed, read, known["labels"]), "words": words,
                 "auditors": learn.learn_auditor(values, known["auditors"])}
        if entry != known:
            await db.roc_doc_settings.update_one({"type": LEARNED}, {"$set": {"type": LEARNED, **entry}}, upsert=True)
    except Exception:                                    # the approval itself has been saved
        logger.warning("roc reader: the corrections could not be kept", exc_info=True)


async def _ai_on() -> bool:
    """Whether this office has switched the second reading by AI on."""
    saved = await db.roc_doc_settings.find_one({"type": AI_SETTING}, {"_id": 0}) or {}
    return bool(saved.get("on"))


async def _ai_wanted() -> bool:
    try:
        return roc_reader_ai.switched_on() and await _ai_on()
    except Exception:                                    # reading the papers matters more
        logger.warning("roc reader: the AI setting could not be loaded", exc_info=True)
        return False


class AiSetting(BaseModel):
    on: bool


@router.get("/ai")
async def ai_setting(user: User = Depends(EDIT)):
    """`available`: the server allows it. `on`: this office has switched it on."""
    available = roc_reader_ai.switched_on()
    return {"available": available, "on": available and await _ai_on(), "can_change": user.role == "admin"}


@router.put("/ai")
async def set_ai_setting(body: AiSetting, user: User = Depends(EDIT)):
    if user.role != "admin":
        raise HTTPException(403, "Only an admin can switch the AI reading on or off.")
    if body.on and not roc_reader_ai.switched_on():
        raise HTTPException(400, "The AI reading is not available on this server.")
    await db.roc_doc_settings.update_one(
        {"type": AI_SETTING}, {"$set": {"type": AI_SETTING, "on": body.on, "by": roc_sphere._who(user),
                                        "at": roc_sphere._now().isoformat()}}, upsert=True)
    for job in JOBS.values():                 # the same papers sent again are read the new way
        if job["user"] == user.id:
            job["same"] = None
    return await ai_setting(user)


def _forget_old() -> None:
    for key in [k for k, j in JOBS.items() if time.time() - j["at"] > KEEP_SECONDS]:
        JOBS.pop(key, None)
    for key in sorted(JOBS, key=lambda k: JOBS[k]["at"])[:max(0, len(JOBS) - MAX_JOBS + 1)]:
        JOBS.pop(key, None)


def _job(job_id: str, user: User) -> Dict[str, Any]:
    job = JOBS.get(job_id)
    if not job or job["user"] != user.id:
        raise HTTPException(404, "This reading has expired. Please upload the documents again.")
    return job


def _name_and_address(cell: str):
    """"NAME R/O- address", on one line or two."""
    parts = re.split(r"\s*\bR\s*/\s*O\b\s*[-:.]*\s*", cell, maxsplit=1, flags=re.I)
    if len(parts) == 1:
        parts = (cell.split("\n", 1) + [""])[:2]
    return parts[0].strip(" ,-"), re.sub(r"\s+", " ", parts[1]).strip(" ,-")


def _shareholder_rows(name: str, raw: bytes) -> List[Dict[str, Any]]:
    """The separate list of shareholders: MCA's Excel attachment or a Word table."""
    if name.lower().endswith((".xlsx", ".xlsm")):
        return roc_sphere._parse_mgt_shareholder_workbook(raw)
    if not name.lower().endswith(".docx"):
        return []
    import io

    import docx
    out = []
    for table in docx.Document(io.BytesIO(raw)).tables:
        head = [c.text.strip().lower() for c in table.rows[0].cells]
        col = lambda *words: next((i for i, h in enumerate(head) if all(w in h for w in words)), None)
        who, shares, folio = col("name"), col("no", "share") or col("number", "share"), col("folio")
        if who is None or shares is None:
            continue
        for row in table.rows[1:]:
            cells = [c.text.strip() for c in row.cells]
            count = cells[shares].replace(",", "").strip()
            if count.isdigit() and "total" not in cells[who].lower():
                person, address = _name_and_address(cells[who])
                out.append({"name": person.upper(), "shares_held": int(count), "address": address,
                            "folio_no": cells[folio] if folio is not None else ""})
    return out


def _merged_master(files: List[tuple]) -> Dict[str, Any]:
    """Master data added in more than one file: each field from the first file that has it, lists joined."""
    out: Dict[str, Any] = {}
    for name, raw in files:
        for key, value in roc_sphere.extract_mca_master_data(name, raw).items():
            if isinstance(value, list):
                have = {_who(x) for x in out.get(key, [])}
                out[key] = out.get(key, []) + [x for x in value if _who(x) not in have]
            elif out.get(key) in (None, "", {}):
                out[key] = value
    return out


def _who(item: Any) -> str:
    if isinstance(item, dict):
        item = item.get("din") or item.get("name") or item
    return re.sub(r"[^a-z0-9]", "", str(item).lower())


def _merged_holders(files: List[tuple]) -> List[Dict[str, Any]]:
    """Shareholder lists added in more than one file: one row for each person, the later file filling or changing it."""
    out: Dict[str, Dict[str, Any]] = {}
    for name, raw in files:
        for row in _shareholder_rows(name, raw):
            had = out.setdefault(_who(row.get("name", "")), {})
            had.update({k: v for k, v in row.items() if v not in (None, "") or k not in had})
    return list(out.values())


def _read(job: Dict[str, Any], uploads: Dict[str, tuple], cards: List[tuple] = (),
          learned: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The slow part, waited for on a worker thread. The PDFs are read in a process of their own."""
    master: Dict[str, Any] = {}
    holders: List[Dict[str, Any]] = []
    if "names" in uploads:                       # an LLP's papers
        if "master" in uploads:
            master = roc_sphere.extract_mca_master_data(*uploads["master"])
        return _in_own_process(job, {"llp": {"master": master, "kyc": list(cards), "names": uploads["names"],
                                             "other": uploads.get("other", []), "facts": uploads.get("facts"),
                                             "certificate": uploads.get("certificate"), "deed": uploads.get("deed"),
                                             "accounts": uploads.get("accounts")}})
    if "cards_for" in uploads:                   # KYC cards or other documents on their own
        result = _in_own_process(job, {"cards_for": uploads["cards_for"], "kyc": list(cards), "learned": learned or {},
                                       "other": uploads.get("other", [])})
        if "facts" in uploads:
            facts = uploads["facts"]
            result["filed"] = roc_filed_forms.combine(result.get("filed", []), facts, facts["fy_end"])
            roc_other_papers.add_to(result["filed"], result.pop("papers", []), facts)
        return result
    if "master" in uploads:
        master = _merged_master(uploads["master"])
    if "shareholders" in uploads:
        holders = _merged_holders(uploads["shareholders"])
    pdfs: List[tuple] = []
    for kind in ("certificate", "audit", "financials"):
        for _, raw in uploads.get(kind, []):
            if all(raw != other for _, other in pdfs):          # the same file added twice is read once
                pdfs.append((kind, raw))
    result = _in_own_process(job, {"pdfs": pdfs, "master": master, "holders": holders, "kyc": list(cards),
                                   "learned": learned or {}, "other": uploads.get("other", []), "ai": job.get("ai", False)})
    result["report_files"] = [name for kind in ("audit", "financials") for name, _ in uploads.get(kind, [])]
    return result


def _in_own_process(job: Dict[str, Any], work: Dict[str, Any]) -> Dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="roc-read-") as folder:          # removed with the files afterwards
        with open(os.path.join(folder, "in.pkl"), "wb") as fh:
            pickle.dump(work, fh)
        errors = os.path.join(folder, "errors.txt")
        with open(errors, "wb") as log:
            # one thread for each page: more only fight each other inside a container
            child = subprocess.Popen([sys.executable, WORKER, folder], stdout=subprocess.PIPE, stderr=log,
                                     text=True, env={**os.environ, "OMP_THREAD_LIMIT": "1", "MALLOC_ARENA_MAX": "2"})
            stop = threading.Timer(READ_LIMIT, child.kill)
            stop.start()
            with server_memory.watch(child.pid) as guard:
                try:
                    for line in child.stdout:
                        if line.startswith("PROGRESS "):
                            job["progress"] = line[9:].strip()
                    code = child.wait()
                finally:
                    stop.cancel()
                    if child.poll() is None:
                        server_memory.stop(child.pid)
        if guard.short:
            raise server_memory.ShortOfMemory()
        if code != 0:
            with open(errors, "rb") as fh:
                tail = fh.read()[-2000:].decode("utf-8", "replace")
            raise RuntimeError(f"reading stopped with code {code}: {tail}")
        with open(os.path.join(folder, "out.pkl"), "rb") as fh:               # written by our own worker
            return pickle.load(fh)


async def _run(job_id: str, uploads: Dict[str, tuple], cards: List[tuple]) -> None:
    job = JOBS.get(job_id)
    if not job:
        return
    try:
        async with _ONE_AT_A_TIME:
            job["ai"] = await _ai_wanted()
            if not await asyncio.to_thread(server_memory.room_for, server_memory.READING_MB, 90):
                raise server_memory.ShortOfMemory()
            learned = await _learned()
            try:
                job["result"] = await asyncio.to_thread(_read, job, uploads, cards, learned)
            except server_memory.ShortOfMemory:                 # once more, when the others have finished
                job["progress"] = "Waiting for the server to be free"
                await asyncio.to_thread(server_memory.give_back)
                if not await asyncio.to_thread(server_memory.room_for, server_memory.READING_MB, 90):
                    raise
                job["result"] = await asyncio.to_thread(_read, job, uploads, cards, learned)
        await _keep_meetings(job)
        job.update(status="done", progress="")
    except server_memory.ShortOfMemory as exc:
        logger.warning("roc reader: a reading was stopped, the server is short of memory")
        job.update(status="failed", progress="", error=str(exc))
    except Exception:
        logger.exception("roc reader: a job failed")
        job.update(status="failed", progress="",
                   error="The documents could not be read. Check that they open and are not password-protected.")


async def _keep_meetings(job: Dict[str, Any]) -> None:
    """The meetings the uploaded papers state go into this company's register, without anybody typing them."""
    result = job.get("result") or {}
    try:
        filed = result.get("filed")                                     # papers read on their own, or an LLP's, are
        found, strangers = None, None                                           # matched already
        if isinstance(filed, dict):
            found, strangers = filed.get("meetings"), filed.get("meetings_elsewhere")
        if found is None and result.get("papers"):                      # the year's papers: matched to this company here
            company = await roc_sphere.COMPANIES.find_one({"id": job["company"]}) or {}
            found, strangers = roc_other_papers.meetings_of(result["papers"], {"name": company.get("company_name"),
                                                                               "cin": company.get("cin")})
        if result.get("report_meetings") and result.get("report_files"):     # the directors' report's own table
            found = await _with_report_meetings(job["company"], result, found or [])
        result["meetings_elsewhere"] = strangers or []
        result["meetings"] = []
        if found:
            result["meetings"] = await roc_meeting_link.record(job["company"], found, job.get("by") or "")
    except Exception:                                                   # the reading itself must not be lost
        logger.exception("roc reader: the meeting dates could not be saved")


async def _with_report_meetings(company_id: str, result: Dict[str, Any], found: List[dict]) -> List[dict]:
    """The board meeting dates of the uploaded report join those of the other papers, when the report is this
    company's (the wrong company may have been picked)."""
    company = await roc_sphere.COMPANIES.find_one({"id": company_id}) or {}
    said = result.get("fields") or {}
    bare = lambda v: re.sub(r"[^A-Z0-9]", "", str(v or "").upper())
    name, cin = ((said.get(k) or {}).get("value") for k in ("company_name", "cin"))
    if not ((cin and bare(cin) == bare(company.get("cin"))) or (name and bare(name) == bare(company.get("company_name")))):
        return found
    found = [dict(m) for m in found]
    for day in result["report_meetings"]:
        had = next((m for m in found if m["kind"] == "board" and m["date"] == day), None)
        if had is None:
            found.append({"kind": "board", "date": day, "files": list(result["report_files"])})
    return sorted(found, key=lambda m: (m["date"], m["kind"]))


@router.post("/companies/{company_id}/jobs")
async def start(company_id: str,
                master: Optional[List[UploadFile]] = File(None), certificate: Optional[List[UploadFile]] = File(None),
                audit: Optional[List[UploadFile]] = File(None), financials: Optional[List[UploadFile]] = File(None),
                shareholders: Optional[List[UploadFile]] = File(None), kyc: Optional[List[UploadFile]] = File(None),
                names: str = Form("[]"), user: User = Depends(EDIT),
                other: Annotated[Optional[List[UploadFile]], File()] = None,
                fy_start: Annotated[int, Form()] = 0, mem_no: Annotated[str, Form()] = "", frn: Annotated[str, Form()] = ""):
    """The year's papers. `other` takes any other paper (last year's filed forms, KYC, certificates); the last three fields say what is already known."""
    company = await roc_sphere.COMPANIES.find_one({"id": company_id})
    if not company:
        raise HTTPException(404, "Company not found")
    need_part(user, part_of(company.get("category")), "edit")
    allowed = {"master": (".pdf", ".xlsx", ".xlsm"), "certificate": (".pdf",), "audit": (".pdf",),
               "financials": (".pdf",), "shareholders": (".docx", ".xlsx", ".xlsm"), "other": (".pdf", ".docx", ".jpg", ".jpeg", ".png")}
    uploads: Dict[str, Any] = {}
    for kind, added in (("master", master), ("certificate", certificate), ("audit", audit),
                        ("financials", financials), ("shareholders", shareholders), ("other", other)):
        if not added:
            continue
        if len(added) > MAX_IN_SLOT:
            raise HTTPException(400, f"Add at most {MAX_IN_SLOT} files to one card.")
        files, total = [], 0
        for upload in added:
            name = upload.filename or kind
            if not name.lower().endswith(allowed[kind]):
                raise HTTPException(400, f"{name}: use {' or '.join(x[1:].upper() for x in allowed[kind])} here.")
            raw = await upload.read(MAX_FILE + 1)
            total += len(raw)
            if not raw or len(raw) > MAX_FILE:
                raise HTTPException(400, f"{name}: the file is empty or larger than 25 MB.")
            if total > MAX_ALL_CARDS:
                raise HTTPException(400, "The files on one card come to more than 40 MB together.")
            files.append((name, raw))
        uploads[kind] = files
    cards = await _cards(kyc)
    if "master" not in uploads and "audit" not in uploads:
        people, extra = _names(names), uploads.pop("other", [])
        if uploads or not (cards or extra) or (cards and not people):
            raise HTTPException(400, "Choose at least the master data or the audit report.")
        alone: Dict[str, Any] = {"cards_for": people}                  # added to details already saved
        if extra:
            alone.update(other=extra, facts={"cin": company.get("cin") or "", "name": company.get("company_name") or "",
                                             "mem_no": mem_no[:20], "frn": frn[:20], "fy_end": fy_start + 1 if fy_start else 0})
        return _begin(user, company_id, alone, cards)
    return _begin(user, company_id, uploads, cards)


def _names(text: Any) -> List[str]:
    try:
        return [str(x)[:200] for x in json.loads(text) if str(x).strip()][:60]
    except (ValueError, TypeError):
        return []


async def _cards(kyc: Optional[List[UploadFile]]) -> List[tuple]:
    cards: List[tuple] = []
    if len(kyc or []) > MAX_CARDS:
        raise HTTPException(400, f"Upload at most {MAX_CARDS} KYC files at a time.")
    for upload in kyc or []:
        name = upload.filename or "kyc"
        if not name.lower().endswith((".pdf", ".jpg", ".jpeg", ".png")):
            raise HTTPException(400, f"{name}: KYC documents must be PDF, JPG or PNG.")
        raw = await upload.read(MAX_CARD + 1)
        if not raw or len(raw) > MAX_CARD:
            raise HTTPException(400, f"{name}: the file is empty or larger than 8 MB.")
        cards.append((name, raw))
        if sum(len(x) for _, x in cards) > MAX_ALL_CARDS:
            raise HTTPException(400, "The KYC files come to more than 40 MB together. Upload some of them first.")
    return cards


@router.post("/companies/{company_id}/llp-jobs")
async def start_llp(company_id: str,
                    master: Optional[UploadFile] = File(None), certificate: Optional[UploadFile] = File(None),
                    deed: Optional[UploadFile] = File(None), kyc: Optional[List[UploadFile]] = File(None),
                    accounts: Optional[UploadFile] = File(None), names: str = Form("[]"), user: User = Depends(EDIT),
                    other: Annotated[Optional[List[UploadFile]], File()] = None, fy_start: Annotated[int, Form()] = 0):
    """LLP papers: master data, certificate, the agreement in force, the year's accounts, the partners' KYC and, as
    `other`, last year's filed Form 8 and Form 11."""
    need_part(user, "llp", "edit")
    company = await roc_sphere.COMPANIES.find_one({"id": company_id})
    if not company:
        raise HTTPException(404, "LLP not found")
    allowed = {"master": (".pdf", ".xlsx", ".xlsm"), "certificate": (".pdf",), "deed": (".pdf", ".docx"),
               "accounts": (".pdf", ".doc", ".docx", ".xlsx", ".xlsm")}
    uploads: Dict[str, Any] = {}
    for kind, upload in (("master", master), ("certificate", certificate), ("deed", deed), ("accounts", accounts)):
        if upload is None:
            continue
        name = upload.filename or kind
        if not name.lower().endswith(allowed[kind]):
            raise HTTPException(400, f"{name}: use {' or '.join(x[1:].upper() for x in allowed[kind])} here.")
        raw = await upload.read(MAX_FILE + 1)
        if not raw or len(raw) > MAX_FILE:
            raise HTTPException(400, f"{name}: the file is empty or larger than 25 MB.")
        uploads[kind] = (name, raw)
    cards = await _cards(kyc)
    if other:
        if len(other) > MAX_IN_SLOT:
            raise HTTPException(400, f"Add at most {MAX_IN_SLOT} files to one card.")
        files = []
        for upload in other:
            name = upload.filename or "other"
            if not name.lower().endswith((".pdf", ".docx", ".jpg", ".jpeg", ".png")):
                raise HTTPException(400, f"{name}: use PDF, Word (.docx), JPG or PNG here.")
            raw = await upload.read(MAX_FILE + 1)
            if not raw or len(raw) > MAX_FILE:
                raise HTTPException(400, f"{name}: the file is empty or larger than 25 MB.")
            files.append((name, raw))
        if sum(len(x) for _, x in files) > MAX_ALL_CARDS:
            raise HTTPException(400, "The files on one card come to more than 40 MB together.")
        uploads["other"] = files
        uploads["facts"] = {"llp": True, "cin": company.get("llpin") or company.get("cin") or "",
                            "name": company.get("company_name") or "", "fy_end": fy_start + 1 if fy_start else 0}
    if not uploads and not cards:
        raise HTTPException(400, "Choose at least one document.")
    try:
        given = [str(x)[:200] for x in json.loads(names)][:25]
    except (ValueError, TypeError):
        given = []
    uploads["names"] = given
    return _begin(user, company_id, uploads, cards)


def _digest(value: Any) -> str:
    """A fingerprint of what was sent: a file, the files on one card, or a list of names."""
    if isinstance(value, tuple):
        return hashlib.sha256(value[1]).hexdigest()
    if isinstance(value, list) and value and isinstance(value[0], tuple):
        return "".join(_digest(v) for v in value)
    return hashlib.sha256(repr(value).encode()).hexdigest()


def _begin(user: User, company_id: str, uploads: Dict[str, Any], cards: List[tuple]) -> Dict[str, str]:
    _forget_old()
    # sending the same files again (after a slow connection) joins the reading already under way
    same = hashlib.sha256(b"".join(f"{k}:{_digest(v)};".encode() for k, v in sorted(uploads.items()))
                          + "".join(hashlib.sha256(raw).hexdigest() for _, raw in cards).encode()).hexdigest()
    for job_id, job in JOBS.items():
        if (job["user"], job["company"], job.get("same")) == (user.id, company_id, same) and job["status"] != "failed":
            return {"job_id": job_id}
    job_id = uuid.uuid4().hex
    JOBS[job_id] = {"at": time.time(), "user": user.id, "company": company_id, "status": "reading", "by": roc_sphere._who(user),
                    "progress": "Waiting to start", "same": same}
    task = asyncio.create_task(_run(job_id, uploads, cards))
    _RUNNING.add(task)
    task.add_done_callback(_RUNNING.discard)
    return {"job_id": job_id}


@router.get("/jobs/{job_id}")
async def status(job_id: str, user: User = Depends(EDIT)):
    job = _job(job_id, user)
    return {k: job[k] for k in ("status", "progress", "result", "error") if k in job}


class Director(BaseModel):
    name: str = ""
    din: str = ""
    designation: str = "Director"
    date_of_appointment: Optional[str] = None
    relative: str = ""                  # parent or spouse, and home address: for MBP-1, from the KYC cards
    address: str = ""


class Holder(BaseModel):
    name: str = ""
    folio: str = ""
    shares: float = 0
    address: str = ""


class Approved(BaseModel):
    values: Dict[str, str] = Field(default_factory=dict)
    directors: List[Director] = Field(default_factory=list, max_length=25)
    shareholders: List[Holder] = Field(default_factory=list, max_length=200)
    ticked: List[str] = Field(default_factory=list, max_length=20)
    update_client: bool = True                    # "Skip" on the client directory screen sends False
    fy_start: int = 0                             # the year the new papers are for

    @field_validator("values", mode="before")
    @classmethod
    def _as_typed(cls, v):
        """A value picked from the pop-up can arrive as the number that was read."""
        if not isinstance(v, dict):
            return v
        return {k: (str(int(x)) if isinstance(x, float) and x.is_integer() else str(x))
                if isinstance(x, (int, float)) and not isinstance(x, bool) else x for k, x in v.items()}


async def _company_and_client(company_id: str):
    company = await roc_sphere.COMPANIES.find_one({"id": company_id})
    if not company:
        raise HTTPException(404, "Company not found")
    client = None
    if company.get("client_id"):
        client = await roc_sphere.CLIENTS.find_one({"id": company["client_id"]}, {"_id": 0})
    return company, client


def _values(job: Dict[str, Any], typed: Dict[str, str]) -> Dict[str, Any]:
    known = {k: f["value"] for k, f in job["result"]["fields"].items()}
    known.update({k: v.strip() for k, v in typed.items() if k in known or k == "unit_name" or k.startswith("row:")})
    return known


@router.post("/jobs/{job_id}/directory")
async def directory(job_id: str, body: Approved, user: User = Depends(EDIT)):
    """What the client record would gain from the details as they now stand."""
    job = _job(job_id, user)
    _, client = await _company_and_client(job["company"])
    if client is None:
        return {"linked": False, "changes": []}
    return {"linked": True, "changes": review_of.directory_changes(
        client, _values(job, body.values), [d.model_dump() for d in body.directors])}


def _client_update(client: Dict[str, Any], values: Dict[str, Any], directors: List[Dict[str, Any]],
                   ticked: List[str]) -> Dict[str, Any]:
    update: Dict[str, Any] = {}
    client_keys = {key: client_key for key, client_key, _ in review_of.CLIENT_FIELDS}
    for change in review_of.directory_changes(client, values, directors):
        if change["key"] in client_keys and (change["action"] == "add" or
                                             (change["action"] == "ask" and change["key"] in ticked)):
            update[client_keys[change["key"]]] = change["new"]
    contacts = roc_sphere._merge_contacts(client.get("contact_persons"), directors, "Director")
    if contacts and contacts != (client.get("contact_persons") or []):
        update["contact_persons"] = contacts
    return update


class Move(BaseModel):
    company_id: str


@router.post("/jobs/{job_id}/company")
async def move_company(job_id: str, body: Move, user: User = Depends(EDIT)):
    """The wrong company was chosen: keep what was read and hand it to the right one."""
    job = _job(job_id, user)
    if not await roc_sphere.COMPANIES.find_one({"id": body.company_id}):
        raise HTTPException(404, "Company not found")
    job["company"] = body.company_id
    if job.get("status") == "done":
        await _keep_meetings(job)
    return {"job_id": job_id}


@router.post("/jobs/{job_id}/approve")
async def approve(job_id: str, body: Approved, user: User = Depends(EDIT)):
    job = _job(job_id, user)
    of = await roc_sphere.COMPANIES.find_one({"id": job["company"]}) or {}
    need_part(user, part_of(of.get("category")), "edit")
    if job.get("status") != "done":
        raise HTTPException(409, "The documents are still being read.")
    company, client = await _company_and_client(job["company"])
    result = job["result"]
    unanswered = [d["label"] for d in result["doubts"] if str(body.values.get(d["key"], "")).strip() == ""]
    if unanswered:
        raise HTTPException(422, f"Please confirm: {', '.join(unanswered)}.")
    values = _values(job, body.values)
    wrong = review_of.bad_figures(result, values)
    if wrong:
        raise HTTPException(422, f"Type a number only (no words) for: {', '.join(wrong)}.")
    directors = [d.model_dump() for d in body.directors if d.name.strip()]
    read_unit, result = result["unit"], review_of.with_unit(result, values.get("unit_name") or "")
    if result["unit"] != read_unit:
        # a capital worked out from the statements was scaled with the wrong unit: scale it again
        row = next((r for r in result["balance"] if r["key"] == "share_capital"), None)
        if row and row["current"] is not None and values.get("paid_up_capital") == row["current"] * read_unit:
            values["paid_up_capital"] = row["current"] * result["unit"]

    changes: Dict[str, Any] = {}
    for key, target in (("company_name", "company_name"), ("cin", "cin"), ("pan", "pan"),
                        ("date_of_incorporation", "date_of_incorporation"),
                        ("registered_office_address", "registered_office_address")):
        if values.get(key):
            changes[target] = values[key]
    for key in ("authorized_capital", "paid_up_capital"):
        if values.get(key) not in (None, ""):
            changes[key] = roc_sphere._num(values[key])
    # shares issued after the year being filed: an older balance sheet must not take the record back
    row = next((r for r in result["balance"] if r["key"] == "share_capital"), None)
    if row and row["current"] and changes.get("paid_up_capital") == roc_sphere._num(row["current"] * result["unit"]):
        if roc_sphere._num(company.get("paid_up_capital")) > changes["paid_up_capital"]:
            del changes["paid_up_capital"]
    revenue = review_of.figure_inputs(result, values).get("revenue")
    if revenue:
        changes["last_year_turnover"] = roc_sphere._num(revenue)
    if directors:
        old = {str(d.get("din") or ""): d for d in company.get("directors") or []}
        changes["directors"] = [{**old.get(d["din"], {}), **{k: v for k, v in d.items() if v and k not in ("relative", "address")}}
                                for d in directors]
    holders = [h.model_dump() for h in body.shareholders if h.name.strip()]
    if holders and not company.get("shareholders"):        # a register kept by hand is not replaced
        changes["shareholders"] = [{"name": h["name"], "folio_no": h["folio"], "shares_held": h["shares"],
                                    "face_value": result["face_value"]} for h in holders]
    if values.get("email"):
        changes["master_data"] = {**(company.get("master_data") or {}), "email": values["email"]}
    changes["updated_at"] = roc_sphere._now()
    await roc_sphere.COMPANIES.update_one({"id": company["id"]}, {"$set": changes})

    saved: List[str] = []
    if client is not None and body.update_client:
        update = _client_update(client, values, directors, body.ticked)
        if update:
            await roc_sphere.CLIENTS.update_one({"id": client["id"]}, {"$set": update})
            saved = sorted(update)

    auditor = str(values.get("auditor_name") or "")
    prefill = {
        "name": values.get("company_name") or company.get("company_name") or "",
        "cin": values.get("cin") or company.get("cin") or "",
        "office": values.get("registered_office_address") or company.get("registered_office_address") or "",
        "email": values.get("email") or (client or {}).get("email") or "",
        "place": values.get("place") or "",
        "face_value": f"{result['face_value']:g}",
        "people": [{"name": d["name"], "din": d["din"], "appointed": d.get("date_of_appointment") or "",
                    "contribution": "", "designation": d.get("designation") or "", "relative": d.get("relative") or "",
                    "address": d.get("address") or ""} for d in directors],
        "members": [{"name": h["name"], "folio": h["folio"], "shares": _cell(h["shares"]),
                     # a shareholder who is a director lives where the director's KYC says
                     "address": h.get("address") or review_of.address_of(h["name"], directors)} for h in holders],
        "figures": review_of.figure_inputs(result, values),
        "previous": review_of.previous_inputs(result),
        # a dealing section 188 does not cover is listed, left out of Form AOC-2 and not asked about
        "related": [{"party": r["party"], "relation": r["relation"], "nature": r["nature"],
                     "amount": review_of.in_rupees(r["amount"], r.get("unit") or result["unit"]),
                     "include": not r.get("why"), "why": r.get("why", ""), "unsure": not r.get("sure", True),
                     "advance": review_of.in_rupees(r["amount"], r.get("unit") or result["unit"])
                                if re.search(r"\badvance\b", r["nature"], re.I) and not r.get("why") else ""}
                    for r in result.get("related") or []],
        "auditor": ({"name": auditor if auditor.upper().startswith("CA ") else f"CA {auditor}",
                     "mem_no": values.get("membership_no") or ""} if auditor else {}),
    }
    await _learn(result, values, directors)
    statements = [[r["label"], review_of.in_rupees(values.get(f"row:{r['key']}", r["current"]), result["unit"]),
                   review_of.in_rupees(r["previous"], result["unit"])]
                  for r in result["balance"] + result["figures"]]
    for b in result.get("borrowings") or []:            # the notes' split, while the line still reads what it added up to
        row = next((r for r in result["balance"] if r["key"] == b["key"]), None)
        if row and str(values.get(f"row:{b['key']}", row["current"])) == str(row["current"]):
            statements.append([f"{b['key'].replace('_', ' ').capitalize()} - {b['secured']}, {b['lender']}",
                               review_of.in_rupees(b["current"], result["unit"]), ""])
    details = {k: _cell(values.get(k)) for k in ("frn", "firm_name", "membership_no", "udin", "signed_on", "opinion",
                                                 "authorized_capital", "paid_up_capital", "pan", "auditor_role",
                                                 "date_of_incorporation")}
    details["unit_name"] = "Rupees"      # every figure above is already in full rupees
    # what rounding can explain: two of the last figure the accounts print (Rs. 200 where they are in hundreds)
    details["tolerance"] = f"{max(2, 2 * result['unit'] / 10 ** (result.get('paise') or 0)):g}"
    report = result.get("report") or {}
    words = {**(report.get("text") or {})}
    if words:
        caro = result.get("caro_applies")
        words["caro_applies"] = "" if caro is None else ("yes" if caro else "no")
        words["scanned"] = "yes" if report.get("scanned") else ""
    filed = roc_filed_forms.combine(result.get("filed") or [], {
        "cin": prefill["cin"], "name": prefill["name"], "mem_no": details["membership_no"], "frn": details["frn"]},
        body.fy_start + 1 if body.fy_start else 0)
    roc_other_papers.add_to(filed, result.get("papers") or [], prefill)
    return {"client_updated": saved, "prefill": prefill, "statements": statements, "details": details,
            "report": words, "report_unsure": report.get("unsure") or {}, "accounts": review_of.account_inputs(result),
            "checks": result["checks"], "filed": filed}


def _cell(value: Any) -> str:
    if value in (None, ""):
        return ""
    return f"{value:.2f}".rstrip("0").rstrip(".") if isinstance(value, float) else str(value)

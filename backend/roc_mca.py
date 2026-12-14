"""ROC Sphere: fill a company's CIN and master data from the MCA register through FileSure.

The API key is read from the server environment (FILESURE_API_KEY) on each call and is never stored, logged or sent
to the browser. Each lookup is one click on one company and costs ₹5 per call at FileSure's default rate: a name
search, then (after the user picks the match) the master data. Nothing runs in bulk."""
from __future__ import annotations

import logging
import os
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from backend.dependencies import db, check_module_permission
from backend.live_collection import LiveCollection
from backend.models import User

logger = logging.getLogger("roc_mca")
router = APIRouter(prefix="/roc-sphere", tags=["roc-sphere-mca"])
VIEW = check_module_permission("roc_sphere", "view")
EDIT = check_module_permission("roc_sphere", "edit")
COMPANIES = LiveCollection("roc_companies")
CLIENTS = LiveCollection("clients")
BASE = "https://api.filesure.in"
PRICE_RS = 5
_CIN = re.compile(r"^[LU]\d{5}[A-Z]{2}\d{4}[A-Z]{3}\d{6}$")
_LLPIN = re.compile(r"^[A-Z]{3}-\d{4}$")
_FRIENDLY = {
    "INVALID_API_KEY": "FileSure did not accept the key set on the server. Ask your admin to check FILESURE_API_KEY.",
    "API_KEY_REVOKED": "The FileSure key was revoked. Ask your admin to set a new one.",
    "NO_ACCESS": "Your FileSure account has no price for this lookup. Contact FileSure to enable it.",
    "SANDBOX_ONLY": "The server is using a FileSure TEST key, which only works for a fixed list of sample companies. A live key is needed for your clients.",
    "INSUFFICIENT_BALANCE": "The FileSure wallet is out of balance. Top it up in the FileSure portal.",
    "RATE_LIMITED": "FileSure says too many requests. Wait a minute and try again.",
    "NOT_FOUND": "FileSure does not hold this company.",
    "COMPANY_NOT_FOUND": "FileSure does not hold this company.",
    "INVALID_CIN": "That CIN or LLPIN is not in a valid format.",
}


def _key() -> str:
    k = os.environ.get("FILESURE_API_KEY", "").strip()
    if not k:
        raise HTTPException(503, "MCA lookup is not connected. Ask your admin to add FILESURE_API_KEY on the server.")
    return k


async def _get(path: str, params: Optional[dict] = None) -> Dict[str, Any]:
    try:
        async with httpx.AsyncClient(timeout=25) as c:
            r = await c.get(BASE + path, params=params, headers={"x-api-key": _key()})
    except httpx.HTTPError:
        raise HTTPException(502, "Could not reach FileSure. Try again in a minute.")
    try:
        body = r.json()
    except ValueError:
        raise HTTPException(502, "FileSure sent an unreadable reply.")
    if r.status_code >= 400:
        code = (body.get("error") or {}).get("code") or ""
        msg = _FRIENDLY.get(code) or (body.get("error") or {}).get("message") or f"FileSure refused the request ({r.status_code})."
        logger.warning("filesure %s -> %s %s", path.split("?")[0], r.status_code, code)
        raise HTTPException(409 if r.status_code in (402, 403) else 502 if r.status_code >= 500 else 400, msg)
    return body


def _mdy(v: Any) -> Optional[str]:
    """MCA company/director dates are MM/DD/YYYY. Return YYYY-MM-DD."""
    s = str(v or "").strip()
    m = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})$", s)
    if not m:
        return s[:10] if re.match(r"^\d{4}-\d{2}-\d{2}", s) else None
    mm, dd, yy = (int(x) for x in m.groups())
    try:
        return datetime(yy, mm, dd).strftime("%Y-%m-%d")
    except ValueError:
        return None


def _num(v: Any) -> Optional[float]:
    try:
        return float(str(v).replace(",", "")) if str(v or "").strip() else None
    except ValueError:
        return None


def category_of(cin: str, cls: str, name: str) -> str:
    n = (name or "").lower()
    if _LLPIN.match(cin):
        return "llp"
    code = cin[12:15] if len(cin) >= 21 else ""
    if code in ("NPL", "GAP"):
        return "section_8"
    if "(opc)" in n or "one person" in n:
        return "opc"
    if code == "PLC" or (cls or "").strip().lower() == "public":
        return "public"
    return "private"


def _address(rows: List[dict]) -> Optional[str]:
    rows = [r for r in rows or [] if isinstance(r, dict)]
    pick = next((r for r in rows if "regist" in str(r.get("addressType", "")).lower()), None) or (rows[0] if rows else None)
    if not pick:
        return None
    parts = [pick.get("streetAddress"), pick.get("city"), pick.get("district"), pick.get("state"), pick.get("postalCode")]
    out = ", ".join(str(p).strip() for p in parts if p and str(p).strip())
    return out or None


def _directors(md: Dict[str, Any], cin: str) -> List[Dict[str, Any]]:
    out = []
    for d in md.get("directorData") or []:
        roles = [r for r in d.get("MCAUserRole") or [] if isinstance(r, dict) and str(r.get("cin") or cin).upper() == cin]
        if roles and all(r.get("cessationDate") for r in roles):
            continue                                           # no longer on the board
        role = next((r for r in roles if not r.get("cessationDate")), roles[0] if roles else {})
        name = " ".join(str(d.get(k) or "").strip() for k in ("FirstName", "MiddleName", "LastName") if str(d.get(k) or "").strip())
        if name:
            out.append({"name": name, "din": str(d.get("DIN") or "") or None, "designation": role.get("designation") or "Director",
                        "date_of_appointment": _mdy(role.get("currentDesignationDate") or d.get("dateOfAppointment"))})
    return out


def map_master(data: Dict[str, Any]) -> Dict[str, Any]:
    """FileSure company record -> ROC Sphere fields. Only fields FileSure actually returned are present."""
    md = data.get("masterData") or {}
    cd = md.get("companyData") or {}
    cin = str(data.get("cin") or cd.get("CIN") or "").upper()
    name = data.get("company") or cd.get("company") or ""
    cat = category_of(cin, cd.get("classOfCompany"), name)
    f: Dict[str, Any] = {"category": cat, "mca_status": cd.get("llpStatus") or (md.get("commonData") or {}).get("status")}
    f["llpin" if cat == "llp" else "cin"] = cin
    for key, val in (
        ("date_of_incorporation", _mdy(cd.get("dateOfIncorporation"))),
        ("roc_office", cd.get("rocName")),
        ("registered_office_address", _address(cd.get("MCAMDSCompanyAddress"))),
        ("authorized_capital", _num(cd.get("authorisedCapital"))),
        ("paid_up_capital", _num(cd.get("paidUpCapital"))),
        ("last_agm_date", _mdy(cd.get("dateOfLastAGM"))),
    ):
        if val not in (None, ""):
            f[key] = val
    listed = str(cd.get("whetherListedOrNot") or "").strip().lower()
    if listed:
        f["listed"] = listed.startswith("listed")
    dirs = _directors(md, cin)
    if dirs:
        f["partners" if cat == "llp" else "directors"] = dirs
    return f


class SearchIn(BaseModel):
    query: Optional[str] = Field(None, max_length=200)


class ApplyIn(BaseModel):
    cin: str = Field(..., min_length=8, max_length=21)
    overwrite: bool = False


@router.get("/mca/status")
async def status(current_user: User = Depends(VIEW)):
    k = os.environ.get("FILESURE_API_KEY", "").strip()
    return {"configured": bool(k), "test_key": k.startswith("fsk_test_"), "price_per_call_rs": PRICE_RS}


async def _company(company_id: str) -> Dict[str, Any]:
    c = await COMPANIES.find_one({"id": company_id})
    if not c:
        raise HTTPException(404, "Company not found")
    return c


@router.post("/companies/{company_id}/mca/search")
async def search(company_id: str, body: SearchIn, current_user: User = Depends(EDIT)):
    """Step 1 (₹5): match the company name to MCA records. The user picks the right one before anything is saved."""
    c = await _company(company_id)
    q = (body.query or c.get("company_name") or "").strip()
    if len(q) < 3:
        raise HTTPException(400, "Enter at least 3 letters of the company name.")
    res = await _get("/v1/companies/resolve", {"q": q, "limit": 8})
    cands = (res.get("data") or {}).get("candidates") or []
    return {"query": q, "price_rs": PRICE_RS, "sandbox": bool(res.get("sandbox")), "hint": res.get("hint"),
            "candidates": [{k: v for k, v in x.items() if isinstance(v, (str, int, float, bool)) or v is None} for x in cands if isinstance(x, dict)]}


@router.post("/companies/{company_id}/mca/apply")
async def apply(company_id: str, body: ApplyIn, current_user: User = Depends(EDIT)):
    """Step 2 (₹5): read the chosen company's master data and fill the ROC record. Existing entries are kept unless
    overwrite is set."""
    c = await _company(company_id)
    cin = re.sub(r"\s", "", body.cin).upper()
    if not (_CIN.match(cin) or _LLPIN.match(cin)):
        raise HTTPException(400, "That is not a valid CIN or LLPIN.")
    res = await _get(f"/v1/companies/{cin}")
    fields = map_master(res.get("data") or {})
    status_text = fields.pop("mca_status", None)
    llpin = fields.pop("llpin", None)
    if llpin:
        fields["cin"] = llpin                      # ROC Sphere keeps the LLPIN in the same identifier field
    update, filled, kept = {}, [], []
    for k, v in fields.items():
        have = c.get(k)
        if k == "category":                       # the CIN's own letters decide this one
            if have != v:
                update[k] = v
                filled.append(k)
        elif body.overwrite or have in (None, "", 0, [], {}):
            update[k] = v
            filled.append(k)
        elif have != v:
            kept.append(k)
    update["master_data"] = {**(c.get("master_data") or {}), "mca": {
        "fetched_at": datetime.now(timezone.utc).isoformat(), "source": "FileSure (MCA register)",
        "status": status_text, "cin": cin}}
    update["updated_at"] = datetime.now(timezone.utc)
    await COMPANIES.update_one({"id": company_id}, {"$set": update})
    if c.get("client_id") and "cin" in update:        # the Clients page gets the CIN too, if it has none
        await CLIENTS.update_one({"id": c["client_id"], "$or": [{"cin": {"$in": [None, ""]}}, {"cin": {"$exists": False}}]},
                                 {"$set": {"cin": update["cin"]}})
    return {"ok": True, "cin": cin, "status": status_text, "filled": filled, "kept_existing": kept, "price_rs": PRICE_RS}

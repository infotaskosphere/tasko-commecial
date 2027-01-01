"""People Matrix > Payroll: what the page needs to remember, kept with the firm's other records.

Until now salary splits, PF / ESI / bank details, payroll settings and the monthly payrolls lived only in the browser
of the computer where they were typed. They are now saved here, so every computer of the office sees the same payroll:

* ``payroll_people``    one small document per person (salary split, PF, ESI, bank, TDS);
* ``payroll_settings``  one document per firm;
* ``payroll_runs``      one document per month.

Rules:
* PAN, Aadhaar and the bank account number are encrypted, like the Password Vault.
* Whoever may edit Payroll sees everyone. Anyone else with the page sees only the people their visibility allows.
* A save says which version it started from. If somebody saved in between, theirs stays and the save is refused.
* Everything is capped, because nothing in the database may grow without a limit.

Plain JSON over /payroll/data, so the same logic can later run inside the desktop software.
"""
from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from backend.dependencies import create_audit_log, db
from backend.governance_core import get_visibility_scope, has_action_access, require_action, require_page
from backend.models import User
from backend.passwords import _decrypt, _encrypt

MODULE, PAGE = "people_matrix", "can_view_payroll"
PEOPLE, SETTINGS, RUNS = "payroll_people", "payroll_settings", "payroll_runs"

MAX_PEOPLE = 2000
MAX_RUNS = 120              # ten years
MAX_RUN_BYTES = 3_000_000
MAX_SETTINGS_BYTES = 40_000
SECRET = "enc:"

router = APIRouter(prefix="/payroll/data", tags=["Payroll"])

_view = require_page(MODULE, PAGE)
_edit = require_action(MODULE, PAGE, "edit")

AMOUNTS = ("basic", "da", "hra", "conveyance", "medical", "special", "otherAllowance")
STALE = "Someone else saved this after you opened it. Their version is kept. Reload the page to see it."


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _text(value: Any, limit: int = 120) -> str:
    return re.sub(r"\s+", " ", str(value if value is not None else "")).strip()[:limit]


def _amount(value: Any, top: float = 1e9) -> float:
    try:
        number = float(value or 0)
    except (TypeError, ValueError):
        return 0
    if number != number or number < 0:
        return 0
    number = min(number, top)
    return int(number) if number == int(number) else round(number, 2)


def _dict(value: Any) -> Dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _seal(value: Any, limit: int = 40) -> str:
    plain = _text(value, limit)
    return SECRET + _encrypt(plain) if plain else ""


def _open(value: Any) -> str:
    value = str(value or "")
    return _decrypt(value[len(SECRET):]) if value.startswith(SECRET) else value


def clean_person(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Only the payroll fields, each with its own kind and limit. Name, birthday and joining date belong to Users."""
    pf, esi, bank, pay = (_dict(raw.get(k)) for k in ("pf", "esi", "bank", "structure"))
    gender = _text(raw.get("gender"), 1).upper()
    return {
        "code": _text(raw.get("code"), 40),
        "fatherName": _text(raw.get("fatherName")),
        "gender": gender if gender in {"M", "F", "T"} else "M",
        "dol": _text(raw.get("dol"), 10),
        "pan": _text(raw.get("pan"), 10).upper(),
        "aadhaar": _text(raw.get("aadhaar"), 20),
        "monthlyTds": _amount(raw.get("monthlyTds")),
        "structure": {k: _amount(pay.get(k)) for k in AMOUNTS},
        "pf": {
            "enabled": pf.get("enabled") is not False,
            "uan": _text(pf.get("uan"), 20), "memberId": _text(pf.get("memberId"), 40),
            "epsEligible": pf.get("epsEligible") is not False, "vpfRate": _amount(pf.get("vpfRate"), 100),
            "contributeOnActualWages": bool(pf.get("contributeOnActualWages")),
            "includeSpecialAllowance": bool(pf.get("includeSpecialAllowance")),
            "exitReason": _text(pf.get("exitReason")),
        },
        "esi": {
            "enabled": esi.get("enabled") is not False,
            "ipNumber": _text(esi.get("ipNumber"), 20), "dispensary": _text(esi.get("dispensary")),
            "disabled": bool(esi.get("disabled")), "continueTillPeriodEnd": bool(esi.get("continueTillPeriodEnd")),
        },
        "bank": {
            "accountNumber": _text(bank.get("accountNumber"), 40), "ifsc": _text(bank.get("ifsc"), 11).upper(),
            "bankName": _text(bank.get("bankName")), "accountHolder": _text(bank.get("accountHolder")),
        },
        "configured": True,
    }


def _stored(person: Dict[str, Any]) -> Dict[str, Any]:
    return {**person, "pan": _seal(person["pan"]), "aadhaar": _seal(person["aadhaar"]),
            "bank": {**person["bank"], "accountNumber": _seal(person["bank"]["accountNumber"])}}


def _shown(doc: Dict[str, Any]) -> Dict[str, Any]:
    data = _dict(doc.get("data"))
    bank = _dict(data.get("bank"))
    return {**data, "pan": _open(data.get("pan")), "aadhaar": _open(data.get("aadhaar")),
            "bank": {**bank, "accountNumber": _open(bank.get("accountNumber"))}, "updatedAt": doc.get("updated_at")}


def _size(value: Any) -> int:
    return len(json.dumps(value, default=str))


def _month(month: int, year: int) -> str:
    if not (1 <= month <= 12 and 2000 <= year <= 2100):
        raise HTTPException(422, "That month is not valid.")
    return f"{year}-{month:02d}"


def _fresh(existing: Optional[Dict[str, Any]], base: Optional[str]) -> None:
    """Keep theirs: a save that started from an older copy is refused."""
    if existing and existing.get("updated_at") != base:
        raise HTTPException(409, STALE)


async def _save(collection: str, key: Dict[str, Any], fields: Dict[str, Any], user: User,
                existing: Optional[Dict[str, Any]]) -> str:
    stamp = {"updated_at": _now(), "updated_by": user.id}
    if existing:
        done = await db[collection].update_one({"id": existing["id"], "updated_at": existing.get("updated_at")},
                                               {"$set": {**fields, **stamp}})
        if not done.matched_count:
            raise HTTPException(409, STALE)
    else:
        await db[collection].insert_one({"id": str(uuid.uuid4()), **key, **fields, **stamp})
    return stamp["updated_at"]


async def _firm_users(ids: Optional[List[str]] = None) -> Dict[str, Dict[str, Any]]:
    """The firm's users (or those of `ids` that belong to it); asked by id, all companies of the firm count."""
    rows = await db.users.find({} if ids is None else {"id": {"$in": ids}}, {"_id": 0, "id": 1, "departments": 1, "role": 1}).to_list(5000)
    return {str(u["id"]): u for u in rows if u.get("id")}


async def _visible(user: User) -> Optional[set]:
    """None = everyone; otherwise the ids this person may see in Payroll."""
    if has_action_access(user, MODULE, PAGE, "edit"):
        return None
    info = get_visibility_scope(user, "payroll")
    scope, chosen = info["scope"], set(info["selected"] or [])
    if scope == "organization":
        return None
    ids = {user.id}
    if scope == "selected_users":
        ids |= chosen
    elif scope in {"selected_departments", "selected_roles"}:
        for uid, row in (await _firm_users()).items():
            groups = set(row.get("departments") or []) if scope == "selected_departments" else {str(row.get("role") or "")}
            if groups & chosen:
                ids.add(uid)
    return ids


async def _company_state() -> Dict[str, str]:
    """The state of the firm's own company, for its professional tax: from the GST number, else the address."""
    rows = await db.companies.find({}, {"_id": 0, "gstin": 1, "state": 1, "state_code": 1}).to_list(20)
    for row in rows:
        gstin = _text(row.get("gstin"), 15)
        if re.match(r"^\d{2}[A-Z]{5}\d{4}[A-Z]", gstin.upper()):
            return {"code": gstin[:2], "name": ""}
    for row in rows:
        code, name = _text(row.get("state_code"), 2), _text(row.get("state"), 60)
        if code or name:
            return {"code": code, "name": name}
    return {"code": "", "name": ""}


def _run_out(doc: Dict[str, Any], visible: Optional[set]) -> Optional[Dict[str, Any]]:
    run = {**_dict(doc.get("data")), "id": doc["id"], "updatedAt": doc.get("updated_at")}
    if visible is not None:
        run["lines"] = [x for x in run.get("lines") or [] if x.get("employeeId") in visible]
        run["inputs"] = {k: v for k, v in _dict(run.get("inputs")).items() if k in visible}
        run.pop("summary", None)            # the firm's totals
        if not run["lines"]:
            return None
    return run


@router.get("")
async def read_all(current_user: User = Depends(_view)):
    visible = await _visible(current_user)
    people = {}
    async for doc in db[PEOPLE].find({"kind": "person"}, {"_id": 0}).limit(MAX_PEOPLE):
        if visible is None or doc.get("user_id") in visible:
            people[doc["user_id"]] = _shown(doc)
    runs = []
    async for doc in db[RUNS].find({"kind": "run"}, {"_id": 0}).sort("period", -1).limit(MAX_RUNS):
        run = _run_out(doc, visible)
        if run:
            runs.append(run)
    settings = await db[SETTINGS].find_one({"kind": "settings"}, {"_id": 0}) or {}
    return {"people": people, "runs": runs, "settings": settings.get("data") or {},
            "settingsUpdatedAt": settings.get("updated_at"), "companyState": await _company_state()}


class PersonIn(BaseModel):
    data: Dict[str, Any] = Field(default_factory=dict)
    base: Optional[str] = None


@router.put("/people/{user_id}")
async def save_person(user_id: str, body: PersonIn, current_user: User = Depends(_edit)):
    if user_id not in await _firm_users([user_id]):
        raise HTTPException(404, "That person is not in Users.")
    existing = await db[PEOPLE].find_one({"kind": "person", "user_id": user_id}, {"_id": 0})
    _fresh(existing, body.base)
    person = clean_person(body.data)
    at = await _save(PEOPLE, {"kind": "person", "user_id": user_id}, {"data": _stored(person)}, current_user, existing)
    await create_audit_log(current_user, "UPDATE" if existing else "CREATE", "payroll", user_id, new_data={"payroll_setup": "saved"})
    return {**person, "updatedAt": at}


@router.delete("/people/{user_id}")
async def reset_person(user_id: str, current_user: User = Depends(_edit)):
    await db[PEOPLE].delete_many({"kind": "person", "user_id": user_id})
    await create_audit_log(current_user, "DELETE", "payroll", user_id, new_data={"payroll_setup": "reset"})
    return {"ok": True}


class SettingsIn(BaseModel):
    data: Dict[str, Any] = Field(default_factory=dict)
    base: Optional[str] = None


async def _put_settings(data: Dict[str, Any], base: Optional[str], user: User, force: bool = False) -> str:
    if _size(data) > MAX_SETTINGS_BYTES:
        raise HTTPException(413, "The payroll settings are too large.")
    existing = await db[SETTINGS].find_one({"kind": "settings"}, {"_id": 0})
    if not force:
        _fresh(existing, base)
    return await _save(SETTINGS, {"kind": "settings"}, {"data": data}, user, existing)


@router.put("/settings")
async def save_settings(body: SettingsIn, current_user: User = Depends(_edit)):
    at = await _put_settings(body.data, body.base, current_user)
    await create_audit_log(current_user, "UPDATE", "payroll", "settings", new_data={"settings": "saved"})
    return {"updatedAt": at}


class RunIn(BaseModel):
    month: int
    year: int
    status: str = "draft"
    inputs: Dict[str, Any] = Field(default_factory=dict)
    lines: List[Dict[str, Any]] = Field(default_factory=list)
    summary: Dict[str, Any] = Field(default_factory=dict)
    base: Optional[str] = None


def _run_data(run: Dict[str, Any]) -> Dict[str, Any]:
    data = {
        "month": int(run.get("month") or 0), "year": int(run.get("year") or 0),
        "status": "finalised" if run.get("status") == "finalised" else "draft",
        "inputs": {str(k): v for k, v in _dict(run.get("inputs")).items()
                   if isinstance(v, dict) and "." not in str(k) and not str(k).startswith("$")},
        "lines": [x for x in run.get("lines") or [] if isinstance(x, dict)][:MAX_PEOPLE],
        "summary": _dict(run.get("summary")),
    }
    if _size(data) > MAX_RUN_BYTES:
        raise HTTPException(413, "This payroll is too large to save.")
    return data


@router.put("/runs")
async def save_run(body: RunIn, current_user: User = Depends(_edit)):
    period = _month(body.month, body.year)
    data = _run_data(body.model_dump())
    existing = await db[RUNS].find_one({"kind": "run", "period": period}, {"_id": 0})
    _fresh(existing, body.base)
    if not existing and await db[RUNS].count_documents({"kind": "run"}) >= MAX_RUNS:
        raise HTTPException(409, f"Payroll keeps {MAX_RUNS} months. Take a backup and delete an old month first.")
    await _save(RUNS, {"kind": "run", "period": period}, {"data": data}, current_user, existing)
    await create_audit_log(current_user, "UPDATE" if existing else "CREATE", "payroll", period, new_data={"status": data["status"]})
    saved = await db[RUNS].find_one({"kind": "run", "period": period}, {"_id": 0})
    return _run_out(saved, None)


class ImportIn(BaseModel):
    people: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    runs: List[Dict[str, Any]] = Field(default_factory=list)
    settings: Dict[str, Any] = Field(default_factory=dict)
    replace: bool = False           # a restored backup or an Excel file replaces; an old computer's copy only fills gaps


@router.post("/import")
async def import_many(body: ImportIn, current_user: User = Depends(_edit)):
    """Details an older version left in this browser, an Excel file, or a backup. Only people of this firm are taken."""
    staff_of = lambda run: {str(x.get("employeeId")) for x in run.get("lines") or [] if isinstance(x, dict)}
    firm = await _firm_users(sorted(set(body.people) | {i for run in body.runs for i in staff_of(run)}))
    saved: Dict[str, Any] = {"people": [], "runs": [], "settings": False, "unknown": 0}
    for uid, raw in list(body.people.items())[:MAX_PEOPLE]:
        if uid not in firm:
            saved["unknown"] += 1
            continue
        existing = await db[PEOPLE].find_one({"kind": "person", "user_id": uid}, {"_id": 0})
        if not existing or body.replace:
            await _save(PEOPLE, {"kind": "person", "user_id": uid}, {"data": _stored(clean_person(raw))}, current_user, existing)
        saved["people"].append(uid)
    for raw in body.runs[:MAX_RUNS]:
        if not staff_of(raw) & set(firm):
            saved["unknown"] += 1
            continue                # another firm's payroll, from a browser both firms use
        data = _run_data(raw)
        period = _month(data["month"], data["year"])
        existing = await db[RUNS].find_one({"kind": "run", "period": period}, {"_id": 0})
        if not existing or body.replace:
            await _save(RUNS, {"kind": "run", "period": period}, {"data": data}, current_user, existing)
        saved["runs"].append(period)
    if body.settings and (body.replace or saved["people"] or saved["runs"]):
        if body.replace or not await db[SETTINGS].find_one({"kind": "settings"}, {"_id": 0}):
            await _put_settings(body.settings, None, current_user, force=True)
        saved["settings"] = True
    if saved["people"] or saved["runs"] or saved["settings"]:
        await create_audit_log(current_user, "IMPORT", "payroll", "import",
                               new_data={"people": len(saved["people"]), "runs": saved["runs"], "settings": saved["settings"]})
    return saved

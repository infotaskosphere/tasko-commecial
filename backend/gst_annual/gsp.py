"""GST Sphere — fetch GSTR-1 / GSTR-3B / GSTR-2B through a GST Suvidha Provider (/api/gst-annual/gsp).

Uses the standard GSTN taxpayer API that GSPs pass through:

1. the taxpayer enables API access on the GST portal (Profile → Manage API Access);
2. OTPREQUEST with an app key (32 random bytes, RSA-encrypted with GSTN's public key);
3. AUTHTOKEN with the OTP (AES-256-ECB with the app key) → auth token + session key (SEK);
4. every GET returns ``data`` encrypted with a per-response key (REK) that is itself encrypted with the SEK.

Fetched returns go to the portal inbox and into matching GSTR-9 workspaces (connector.receive_portal_file),
exactly like files the browser connector captures.

Configuration (Render environment):
    GSP_RETURNS_BASE_URL   the GSP's GSTN pass-through base URL, e.g. https://<gsp>/gus
    GSP_CLIENT_ID          client id issued by the GSP
    GSP_CLIENT_SECRET      client secret issued by the GSP
    GSTN_PUBLIC_KEY        GSTN public key or certificate (PEM text, or base64 of the .cer)
    GSP_EXTRA_HEADERS      optional JSON of extra headers the GSP requires
    GSP_API_PATHS          optional JSON overriding the API paths below (versions differ by GSP)

Collections (company-scoped): gst_gsp_sessions (encrypted keys), gst_gsp_jobs (fetch progress).
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import httpx
from cryptography.hazmat.primitives import padding as sym_padding, serialization
from cryptography.hazmat.primitives.asymmetric import padding as asym_padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.x509 import load_der_x509_certificate, load_pem_x509_certificate
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from backend.dependencies import db, get_current_user
from backend.models import User

from . import parsers as P
from .connector import receive_portal_file
from .router import _now

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/gst-annual/gsp", tags=["GST Sphere — GSP"])

DEFAULT_PATHS = {
    "auth": "/taxpayerapi/v1.0/authenticate",
    "gstr1": "/taxpayerapi/v3.0/returns/gstr1",
    "gstr3b": "/taxpayerapi/v1.0/returns/gstr3b",
    "gstr2b": "/taxpayerapi/v1.0/returns/gstr2b",
}
GSTR1_SECTIONS = ["B2B", "B2CL", "B2CS", "CDNR", "CDNUR", "EXP", "AT", "TXP", "NIL", "HSNSUM"]
GSTR1_NEXT_YEAR_SECTIONS = ["B2B", "B2CL", "CDNR", "EXP"]      # Apr–Oct of the next year: only what spills into Tables 10 / 11
EMPTY_CODES = ("RET11416", "RET13509", "RET2B1016", "RET2B1018", "RET191106")   # "no data for the period"
_JOBS: Dict[str, asyncio.Task] = {}


# ── configuration ────────────────────────────────────────────────────────────


def config() -> Dict[str, Any]:
    paths = dict(DEFAULT_PATHS)
    try:
        paths.update(json.loads(os.environ.get("GSP_API_PATHS") or "{}"))
    except ValueError:
        pass
    try:
        extra = json.loads(os.environ.get("GSP_EXTRA_HEADERS") or "{}")
    except ValueError:
        extra = {}
    return {"base_url": (os.environ.get("GSP_RETURNS_BASE_URL") or "").rstrip("/"), "client_id": os.environ.get("GSP_CLIENT_ID") or "",
            "client_secret": os.environ.get("GSP_CLIENT_SECRET") or "", "public_key": os.environ.get("GSTN_PUBLIC_KEY") or "",
            "extra_headers": extra if isinstance(extra, dict) else {}, "paths": paths}


def missing_settings(cfg: Dict[str, Any]) -> List[str]:
    names = {"base_url": "GSP_RETURNS_BASE_URL", "client_id": "GSP_CLIENT_ID", "client_secret": "GSP_CLIENT_SECRET",
             "public_key": "GSTN_PUBLIC_KEY"}
    return [env for k, env in names.items() if not cfg.get(k)]


def load_public_key(text: str):
    raw = text.strip()
    if "BEGIN CERTIFICATE" in raw:
        return load_pem_x509_certificate(raw.encode()).public_key()
    if "BEGIN PUBLIC KEY" in raw:
        return serialization.load_pem_public_key(raw.encode())
    der = base64.b64decode(raw)
    try:
        return load_der_x509_certificate(der).public_key()
    except ValueError:
        return serialization.load_der_public_key(der)


# ── GSTN crypto ──────────────────────────────────────────────────────────────


def aes_encrypt(key: bytes, plain: bytes) -> bytes:
    padder = sym_padding.PKCS7(128).padder()
    data = padder.update(plain) + padder.finalize()
    enc = Cipher(algorithms.AES(key), modes.ECB()).encryptor()
    return enc.update(data) + enc.finalize()


def aes_decrypt(key: bytes, data: bytes) -> bytes:
    dec = Cipher(algorithms.AES(key), modes.ECB()).decryptor()
    plain = dec.update(data) + dec.finalize()
    unpad = sym_padding.PKCS7(128).unpadder()
    return unpad.update(plain) + unpad.finalize()


def encrypt_app_key(public_key, app_key: bytes) -> str:
    return base64.b64encode(public_key.encrypt(app_key, asym_padding.PKCS1v15())).decode()


def decrypt_response(sek: bytes, body: Dict[str, Any]) -> Any:
    """``rek`` is the response key encrypted with the SEK; ``data`` is base64 JSON encrypted with the REK."""
    rek = aes_decrypt(sek, base64.b64decode(body["rek"]))
    inner = aes_decrypt(rek, base64.b64decode(body["data"]))
    return json.loads(base64.b64decode(inner).decode("utf-8"))


class GSPError(Exception):
    def __init__(self, message: str, code: str = ""):
        super().__init__(message)
        self.code = code


class GSTNClient:
    """One taxpayer session against the GSTN API through the configured GSP."""

    def __init__(self, cfg: Dict[str, Any], gstin: str, username: str, ip: str = "127.0.0.1",
                 transport: Optional[httpx.AsyncBaseTransport] = None):
        self.cfg, self.gstin, self.username, self.ip = cfg, gstin, username, ip
        self.transport = transport
        self.app_key: Optional[bytes] = None
        self.auth_token: Optional[str] = None
        self.sek: Optional[bytes] = None

    def _headers(self, **extra) -> Dict[str, str]:
        h = {"Content-Type": "application/json", "Accept": "application/json", "clientid": self.cfg["client_id"],
             "client-secret": self.cfg["client_secret"], "state-cd": self.gstin[:2], "ip-usr": self.ip,
             "txn": uuid.uuid4().hex, "gstin": self.gstin, "username": self.username}
        h.update({k: str(v) for k, v in self.cfg["extra_headers"].items()})
        h.update({k: v for k, v in extra.items() if v is not None})
        return h

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=self.cfg["base_url"], timeout=60, transport=self.transport)

    @staticmethod
    def _check(resp: httpx.Response) -> Dict[str, Any]:
        try:
            body = resp.json()
        except ValueError:
            raise GSPError(f"The GSP answered {resp.status_code} without JSON.")
        if str(body.get("status_cd")) != "1":
            err = body.get("error") or {}
            raise GSPError(err.get("message") or body.get("message") or f"GSTN refused the request ({resp.status_code}).",
                           str(err.get("error_cd") or ""))
        return body

    async def request_otp(self) -> None:
        self.app_key = secrets.token_bytes(32)
        pub = load_public_key(self.cfg["public_key"])
        async with self._client() as c:
            r = await c.post(self.cfg["paths"]["auth"], headers=self._headers(),
                             json={"action": "OTPREQUEST", "app_key": encrypt_app_key(pub, self.app_key), "username": self.username})
        self._check(r)

    async def verify_otp(self, otp: str) -> Tuple[str, bytes, int]:
        if not self.app_key:
            raise GSPError("Request an OTP first.")
        pub = load_public_key(self.cfg["public_key"])
        async with self._client() as c:
            r = await c.post(self.cfg["paths"]["auth"], headers=self._headers(),
                             json={"action": "AUTHTOKEN", "app_key": encrypt_app_key(pub, self.app_key), "username": self.username,
                                   "otp": base64.b64encode(aes_encrypt(self.app_key, otp.strip().encode())).decode()})
        body = self._check(r)
        self.auth_token = body["auth_token"]
        self.sek = aes_decrypt(self.app_key, base64.b64decode(body["sek"]))
        return self.auth_token, self.sek, int(body.get("expiry") or 360)

    async def get(self, path_key: str, params: Dict[str, str], ret_period: str) -> Optional[Any]:
        if not (self.auth_token and self.sek):
            raise GSPError("No active GSTN session — verify the OTP again.")
        async with self._client() as c:
            r = await c.get(self.cfg["paths"][path_key], params={"gstin": self.gstin, **params},
                            headers=self._headers(**{"auth-token": self.auth_token, "ret_period": ret_period}))
        try:
            body = self._check(r)
        except GSPError as exc:
            if exc.code in EMPTY_CODES or "no record" in str(exc).lower() or "no data" in str(exc).lower():
                return None
            raise
        return decrypt_response(self.sek, body)

    async def gstr1(self, period: str, sections: List[str]) -> Optional[Dict[str, Any]]:
        out: Dict[str, Any] = {"gstin": self.gstin, "fp": period}
        found = False
        for sec in sections:
            data = await self.get("gstr1", {"action": sec, "ret_period": period}, period)
            if isinstance(data, dict):
                out.update({k: v for k, v in data.items() if k not in ("gstin", "fp", "ret_period")})
                found = True
        return out if found else None

    async def gstr3b(self, period: str) -> Optional[Dict[str, Any]]:
        data = await self.get("gstr3b", {"action": "RETSUM", "ret_period": period}, period)
        if isinstance(data, dict):
            data.setdefault("gstin", self.gstin)
            data.setdefault("ret_period", period)
        return data

    async def gstr2b(self, period: str) -> Optional[Dict[str, Any]]:
        first = await self.get("gstr2b", {"action": "GET2B", "rtnprd": period}, period)
        if not isinstance(first, dict):
            return None
        pages = int(first.get("fc") or (first.get("data") or {}).get("fc") or 0)
        if pages > 1:  # large 2B comes in numbered parts: merge their documents
            docdata = (first.get("data") or {}).setdefault("docdata", {})
            for n in range(2, pages + 1):
                part = await self.get("gstr2b", {"action": "GET2B", "rtnprd": period, "file_num": str(n)}, period)
                for sec, rows in (((part or {}).get("data") or {}).get("docdata") or {}).items():
                    docdata.setdefault(sec, []).extend(rows or [])
        if isinstance(first.get("data"), dict):
            first["data"].setdefault("gstin", self.gstin)
            first["data"].setdefault("rtnprd", period)
        return first


# ── session storage (keys encrypted at rest) ─────────────────────────────────


def _seal(b: bytes) -> str:
    from backend.passwords import _encrypt
    return _encrypt(base64.b64encode(b).decode())


def _open(s: str) -> bytes:
    from backend.passwords import _decrypt
    return base64.b64decode(_decrypt(s))


async def client_for(gstin: str, transport=None) -> GSTNClient:
    cfg = config()
    sess = await db.gst_gsp_sessions.find_one({"gstin": gstin}, {"_id": 0})
    if not sess or not sess.get("auth_token_enc"):
        raise HTTPException(400, f"No GSTN session for {gstin}. Request and verify an OTP first.")
    if sess.get("expires_at") and sess["expires_at"] < _now():
        raise HTTPException(400, f"The GSTN session for {gstin} has expired. Verify a new OTP.")
    c = GSTNClient(cfg, gstin, sess["username"], sess.get("ip") or "127.0.0.1", transport)
    c.auth_token = _open(sess["auth_token_enc"]).decode()
    c.sek = _open(sess["sek_enc"])
    return c


_TRANSPORT: Optional[httpx.AsyncBaseTransport] = None   # tests plug a simulated GSTN in here


def _ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")
    return (fwd.split(",")[0].strip() or (request.client.host if request.client else "")) or "127.0.0.1"


@router.get("/status")
async def gsp_status(current_user: User = Depends(get_current_user)):
    cfg = config()
    miss = missing_settings(cfg)
    sessions = await db.gst_gsp_sessions.find({}, {"_id": 0, "gstin": 1, "username": 1, "expires_at": 1, "verified_at": 1}).to_list(500)
    now = _now()
    for s in sessions:
        s["active"] = bool(s.get("expires_at") and s["expires_at"] > now)
    return {"configured": not miss, "missing": miss, "base_url": cfg["base_url"], "sessions": sessions}


class OtpIn(BaseModel):
    gstin: str
    username: str


@router.post("/otp")
async def gsp_otp(body: OtpIn, request: Request, current_user: User = Depends(get_current_user)):
    cfg = config()
    if missing_settings(cfg):
        raise HTTPException(400, "GSP is not connected yet. Add " + ", ".join(missing_settings(cfg)) + " on the server.")
    g = P.clean_gstin(body.gstin)
    if not P.gstin_ok(g):
        raise HTTPException(400, "Not a valid GSTIN.")
    c = GSTNClient(cfg, g, body.username.strip(), _ip(request), _TRANSPORT)
    try:
        await c.request_otp()
    except (GSPError, httpx.HTTPError) as exc:
        raise HTTPException(502, f"GSTN did not send the OTP: {exc}. Check that API access is enabled on the portal for this username.")
    await db.gst_gsp_sessions.update_one({"gstin": g}, {"$set": {"gstin": g, "username": c.username, "ip": c.ip, "app_key_enc": _seal(c.app_key),
                                                                 "otp_requested_at": _now(), "auth_token_enc": None, "sek_enc": None,
                                                                 "expires_at": None}}, upsert=True)
    return {"sent": True, "message": "OTP sent to the taxpayer's registered mobile and email."}


class VerifyIn(BaseModel):
    gstin: str
    otp: str


@router.post("/verify")
async def gsp_verify(body: VerifyIn, current_user: User = Depends(get_current_user)):
    g = P.clean_gstin(body.gstin)
    sess = await db.gst_gsp_sessions.find_one({"gstin": g}, {"_id": 0})
    if not sess or not sess.get("app_key_enc"):
        raise HTTPException(400, "Request an OTP first.")
    c = GSTNClient(config(), g, sess["username"], sess.get("ip") or "127.0.0.1", _TRANSPORT)
    c.app_key = _open(sess["app_key_enc"])
    try:
        token, sek, minutes = await c.verify_otp(body.otp)
    except (GSPError, httpx.HTTPError) as exc:
        raise HTTPException(400, f"OTP not accepted: {exc}")
    exp = (datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat()
    await db.gst_gsp_sessions.update_one({"gstin": g}, {"$set": {"auth_token_enc": _seal(token.encode()), "sek_enc": _seal(sek),
                                                                 "expires_at": exp, "verified_at": _now(), "app_key_enc": None}})
    return {"verified": True, "expires_at": exp}


@router.delete("/sessions/{gstin}")
async def gsp_logout(gstin: str, current_user: User = Depends(get_current_user)):
    await db.gst_gsp_sessions.delete_one({"gstin": P.clean_gstin(gstin)})
    return {"removed": True}


class FetchIn(BaseModel):
    gstin: str
    fy: Optional[str] = None                  # a whole year (+ Apr–Oct of the next year for GSTR-1 / 2B)
    periods: Optional[List[str]] = None       # or explicit MMYYYY months
    returns: List[str] = ["GSTR1", "GSTR3B", "GSTR2B"]


def plan_calls(fy: Optional[str], periods: Optional[List[str]], returns: List[str]) -> List[Tuple[str, str, bool]]:
    """(return, period, next_year_window) in fetch order."""
    if periods:
        return [(r, p, False) for p in periods for r in returns]
    s = int(fy[:4])
    year = [f"{m:02d}{s}" for m in range(4, 13)] + [f"{m:02d}{s + 1}" for m in (1, 2, 3)]
    nxt = [f"{m:02d}{s + 1}" for m in range(4, 11)]
    out = [(r, p, False) for p in year for r in returns]
    out += [(r, p, True) for p in nxt for r in returns if r in ("GSTR1", "GSTR2B")]
    return out


def estimate_calls(plan: List[Tuple[str, str, bool]]) -> int:
    return sum(len(GSTR1_NEXT_YEAR_SECTIONS if nxt else GSTR1_SECTIONS) if r == "GSTR1" else 1 for r, _, nxt in plan)


async def _run_fetch(job_id: str, gstin: str, plan: List[Tuple[str, str, bool]], user: User):
    job = await db.gst_gsp_jobs.find_one({"id": job_id}, {"_id": 0})
    try:
        client = await client_for(gstin, _TRANSPORT)
    except HTTPException as exc:
        await db.gst_gsp_jobs.update_one({"id": job_id}, {"$set": {"state": "failed", "error": exc.detail, "finished_at": _now()}})
        return
    for ret_type, period, nxt in plan:
        job["current"] = f"{ret_type} {period[:2]}/{period[2:]}"
        await db.gst_gsp_jobs.update_one({"id": job_id}, {"$set": {"current": job["current"], "done": job["done"]}})
        try:
            if ret_type == "GSTR1":
                data = await client.gstr1(period, GSTR1_NEXT_YEAR_SECTIONS if nxt else GSTR1_SECTIONS)
            elif ret_type == "GSTR3B":
                data = await client.gstr3b(period)
            else:
                data = await client.gstr2b(period)
            if data is None:
                job["empty"].append(job["current"])
            else:
                name = f"{ret_type}_{gstin}_{period}.json"
                res = await receive_portal_file(name, json.dumps(data).encode(), user, "gsp", expect_gstin=gstin)
                job["files"].append({"name": name, "ok": all(r.get("ok") for r in res), "filed_to": sum(len(r.get("filed_to") or []) for r in res)})
        except (GSPError, httpx.HTTPError) as exc:
            job["errors"].append({"what": job["current"], "error": str(exc)[:300]})
            if isinstance(exc, GSPError) and ("auth" in str(exc).lower() or exc.code.startswith("AUTH")):
                break   # session gone: stop instead of failing every remaining call
        job["done"] += 1
        await db.gst_gsp_jobs.update_one({"id": job_id}, {"$set": {k: job[k] for k in ("done", "files", "errors", "empty")}})
    await db.gst_gsp_jobs.update_one({"id": job_id}, {"$set": {"state": "done", "current": "", "finished_at": _now(),
                                                               **{k: job[k] for k in ("done", "files", "errors", "empty")}}})


@router.post("/fetch")
async def gsp_fetch(body: FetchIn, wait: bool = False, current_user: User = Depends(get_current_user)):
    g = P.clean_gstin(body.gstin)
    rets = [r for r in body.returns if r in ("GSTR1", "GSTR3B", "GSTR2B")]
    if not rets:
        raise HTTPException(400, "Choose GSTR-1, GSTR-3B and/or GSTR-2B.")
    if not body.periods and not (body.fy and len(body.fy) == 7):
        raise HTTPException(400, "Give a financial year (2025-26) or the months to fetch.")
    if body.periods and any(not (len(p) == 6 and p.isdigit()) for p in body.periods):
        raise HTTPException(400, "Months must look like 032026.")
    await client_for(g)   # fail fast when there is no session
    plan = plan_calls(body.fy, body.periods, rets)
    job = {"id": str(uuid.uuid4()), "gstin": g, "state": "running", "total": len(plan), "done": 0, "current": "", "files": [],
           "errors": [], "empty": [], "calls_estimate": estimate_calls(plan), "started_at": _now(), "finished_at": None,
           "started_by": str(current_user.id)}
    await db.gst_gsp_jobs.insert_one(dict(job))
    if wait:                      # inline run, for scripts and tests
        await _run_fetch(job["id"], g, plan, current_user)
        return await db.gst_gsp_jobs.find_one({"id": job["id"]}, {"_id": 0})
    _JOBS[job["id"]] = asyncio.create_task(_run_fetch(job["id"], g, plan, current_user))
    job.pop("_id", None)
    return job


@router.get("/jobs/{job_id}")
async def gsp_job(job_id: str, current_user: User = Depends(get_current_user)):
    job = await db.gst_gsp_jobs.find_one({"id": job_id}, {"_id": 0})
    if not job:
        raise HTTPException(404, "Fetch job not found.")
    return job


@router.post("/estimate")
async def gsp_estimate(body: FetchIn, current_user: User = Depends(get_current_user)):
    plan = plan_calls(body.fy, body.periods, [r for r in body.returns if r in ("GSTR1", "GSTR3B", "GSTR2B")])
    return {"returns": len(plan), "api_calls": estimate_calls(plan)}

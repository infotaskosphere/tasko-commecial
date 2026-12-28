"""Trademark Sphere — extra tools: bulk renewals (TM-R prep sheet with fees), class finder, logo match, domain check, WhatsApp send.

Honest limits: the logo match compares an uploaded logo with the logos of the firm's own portfolio only; the domain check
only sees whether a name resolves on the internet (confirm availability at a registrar); the class finder is keyword-based.
"""
from __future__ import annotations

import asyncio
import base64
import io
import logging
import re
import socket
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from backend.dependencies import db, get_current_user
from backend.models import User
from backend.trademark_portfolio import OWN, _iso, _need_view
from backend.request_speed import aside

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/trademark-sphere/tools", tags=["Trademark Tools"])
IST = ZoneInfo("Asia/Kolkata")

# IP India official fees per class for Form TM-R (renewal), https://ipindia.gov.in/ forms-and-official-fees. Check them before paying.
FEE_E, FEE_P = 9000, 10000
SURCHARGE_E, SURCHARGE_P = 4500, 5000
RESTORE_E, RESTORE_P = 9000, 10000        # restoration charge on top of the renewal fee (reported by practitioner sources; confirm on the portal)
EARLY_DAYS, GRACE_DAYS = 365, 183         # renewal may be filed up to 1 year before expiry, and up to 6 months after with a surcharge


def renewal_state(valid_upto: date, today: date) -> Optional[str]:
    if valid_upto > today + timedelta(days=EARLY_DAYS):
        return None
    if valid_upto >= today:
        return "renew"
    return "late" if (today - valid_upto).days <= GRACE_DAYS else "restore"


def renewal_fee(state: str, efiling: bool = True) -> Dict[str, int]:
    base, sur, res = (FEE_E, SURCHARGE_E, RESTORE_E) if efiling else (FEE_P, SURCHARGE_P, RESTORE_P)
    return {"renewal": base, "surcharge": sur if state == "late" else 0, "restoration": res if state == "restore" else 0,
            "total": base + (sur if state == "late" else 0) + (res if state == "restore" else 0)}


async def renewal_rows(today: Optional[date] = None, efiling: bool = True) -> List[Dict[str, Any]]:
    today = today or datetime.now(IST).date()
    rows = []
    async for m in db.trademark_sphere.find({**OWN, "valid_upto": {"$exists": True, "$ne": ""}}, {"_id": 0}):
        if "regist" not in str(m.get("tm_status") or "").lower():
            continue
        up = _iso(m.get("valid_upto"))
        st = renewal_state(up, today) if up else None
        if not st:
            continue
        fee = renewal_fee(st, efiling)
        rows.append({"id": m["id"], "word_mark": m.get("word_mark"), "application_number": m.get("application_number"),
                     "class_number": m.get("class_number") or "", "proprietor": m.get("proprietor") or m.get("applicant_name") or "",
                     "address": m.get("address") or "", "valid_upto": up.isoformat(), "days_left": (up - today).days, "state": st,
                     "goods_and_services": m.get("goods_and_services") or "", "estimated": bool(m.get("valid_upto_estimated")), **fee})
    rows.sort(key=lambda r: r["valid_upto"])
    return rows


def renewals_xlsx(rows: List[Dict[str, Any]]) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    wb = Workbook()
    ws = wb.active
    ws.title = "TM-R preparation"
    head = ["Application no.", "Mark", "Class", "Proprietor", "Address", "Valid upto", "Filing type", "Renewal fee", "Surcharge", "Restoration", "Total fee", "Goods / services"]
    ws.append(head)
    for c in ws[1]:
        c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="0D3B66")
    label = {"renew": "Renewal", "late": "Renewal with surcharge", "restore": "Restoration"}
    for r in rows:
        ws.append([r["application_number"], r["word_mark"], r["class_number"], r["proprietor"], r["address"], r["valid_upto"], label[r["state"]],
                   r["renewal"], r["surcharge"], r["restoration"], r["total"], r["goods_and_services"][:300]])
    n = len(rows) + 1
    ws.append(["", "", "", "", "", "", "Total", f"=SUM(H2:H{n})", f"=SUM(I2:I{n})", f"=SUM(J2:J{n})", f"=SUM(K2:K{n})", ""])
    for c in ws[n + 1]:
        c.font = Font(bold=True)
    for col in ws.columns:
        ws.column_dimensions[col[0].column_letter].width = min(40, max(11, max(len(str(c.value or "")) for c in col[:30]) + 2))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@router.get("/renewals")
async def renewals(efiling: bool = True, user: User = Depends(get_current_user)):
    _need_view(user)
    rows = await renewal_rows(efiling=efiling)
    return {"rows": rows, "total": sum(r["total"] for r in rows), "efiling": efiling,
            "note": "Renewal is filed on Form TM-R on the IP India portal. Fees are per class; confirm them on the official fee schedule before paying."}


@router.get("/renewals/export")
async def renewals_export(efiling: bool = True, user: User = Depends(get_current_user)):
    _need_view(user)
    return StreamingResponse(io.BytesIO((await aside(renewals_xlsx, await renewal_rows(efiling=efiling)))),
                             media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": 'attachment; filename="TM-R-preparation.xlsx"'})


# ── class finder ───────────────────────────────────────────────────────────────

CLASSES: Dict[int, Dict[str, Any]] = {
    3: {"name": "Cosmetics, soaps, perfumery", "kw": ("cosmetic", "soap", "shampoo", "perfume", "skin care", "lotion", "cream", "beauty", "detergent")},
    5: {"name": "Pharmaceuticals, medical preparations", "kw": ("pharma", "medicine", "drug", "tablet", "syrup", "ayurved", "supplement", "vitamin", "sanitary")},
    7: {"name": "Machines and machine tools", "kw": ("machine", "motor", "pump", "engine", "generator", "tool machine")},
    9: {"name": "Software, electronics, scientific apparatus", "kw": ("software", "app ", "mobile app", "computer", "electronic", "camera", "charger", "headphone", "download")},
    11: {"name": "Lighting, heating, cooking apparatus", "kw": ("lamp", "light", "heater", "cooker", "refrigerat", "air condition", "water purif")},
    12: {"name": "Vehicles", "kw": ("vehicle", "car ", "bike", "bicycle", "tyre", "automobile", "scooter")},
    14: {"name": "Jewellery, watches", "kw": ("jewel", "gold", "silver", "watch", "gem", "diamond")},
    16: {"name": "Paper, stationery, printed matter", "kw": ("paper", "stationery", "book", "pen ", "notebook", "printed", "magazine")},
    18: {"name": "Leather goods, bags", "kw": ("leather", "bag", "wallet", "luggage", "umbrella", "purse")},
    20: {"name": "Furniture", "kw": ("furniture", "chair", "table", "mattress", "bed ", "sofa")},
    21: {"name": "Household utensils", "kw": ("utensil", "kitchenware", "bottle", "crockery", "cookware", "container")},
    24: {"name": "Textiles and fabrics", "kw": ("fabric", "textile", "bed linen", "curtain", "towel", "cloth material")},
    25: {"name": "Clothing, footwear, headgear", "kw": ("cloth", "garment", "apparel", "shirt", "footwear", "shoe", "saree", "dress", "wear")},
    29: {"name": "Meat, dairy, processed foods", "kw": ("milk", "dairy", "ghee", "paneer", "meat", "pickle", "edible oil", "dry fruit", "processed food")},
    30: {"name": "Coffee, tea, flour, bakery, spices", "kw": ("tea", "coffee", "flour", "rice", "spice", "bakery", "biscuit", "sweet", "snack", "namkeen", "masala", "bread")},
    32: {"name": "Beers, non-alcoholic beverages", "kw": ("beverage", "juice", "soft drink", "mineral water", "energy drink", "soda")},
    35: {"name": "Advertising, business, retail services", "kw": ("retail", "trading", "marketing", "advertis", "consultancy", "business management", "e-commerce", "wholesale", "franchise")},
    36: {"name": "Insurance, finance, real estate", "kw": ("finance", "insurance", "loan", "real estate", "investment", "banking", "broking")},
    37: {"name": "Construction, repair", "kw": ("construction", "repair", "installation", "building", "plumbing")},
    38: {"name": "Telecommunications", "kw": ("telecom", "broadcast", "messaging", "internet service")},
    39: {"name": "Transport, travel, storage", "kw": ("transport", "logistics", "courier", "travel", "cargo", "storage", "tour")},
    41: {"name": "Education, training, entertainment", "kw": ("education", "training", "coaching", "school", "entertainment", "sports", "event", "film")},
    42: {"name": "IT services, design, research", "kw": ("software develop", "it service", "web design", "saas", "cloud", "technology service", "research")},
    43: {"name": "Food and drink services, hotels", "kw": ("restaurant", "cafe", "hotel", "catering", "food service", "bar ", "hospitality", "resort")},
    44: {"name": "Medical, beauty and agricultural services", "kw": ("clinic", "hospital", "salon", "spa", "dental", "health service", "veterinar")},
    45: {"name": "Legal and security services", "kw": ("legal", "law firm", "security service", "matrimon", "detective")},
}


def suggest_classes(text: str, limit: int = 3) -> List[Dict[str, Any]]:
    low = f" {(text or '').lower()} "
    scored = []
    for no, c in CLASSES.items():
        hits = [k for k in c["kw"] if k in low]
        if hits:
            scored.append({"class": no, "name": c["name"], "matched": hits[:4], "score": len(hits)})
    scored.sort(key=lambda s: (-s["score"], s["class"]))
    return scored[:limit]


class ClassifyIn(BaseModel):
    text: str = Field(..., min_length=2, max_length=2000)


@router.post("/classify")
async def classify(body: ClassifyIn, user: User = Depends(get_current_user)):
    _need_view(user)
    return {"suggestions": suggest_classes(body.text),
            "note": "Keyword-based suggestion from the Nice classification. Check the class headings and your goods before filing."}


@router.post("/classify-missing")
async def classify_missing(user: User = Depends(get_current_user)):
    """Marks with no class get a suggested class (kept in 'suggested_class'; the real class is never overwritten)."""
    _need_view(user)
    n = 0
    async for m in db.trademark_sphere.find({**OWN, "$or": [{"class_number": {"$in": ["", None]}}, {"class_number": {"$exists": False}}]},
                                            {"_id": 0, "id": 1, "word_mark": 1, "goods_and_services": 1}):
        s = suggest_classes(f"{m.get('goods_and_services') or ''} {m.get('word_mark') or ''}", 1)
        if s:
            await db.trademark_sphere.update_one({"id": m["id"]}, {"$set": {"suggested_class": str(s[0]["class"])}})
            n += 1
    return {"suggested": n}


# ── logo match ─────────────────────────────────────────────────────────────────


def logo_hashes(data: bytes) -> Dict[str, int]:
    """64-bit difference hash and average hash of an image: small, fast and tolerant of resizing and colour changes."""
    from PIL import Image
    im = Image.open(io.BytesIO(data)).convert("L")
    d = list(im.resize((9, 8)).getdata())
    dh = sum(1 << i for i, (a, b) in enumerate((d[r * 9 + c], d[r * 9 + c + 1]) for r in range(8) for c in range(8)) if a > b)
    a8 = list(im.resize((8, 8)).getdata())
    avg = sum(a8) / 64
    ah = sum(1 << i for i, v in enumerate(a8) if v > avg)
    return {"d": dh, "a": ah}


def similarity(h1: Dict[str, int], h2: Dict[str, int]) -> int:
    dist = bin(h1["d"] ^ h2["d"]).count("1") + bin(h1["a"] ^ h2["a"]).count("1")
    return int(round(100 * (1 - dist / 128)))


class LogoIn(BaseModel):
    image_base64: str = Field(..., max_length=3_000_000)


async def _fetch_image(url: str) -> Optional[bytes]:
    p = urlparse(url or "")
    if p.scheme != "https" or not p.hostname or p.hostname in ("localhost",) or re.match(r"^[\d.]+$", p.hostname or ""):
        return None
    try:
        async with httpx.AsyncClient(timeout=8, follow_redirects=False) as c:
            r = await c.get(url)
            return r.content if r.status_code == 200 and len(r.content) < 3_000_000 else None
    except Exception:
        return None


@router.post("/logo-match")
async def logo_match(body: LogoIn, user: User = Depends(get_current_user)):
    _need_view(user)
    try:
        raw = base64.b64decode(body.image_base64.split(",")[-1], validate=False)
        mine = logo_hashes(raw)
    except Exception:
        raise HTTPException(400, "That file is not a usable image. Upload a PNG or JPG.")
    out, checked = [], 0
    async for m in db.trademark_sphere.find({**OWN, "trademark_image_url": {"$exists": True, "$ne": ""}},
                                            {"_id": 0, "id": 1, "word_mark": 1, "application_number": 1, "class_number": 1,
                                             "trademark_image_url": 1, "logo_hash": 1}).limit(120):
        h = m.get("logo_hash")
        if not h:
            img = await _fetch_image(m["trademark_image_url"])
            if not img:
                continue
            try:
                h = logo_hashes(img)
            except Exception:
                continue
            await db.trademark_sphere.update_one({"id": m["id"]}, {"$set": {"logo_hash": {"d": str(h["d"]), "a": str(h["a"])}}})
        else:
            h = {"d": int(h["d"]), "a": int(h["a"])}
        checked += 1
        sc = similarity(mine, h)
        if sc >= 60:
            out.append({"id": m["id"], "word_mark": m.get("word_mark"), "application_number": m.get("application_number"),
                        "class_number": m.get("class_number"), "image": m["trademark_image_url"], "similarity": sc})
    out.sort(key=lambda r: -r["similarity"])
    return {"matches": out[:10], "checked": checked,
            "note": "Compared with the logos of your own portfolio only. A high score means the shapes look alike; it is not a legal opinion."}


# ── domain check ───────────────────────────────────────────────────────────────

TLDS = ("in", "com", "co.in", "net", "org")


async def _resolves(host: str) -> bool:
    loop = asyncio.get_running_loop()
    try:
        await asyncio.wait_for(loop.run_in_executor(None, socket.getaddrinfo, host, None), timeout=5)
        return True
    except Exception:
        return False


@router.get("/domains")
async def domains(name: str = Query(..., min_length=2, max_length=63), user: User = Depends(get_current_user)):
    _need_view(user)
    label = re.sub(r"[^a-z0-9-]", "", name.lower().replace(" ", ""))
    if len(label) < 2:
        raise HTTPException(400, "Enter a brand name using letters or numbers.")
    results = await asyncio.gather(*[_resolves(f"{label}.{t}") for t in TLDS])
    return {"name": label, "domains": [{"domain": f"{label}.{t}", "in_use": ok} for t, ok in zip(TLDS, results)],
            "note": "'In use' means the name points to a website or server. 'No site found' can still be a registered domain: confirm at a registrar before relying on it."}


# ── WhatsApp ───────────────────────────────────────────────────────────────────


class WhatsAppIn(BaseModel):
    to: str = Field(..., min_length=8, max_length=20)
    message: str = Field(..., min_length=1, max_length=2000)


@router.post("/whatsapp")
async def whatsapp(body: WhatsAppIn, user: User = Depends(get_current_user)):
    """Send a trademark alert or status through the firm's connected WhatsApp session (needs the user's WhatsApp access)."""
    _need_view(user)
    from backend.whatsapp_integration import WASendMessageRequest, send_message
    return await send_message(WASendMessageRequest(to=body.to, message=body.message, message_type="trademark"), user)

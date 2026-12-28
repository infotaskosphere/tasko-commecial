"""ChatPilot's checklists are the ones on LeadSense > Document Checklist.

The standard lists live in standard_checklists.json (the same as frontend/src/lib/documentChecklists.js, which a test
keeps in step); what a firm changed or added there is in `document_checklists`, one document per firm. A ChatPilot
service that has a `checklist_id` takes its documents from that list, so an edit in LeadSense reaches ChatPilot.
Every checklist ChatPilot shares also goes as a PDF.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import List, Optional

# ChatPilot services that are about the same work as a LeadSense checklist.
LINKS = {
    "gst_registration": "gst-registration",
    "company_registration_pvt_ltd": "company-formation",
    "llp_registration": "company-formation",
    "trademark_registration": "trademark",
    "msme_udyam_registration": "udyam",
}

# Shortcut and the words people use, for the LeadSense checklists that become services of their own.
EXTRA = {
    "company-formation": ("#formation", ["company formation", "section 8"]),
    "trademark": ("#trademark", ["trademark"]),
    "gst-registration": ("#gst", ["gst registration"]),
    "rof": ("#rof", ["partnership firm registration", "register of firms"]),
    "udyam": ("#msme", ["udyam", "msme registration"]),
    "startup-india": ("#startup", ["startup india", "dpiit"]),
    "gem": ("#gem", ["gem registration", "gem portal"]),
    "gift-city": ("#giftcity", ["gift city", "ifsc unit"]),
    "12a-80g": ("#12a", ["12a", "80g", "ngo registration"]),
    "trust-audit": ("#trustaudit", ["trust audit"]),
    "drug-licence": ("#drug", ["drug licence", "drug license"]),
}



@lru_cache(maxsize=1)
def standard() -> tuple:
    return tuple(json.loads((Path(__file__).with_name("standard_checklists.json")).read_text(encoding="utf-8")))


def _raw_db():
    from backend import dependencies

    raw = getattr(dependencies, "_raw_db", None)
    return raw if raw is not None else dependencies.db


async def firm_lists(*firms: Optional[str]) -> List[dict]:
    """The standard checklists with the firm's saved versions laid over them, then the ones the firm added.
    `firms` are tried in order: the first that has saved anything wins (none saved: the standard lists)."""
    saved: dict = {}
    for firm in [*firms, "_owner"] if not any(firms) else firms:
        if not firm:
            continue
        doc = await _raw_db()["document_checklists"].find_one({"company_id": str(firm)}, {"_id": 0, "checklists": 1})
        if doc and doc.get("checklists"):
            saved = doc["checklists"]
            break
    known = {c["id"] for c in standard()}
    return [saved.get(c["id"], c) for c in standard()] + [c for cid, c in saved.items() if cid not in known]


def titles(cl: dict) -> List[str]:
    return [str(i.get("text") or "") for s in cl.get("sections") or [] for i in s.get("items") or [] if i.get("text")]


def apply(settings: dict, lists: List[dict]) -> dict:
    """Link the services to the LeadSense lists, add the lists that have no service yet, and fill in their documents.

    `leadsense_seen` remembers which lists have been offered, so a service the Admin removed stays removed."""
    by_id = {c["id"]: c for c in lists}
    services = settings["services"]
    first_time = settings.get("leadsense_seen") is None
    seen = list(settings.get("leadsense_seen") or [])
    if first_time:                      # settings saved before the lists were shared: link the matching services
        for sv in services:
            slug = re.sub(r"[^a-z0-9]+", "_", sv["name"].lower()).strip("_")[:40]
            if not sv.get("checklist_id"):
                sv["checklist_id"] = LINKS.get(sv["id"]) or LINKS.get(slug) or ""
    linked = {sv.get("checklist_id") for sv in services}
    names = {sv["name"].lower() for sv in services}
    ids = {sv["id"] for sv in services}
    shortcuts = {sv.get("shortcut") for sv in services}
    for cl in lists:
        cid = cl["id"]
        if cid in seen:
            continue
        seen.append(cid)
        if cid in linked:
            continue
        name = str(cl.get("short") or cl.get("name") or cid)[:100]
        if name.lower() in names or cid in ids:
            continue
        shortcut, words = EXTRA.get(cid, ("", []))
        services.append({"id": cid[:40], "name": name, "enabled": True, "price": 0.0, "keywords": list(words),
                         "checklist": titles(cl), "shortcut": "" if shortcut in shortcuts else shortcut, "checklist_id": cid})
        names.add(name.lower())
        shortcuts.add(shortcut)
    settings["leadsense_seen"] = seen[-200:]
    for sv in services:
        cl = by_id.get(sv.get("checklist_id") or "")
        if not cl:
            continue                    # no list, or one deleted in LeadSense: keep the documents saved here
        sv["checklist"] = titles(cl)
        sv["checklist_name"] = str(cl.get("short") or cl.get("name") or "")
        sv["sheet"] = {k: cl.get(k) for k in ("name", "short", "sections", "notes", "note")}
    return settings


def sheet(service: dict) -> dict:
    """What the PDF is drawn from: the LeadSense list, or the service's own documents."""
    return service.get("sheet") or {"name": service["name"], "short": service["name"], "sections": [
        {"title": "", "items": [{"text": d} for d in service.get("checklist") or []]}]}


def message_lines(service: dict) -> List[str]:
    """The documents as WhatsApp text, numbered the way the PDF numbers them."""
    lines, n = [], 0
    for section in sheet(service).get("sections") or []:
        if section.get("title"):
            lines.append(f"*{section['title']}*")
        for item in section.get("items") or []:
            n += 1
            options = [o for o in item.get("options") or [] if o]
            line = f"{n}. {item.get('text')}"
            if item.get("pick") and options:
                line += f" ({str(item['pick']).lower()})"
            if item.get("optional"):
                line += " (optional)"
            if item.get("note"):
                line += f" - {item['note']}"
            lines.append(line)
            lines.extend(f"    - {o}" for o in options)
    return lines

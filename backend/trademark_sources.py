"""Where a trademark availability search looks: QuickCompany's pages, plus the TradeMarx data service when its
key is set on the server. Both routers call availability_search(); for_storage() keeps saved reports small."""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from backend.scraper import search_trademarks
from backend.services import trademarx_client as tmx

logger = logging.getLogger(__name__)

# TradeMarx allows 200 searches a day for the whole server. A bulk run of 20 names must leave some for the rest.
BULK_RESERVE = 60


def _from_record(rec: Dict[str, Any]) -> Dict[str, Any]:
    number = str(rec.get("applicationNo") or "").strip()
    cls = str(rec.get("tmClass") or "").strip()
    return {
        "application_id": number,
        "name": str(rec.get("name") or "").strip(),
        "applicant": str(rec.get("proprietorName") or "").strip() or None,
        "attorney": None,
        "status": str(rec.get("trademarkStatus") or "").strip() or "Unknown",
        "class": int(cls) if cls.isdigit() else None,
        "mark_type": str(rec.get("type") or "").strip() or None,
        "filing_date": str(rec.get("applicationDate") or "").strip() or None,
        "description": rec.get("details")[:2000] if isinstance(rec.get("details"), str) else None,
        "detail_url": rec.get("url") or None,
        "mark_image_url": rec.get("imgUrl") or None,
        "found_in": "trademarx.in",
    }


async def _from_trademarx(name: str, class_filters: Optional[List[int]], reserve: int):
    """(records, answered) — answered is False when the service is off, out of quota or did not reply."""
    if not tmx.configured():
        return [], False
    records: List[Dict[str, Any]] = []
    answered = False
    for cls in (class_filters or [None]):
        if not tmx.available("search", reserve):
            logger.info("TradeMarx search skipped for %r: today's limit is nearly used", name)
            break
        try:
            data = await tmx.search(name, cls)
        except Exception as exc:  # optional source: the search goes on without it
            logger.warning("TradeMarx search failed for %r: %s", name, exc)
            break
        answered = True
        records.extend(_from_record(r) for r in tmx._records(data) if isinstance(r, dict))
    return records, answered


async def availability_search(name: str, class_filters: Optional[List[int]] = None, reserve: int = 0) -> Dict[str, Any]:
    scraped = await search_trademarks(name, class_filters=class_filters)
    records, answered = await _from_trademarx(name, class_filters, reserve)
    scraped["sources"] = ["quickcompany.in"]
    if not answered:
        return scraped

    results = list(scraped.get("results") or [])
    known = {r.get("application_id"): r for r in results if r.get("application_id")}
    added = 0
    for rec in records:
        if not rec["application_id"] or not rec["name"]:
            continue
        mine = known.get(rec["application_id"])
        if mine is None:
            known[rec["application_id"]] = rec
            results.append(rec)
            added += 1
            continue
        for key in ("applicant", "class", "filing_date", "mark_image_url"):
            if not mine.get(key):
                mine[key] = rec.get(key)
        if mine.get("status") in (None, "", "Unknown"):
            mine["status"] = rec["status"]
    logger.info("TradeMarx search %r: %d records, %d not on QuickCompany", name, len(records), added)
    scraped["results"] = results
    scraped["sources"] = ["quickcompany.in", "trademarx.in"]
    scraped["source"] = "quickcompany.in + trademarx.in"
    return scraped


def for_storage(report: Dict[str, Any]) -> Dict[str, Any]:
    """The report as it is saved in the database: without the mark pictures (base64, repeated in several lists),
    which would fill the 512 MB database in a few hundred reports. The picture's web address is kept."""
    slim = dict(report)
    for key, value in report.items():
        if isinstance(value, list) and value and isinstance(value[0], dict):
            rows = []
            for row in value:
                row = {k: v for k, v in row.items() if k != "mark_image_data_url"}
                if isinstance(row.get("description"), str):
                    row["description"] = row["description"][:400]
                rows.append(row)
            slim[key] = rows
    return slim

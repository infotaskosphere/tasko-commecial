"""
QuickCompany.in trademark search: fetches the result pages for a brand name.

    https://www.quickcompany.in/trademarks?q=<name>&page=N                    all classes
    https://www.quickcompany.in/trademarks?q=<name>&classes[]=<C>&page=N      one class

QuickCompany lists the top 100 matches of a search (four pages), so a class search is made for every class asked
for, and the result says when more marks exist than could be read. Page reading is in quickcompany_pages.py.
A page that cannot be fetched or understood is recorded as failed: it is never counted as "no trademark".
"""
from __future__ import annotations

import asyncio
import base64
import logging
import contextvars
import random
from typing import List, Dict, Optional, Set, Tuple

import httpx

from backend.quickcompany_pages import ACCEPT_ENCODING, parse_search_page

logger = logging.getLogger(__name__)

BASE_URL   = "https://www.quickcompany.in"
SEARCH_URL = f"{BASE_URL}/trademarks"

# Generic (all-class) pagination limit
MAX_PAGES = 20
# Class-specific pagination limit (fewer results per class, so 10 pages is plenty)
MAX_PAGES_CLASS = 10
# Max images to fetch as base64 (performance cap)
IMAGE_FETCH_CAP = 60
# Delay between page requests to avoid rate-limiting (seconds)
PAGE_DELAY = 0.45
# Delay between class-specific fetches
CLASS_DELAY = 0.6
# Retry policy for transient failures (timeouts, connection errors, 5xx, 429)
MAX_RETRIES = 3
RETRY_BASE_DELAY = 1.2   # seconds; doubles each retry (exponential backoff)
RETRY_JITTER = 0.35      # +/- random jitter fraction, avoids thundering-herd/bot-pattern retries

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

HEADERS = {
    "User-Agent":      UA,
    "Accept":          "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-IN,en;q=0.9",
    "Accept-Encoding": ACCEPT_ENCODING,
    "Connection":      "keep-alive",
    "Referer":         BASE_URL + "/",
    "sec-ch-ua":       '"Chromium";v="124", "Google Chrome";v="124"',
    "sec-ch-ua-mobile":"?0",
    "sec-ch-ua-platform": '"Windows"',
    "sec-fetch-dest":  "document",
    "sec-fetch-mode":  "navigate",
    "sec-fetch-site":  "same-origin",
    "Upgrade-Insecure-Requests": "1",
    "Cache-Control":   "max-age=0",
}

async def _fetch_image_as_data_url(url: str, client: httpx.AsyncClient) -> Optional[str]:
    """Fetch a remote image and return it as a base64 data URL."""
    if not url:
        return None
    try:
        resp = await client.get(url, timeout=8.0, follow_redirects=True)
        if resp.status_code == 200:
            ct = resp.headers.get("content-type", "image/jpeg").split(";")[0].strip()
            if not ct.startswith("image/"):
                ct = "image/jpeg"
            b64 = base64.b64encode(resp.content).decode()
            return f"data:{ct};base64,{b64}"
    except Exception as e:
        logger.debug("Failed to fetch mark image %s: %s", url, e)
    return None


# Pages that could not be read during one search_trademarks() call. Without this a timeout, block or parse
# error looked exactly like "no trademarks found", and the report then said the name was available.
_FAILED_PAGES: "contextvars.ContextVar[Optional[list]]" = contextvars.ContextVar("qc_failed_pages", default=None)


def _failed(page: int, class_filter: Optional[int], status: Optional[int] = None) -> None:
    bucket = _FAILED_PAGES.get()
    if bucket is not None and not (status == 404 and page > 1):  # a 404 past the last page is just the end
        bucket.append({"page": page, "class": class_filter, "status": status})
    return None


async def _fetch_page(
    client: httpx.AsyncClient,
    query: str,
    page: int,
    timeout: float,
    class_filter: Optional[int] = None,
) -> Optional[Dict]:
    """
    Fetch a single search-result page, with retries on transient failures.

    Returns parse_search_page()'s dict, or None when the page could not be fetched or understood.

    Robustness:
      - Retries timeouts/connection errors/5xx up to MAX_RETRIES times with
        exponential backoff + jitter, instead of giving up on the first blip.
      - HTTP 429 (rate limited) is retried respecting the Retry-After header
        when present, so a burst of class-specific fetches doesn't silently
        return zero results just because QC throttled one request.
      - 4xx errors other than 429 are NOT retried (they won't succeed on
        retry) — we log and return empty so the caller can move on.
    """
    params: list = [("q", query.strip()), ("page", page)]
    if class_filter is not None:
        params.append(("classes[]", class_filter))

    last_exc: Optional[Exception] = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            resp = await client.get(SEARCH_URL, params=params, headers=HEADERS, timeout=timeout)

            if resp.status_code == 429:
                retry_after = resp.headers.get("Retry-After")
                try:
                    wait = float(retry_after) if retry_after else RETRY_BASE_DELAY * (2 ** (attempt - 1))
                except ValueError:
                    wait = RETRY_BASE_DELAY * (2 ** (attempt - 1))
                logger.warning(
                    "QC rate-limited (429) page=%d class=%s query=%r — waiting %.1fs (attempt %d/%d)",
                    page, class_filter, query, wait, attempt, MAX_RETRIES,
                )
                if attempt < MAX_RETRIES:
                    await asyncio.sleep(wait)
                    continue
                return _failed(page, class_filter)

            if resp.status_code >= 500:
                # Server-side error — worth a retry, QC's backend can be flaky.
                logger.warning(
                    "QC server error %d page=%d class=%s query=%r (attempt %d/%d)",
                    resp.status_code, page, class_filter, query, attempt, MAX_RETRIES,
                )
                if attempt < MAX_RETRIES:
                    await _backoff_sleep(attempt)
                    continue
                return _failed(page, class_filter)

            resp.raise_for_status()

        except (httpx.TimeoutException, httpx.ConnectError, httpx.ReadError, httpx.RemoteProtocolError) as e:
            last_exc = e
            logger.warning(
                "QC transient network error page=%d class=%s query=%r: %s (attempt %d/%d)",
                page, class_filter, query, e, attempt, MAX_RETRIES,
            )
            if attempt < MAX_RETRIES:
                await _backoff_sleep(attempt)
                continue
            return _failed(page, class_filter)
        except httpx.HTTPStatusError as e:
            # Non-retryable 4xx (bad request, not found, etc.)
            logger.warning("QC HTTP error page=%d class=%s query=%r: %s", page, class_filter, query, e)
            return _failed(page, class_filter, getattr(e.response, 'status_code', None))
        except Exception as e:
            logger.warning("QC fetch error page=%d class=%s query=%r: %s", page, class_filter, query, e)
            return _failed(page, class_filter)

        # Success
        try:
            found = parse_search_page(resp.text)
        except Exception as e:
            logger.error("QC parse error page=%d class=%s query=%r: %s", page, class_filter, query, e, exc_info=True)
            return _failed(page, class_filter)

        if not found["recognised"] and page == 1:
            logger.error(
                "QC page not understood page=%d class=%s query=%r: %d bytes, encoding=%r, total=%s — "
                "the site layout may have changed", page, class_filter, query, len(resp.content),
                resp.headers.get("content-encoding"), found["total"])
            return _failed(page, class_filter)

        cards = found["cards"]
        if cards:
            logger.info(
                "QC page=%d class=%s: %d results (without status %d, without class %d), total=%s",
                page, class_filter, len(cards), sum(c["status"] == "Unknown" for c in cards),
                sum(c["class"] is None for c in cards), found["total"])
        return found

    # Exhausted retries without a distinguishable branch above (defensive)
    if last_exc:
        logger.error(
            "QC fetch failed after %d attempts page=%d class=%s query=%r: %s",
            MAX_RETRIES, page, class_filter, query, last_exc,
        )
    return _failed(page, class_filter)


async def _backoff_sleep(attempt: int) -> None:
    """Exponential backoff with jitter, capped so retries don't stall for too long."""
    base  = RETRY_BASE_DELAY * (2 ** (attempt - 1))
    jitter = base * RETRY_JITTER * random.uniform(-1, 1)
    await asyncio.sleep(max(0.2, min(base + jitter, 12.0)))


async def _scrape_all_pages(
    client: httpx.AsyncClient,
    query: str,
    timeout: float,
    class_filter: Optional[int] = None,
    max_pages: int = MAX_PAGES,
    seen_ids: Optional[Set[str]] = None,
) -> Tuple[List[Dict], Optional[int], int]:
    """
    Read every result page of one search (all classes, or one class).

    Returns (results not already in seen_ids, total the site reports, how many distinct marks were read).
    """
    if seen_ids is None:
        seen_ids = set()

    all_results: List[Dict] = []
    read: Set[str] = set()
    total: Optional[int] = None
    last_page: Optional[int] = None

    for page_no in range(1, max_pages + 1):
        found = await _fetch_page(client, query, page_no, timeout, class_filter)
        if found is None:
            break
        if page_no == 1:
            total = found["total"]
        last_page = found["last_page"] or last_page

        cards = found["cards"]
        if not cards:
            if page_no > 1 and last_page and page_no <= last_page:  # the site linked this page, so it has marks
                _failed(page_no, class_filter)
            break

        # A class search usually starts with marks the all-class search already has: keep reading its pages.
        fresh = [c for c in cards if c["application_id"] not in read]
        if not fresh:
            break
        read.update(c["application_id"] for c in fresh)
        for card in fresh:
            if card["application_id"] not in seen_ids:
                seen_ids.add(card["application_id"])
                all_results.append(card)

        if (last_page and page_no >= last_page) or (not last_page and total is not None and len(read) >= total):
            break

        # Polite crawl delay with jitter
        await asyncio.sleep(PAGE_DELAY + random.uniform(0, PAGE_DELAY * 0.4))

    return all_results, total, len(read)


async def search_trademarks(
    query: str,
    limit: int = 1000,
    timeout: float = 45.0,
    class_filters: Optional[List[int]] = None,
) -> Dict:
    """
    Scrape ALL trademark search results from QuickCompany for *query*.

    Strategy:
      1. Always fetch the generic (all-class) paginated results to get the full picture.
      2. If class_filters is provided (e.g. [24, 25, 35] for multi-class search),
         ALSO fetch class-specific URLs for each requested class. This guarantees
         that minority-class results (e.g. only 3-5 results in CL24) which appear
         far into the generic paginated results are captured.
      3. Deduplicate by application_id across all fetch rounds.
      4. Fetch mark images for the first IMAGE_FETCH_CAP results (parallel, throttled).

    Args:
        query:        Brand name to search
        limit:        Max total results to collect (default: effectively unlimited)
        timeout:      Per-request HTTP timeout in seconds
        class_filters: Optional list of Nice class ints to run class-specific fetches for.
                       Pass None for a generic search; pass [24, 25, 35] for multi-class.

    Returns:
        {
            "query": str,
            "total_estimated": int,
            "results": List[Dict],   ← all results, all classes, deduplicated
            "source": "quickcompany.in",
            "classes_fetched": List[int],  ← which class-specific fetches were done
        }
    """
    if not query or not query.strip():
        return {
            "query": query, "total_estimated": 0,
            "results": [], "source": "quickcompany.in",
            "classes_fetched": [], "classes_failed": [], "truncated": [],
        }

    failed_pages: List[Dict] = []
    failed_token = _FAILED_PAGES.set(failed_pages)
    all_results:   List[Dict] = []
    seen_ids:      Set[str]   = set()
    total_estimated: Optional[int] = None
    classes_fetched: List[int] = []
    class_reads: List[Dict] = []  # per class asked for: {"class", "total", "read"}

    async with httpx.AsyncClient(
        timeout=timeout,
        follow_redirects=True,
        http2=False,
    ) as client:

        # ── Round 1: Generic all-class pagination ─────────────────────────────
        logger.info("QC scrape [1/2]: generic pages for query=%r", query)
        generic_results, total_est, generic_read = await _scrape_all_pages(
            client, query, timeout,
            class_filter=None,
            max_pages=MAX_PAGES,
            seen_ids=seen_ids,
        )
        all_results.extend(generic_results)
        if total_est:
            total_estimated = total_est

        logger.info(
            "QC scrape [1/2] done: %d results from generic pages (estimated total: %s)",
            len(all_results), total_estimated
        )

        # ── Round 2: Class-specific fetches (if requested) ────────────────────
        # This captures results that were buried in generic pagination or missed
        # because too many other-class results dominated early pages.
        #
        # Each class is isolated in its own try/except: if one class's fetch
        # fails outright (e.g. a bug, an unexpected exception type not already
        # handled inside _fetch_page's own retry logic), the other requested
        # classes still get scraped and returned — a multi-class run for
        # CL16+CL21+CL28 should never come back completely empty just because
        # CL21 hiccupped. classes_failed surfaces what failed.
        classes_failed: List[int] = []
        if class_filters:
            logger.info(
                "QC scrape [2/2]: class-specific pages for classes=%s query=%r",
                class_filters, query
            )
            for cls in class_filters:
                await asyncio.sleep(CLASS_DELAY + random.uniform(0, CLASS_DELAY * 0.3))
                try:
                    class_results, class_total, class_read = await _scrape_all_pages(
                        client, query, timeout,
                        class_filter=cls,
                        max_pages=MAX_PAGES_CLASS,
                        seen_ids=seen_ids,  # shared — deduplicates against generic results
                    )
                except Exception as e:
                    logger.error(
                        "QC class-specific fetch CL%d FAILED for query=%r: %s — "
                        "continuing with remaining classes", cls, query, e
                    )
                    classes_failed.append(cls)
                    continue

                class_reads.append({"class": cls, "total": class_total, "read": class_read})
                new_count = len(class_results)
                if new_count > 0:
                    logger.info(
                        "QC class-specific fetch CL%d: %d NEW results (not in generic)",
                        cls, new_count
                    )
                    all_results.extend(class_results)
                    classes_fetched.append(cls)
                else:
                    logger.info("QC class-specific fetch CL%d: all already captured", cls)
                    classes_fetched.append(cls)

        if len(all_results) > limit:
            all_results = all_results[:limit]

        # ── Fetch mark images as base64 data URLs (parallel, capped) ──────────
        sem = asyncio.Semaphore(6)

        async def _fetch_bounded(r: Dict) -> Dict:
            url = r.get("mark_image_url")
            if not url:
                return r
            async with sem:
                data_url = await _fetch_image_as_data_url(url, client)
            return {**r, "mark_image_data_url": data_url} if data_url else r

        capped = all_results[:IMAGE_FETCH_CAP]
        rest   = all_results[IMAGE_FETCH_CAP:]

        enriched_capped = await asyncio.gather(*[_fetch_bounded(r) for r in capped])
        all_results = list(enriched_capped) + rest

    logger.info(
        "QC search %r: %d total results collected (estimated: %s, classes fetched: %s, classes failed: %s)",
        query, len(all_results), total_estimated, classes_fetched, classes_failed
    )

    _FAILED_PAGES.reset(failed_token)
    # The scopes the verdict rests on: the classes asked for, else the whole register.
    scopes = class_reads if class_filters else [{"class": None, "total": total_estimated, "read": generic_read}]
    truncated = [s for s in scopes if s["total"] and s["total"] > s["read"]]
    return {
        # More marks exist than the site lists for these; the report must not call the name clear.
        "truncated":       truncated,
        "query":           query.strip(),
        # Pages that could not be read; the report must not call the name clear when these exist.
        "failed_pages":    failed_pages,
        "complete":        not failed_pages and not classes_failed,
        "total_estimated": total_estimated or len(all_results),
        "results":         all_results,
        "source":          "quickcompany.in",
        "classes_fetched": classes_fetched,
        # Classes that were requested but whose scrape failed outright after
        # retries — surfaced so the caller/UI can warn the user that a
        # particular class's results may be incomplete, instead of silently
        # returning a partial report that looks complete.
        "classes_failed":  classes_failed,
    }

"""
AI Provider Router
==================

Single point of truth that routes every OCR / vision call to the right
provider (Gemini or Groq). Callers should NEVER call Gemini/Groq HTTP
helpers directly — go through this module.

Selection:
    AI_PROVIDER=gemini  -> Gemini vision (single + multipage)
    AI_PROVIDER=groq    -> Groq vision via groq_batch_processor
    (unset)             -> auto: prefer Gemini if a Gemini key is set (see gemini_reader),
                          else Groq.

Public API:
    get_provider() -> "gemini" | "groq"
    await vision_single(image_b64, mime_type, prompt)          -> str
    await vision_multipage(page_images_b64, prompt)            -> str
    await ocr_pages(page_images_b64, prompt, progress_cb=None) -> str

`ocr_pages` is the entry point for scanned-PDF / multi-image OCR. When the
selected provider is Groq it automatically uses the batch processor to
respect Groq's 3-images-per-request limit, retry, split and merge in order.

No business logic, parser, GST, ledger, accounting or API contract is
touched by this module.
"""

from __future__ import annotations

import os
import logging
from typing import Callable, List, Optional, Tuple

from fastapi import HTTPException

from backend.ai import groq_batch_processor as _groq
from backend.gemini_reader import gemini_key, read_images

logger = logging.getLogger("ai_provider")


# ─── Provider resolution ──────────────────────────────────────────────────────
def get_provider() -> str:
    p = (os.environ.get("AI_PROVIDER") or "").strip().lower()
    if p in ("gemini", "google", "google-ai"):
        return "gemini"
    if p == "groq":
        return "groq"
    if gemini_key():
        return "gemini"
    return "groq"


# ─── Gemini vision ────────────────────────────────────────────────────────────
async def _gemini_vision_single(image_b64: str, mime_type: str, prompt: str) -> str:
    return await read_images([(image_b64, mime_type)], prompt)


async def _gemini_vision_multipage(page_images_b64: List[Tuple[str, str]],
                                   prompt: str) -> str:
    return await read_images(page_images_b64, prompt)


# ─── Public provider-agnostic API ─────────────────────────────────────────────
# Status codes on which we fall back from Gemini to Groq (transient / provider-side failures).
_FALLBACK_STATUS = {400, 402, 408, 413, 422, 429, 500, 502, 503, 504}


def _should_fallback(err: Exception) -> bool:
    """Fallback for any HTTP error worth retrying, or any non-HTTP transport error."""
    # Groq stands in only when someone has named a vision model for it: its old default is gone
    if not (os.environ.get("GROQ_API_KEY") and os.environ.get("GROQ_VISION_MODEL")):
        return False
    if isinstance(err, HTTPException):
        return err.status_code in _FALLBACK_STATUS
    # httpx.TimeoutException / TransportError / any other unexpected exception
    return True


async def vision_single(image_b64: str, mime_type: str, prompt: str) -> str:
    """OCR a single image with the configured provider, with cross-provider fallback."""
    provider = get_provider()
    if provider == "gemini":
        try:
            return await _gemini_vision_single(image_b64, mime_type, prompt)
        except Exception as e:
            if _should_fallback(e):
                logger.warning(f"[ai_provider] Gemini single failed ({e!r}), falling back to Groq.")
                return await _groq.groq_vision_single(image_b64, mime_type, prompt)
            raise
    return await _groq.groq_vision_single(image_b64, mime_type, prompt)


async def vision_multipage(page_images_b64: List[Tuple[str, str]], prompt: str) -> str:
    """
    Multi-page vision call. For Gemini this is a single request (no page cap).
    For Groq this is delegated to the batch processor so callers do not need
    to know about the 3-image limit.
    """
    provider = get_provider()
    if provider == "gemini":
        try:
            return await _gemini_vision_multipage(page_images_b64, prompt)
        except Exception as e:
            if _should_fallback(e):
                logger.warning(f"[ai_provider] Gemini multipage failed ({e!r}), "
                               f"falling back to Groq batch processor.")
                return await _groq.groq_batched_ocr(page_images_b64, prompt)
            raise
    return await _groq.groq_batched_ocr(page_images_b64, prompt)


async def ocr_pages(page_images_b64: List[Tuple[str, str]],
                    prompt: str,
                    progress_cb: Optional[Callable[[int, int], None]] = None
                    ) -> str:
    """
    Preferred entry point for scanned-PDF / multi-page OCR.
    Always merges results in original page order.
    """
    provider = get_provider()
    logger.info(f"[ai_provider] ocr_pages: provider={provider} pages={len(page_images_b64)}")
    if provider == "gemini":
        try:
            return await _gemini_vision_multipage(page_images_b64, prompt)
        except Exception as e:
            if _should_fallback(e):
                logger.warning(f"[ai_provider] Gemini ocr_pages failed ({e!r}), "
                               f"falling back to Groq batch processor.")
                return await _groq.groq_batched_ocr(page_images_b64, prompt, progress_cb)
            raise
    return await _groq.groq_batched_ocr(page_images_b64, prompt, progress_cb)

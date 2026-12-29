"""Remembers which models answered and which ones just failed, so the next question goes to the one that works first.

- A model that answers is tried first for the next few hours (fastest recent answer first).
- A model that hangs, is retired (404) or is out of quota is moved to the back of the line for a while instead of being
  retried on every question. Timeouts and retired models are model-wide; quota problems only count for that account.
It lives in memory per server process: after a restart everything starts fresh.
"""
from __future__ import annotations

import time
from typing import Any, Dict, List, Tuple

_RECENT_OK_SECONDS = 6 * 3600
_OK: Dict[Tuple[str, str], Tuple[float, int]] = {}      # (provider, model) -> (when, latency_ms)
_BAD: Dict[Tuple[str, ...], float] = {}                  # key -> until

_MODEL_WIDE = {"TIMEOUT": 600, "MODEL_NOT_FOUND": 3600, "MODEL_UNAVAILABLE": 3600, "NOT_FOUND": 3600, "STREAMING_ERROR": 120}
_ACCOUNT_ONLY = {"RATE_LIMITED": 120, "QUOTA_EXHAUSTED": 300, "TOKEN_EXHAUSTED": 300, "CAPACITY_EXHAUSTED": 120}


def _model_key(provider: str, model: str) -> Tuple[str, ...]:
    return ("m", str(provider), str(model))


def _account_key(account_id: str, model: str) -> Tuple[str, ...]:
    return ("a", str(account_id), str(model))


def model_gone(message: str) -> bool:
    """The provider says this model cannot be used any more (retired, unknown, or closed to this key)."""
    text = (message or "").lower()
    if "model" not in text:
        return False
    return any(x in text for x in ("no longer available", "not found", "not_found", "does not exist", "decommissioned",
                                   "deprecated and", "has been retired", "not supported for generatecontent"))


def mark_ok(provider: str, model: str, latency_ms: int = 0, now: float | None = None) -> None:
    t = time.time() if now is None else now
    _OK[(str(provider), str(model))] = (t, int(latency_ms or 0))
    _BAD.pop(_model_key(provider, model), None)


def mark_failed(provider: str, account_id: str, model: str, kind: str, message: str = "", now: float | None = None) -> None:
    t = time.time() if now is None else now
    k = str(kind or "").upper()
    text = (message or "").lower()
    if k in _MODEL_WIDE or "404" in text or "no longer available" in text or "not found" in text:
        _BAD[_model_key(provider, model)] = t + _MODEL_WIDE.get(k, 3600)
    elif k in _ACCOUNT_ONLY:
        _BAD[_account_key(account_id, model)] = t + _ACCOUNT_ONLY[k]


def is_bad(provider: str, account_id: str, model: str, now: float | None = None) -> bool:
    t = time.time() if now is None else now
    return _BAD.get(_model_key(provider, model), 0) > t or _BAD.get(_account_key(account_id, model), 0) > t


def order(candidates: List[Tuple[Dict[str, Any], Any]], now: float | None = None) -> List[Tuple[Dict[str, Any], Any]]:
    """Healthy models that answered recently first (quickest first), then everything else as before, failing models last."""
    t = time.time() if now is None else now
    indexed = list(enumerate(candidates))

    def key(item):
        i, (account, model_cap) = item
        provider, mid = str(account.get("provider")), str(model_cap.id)
        if is_bad(provider, str(account.get("id")), mid, t):
            return (2, 0, i)
        ok = _OK.get((provider, mid))
        if ok and t - ok[0] < _RECENT_OK_SECONDS:
            return (0, ok[1], i)
        return (1, 0, i)
    return [c for _i, c in sorted(indexed, key=key)]


def reset() -> None:
    _OK.clear()
    _BAD.clear()

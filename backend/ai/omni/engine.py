"""
AIWeave Omni Execution & Fallback Engine
Coordinates candidate attempts, adapter execution, fallback logic, streaming, and telemetry tracking.
"""
from __future__ import annotations
import logging
import time
import uuid
from typing import Any, AsyncIterator, Callable, Dict, List, Optional
from backend.ai.omni.models import (
    OmniRequest, OmniResponse, OmniStreamChunk, FallbackAttempt, TokenUsage
)
from backend.ai.omni.adapters.base import ProviderError
from backend.ai.omni.adapters.registry import ADAPTER_REGISTRY
from backend.ai.omni.selector import CANDIDATE_SELECTOR
from backend.ai.omni.accounts import ACCOUNT_HEALTH_MANAGER
from backend.ai.omni import health

logger = logging.getLogger("aiweave.fallback_engine")


def estimate_tokens(text: str) -> int:
    """Rough token estimate (about four characters per token) for providers that
    do not report usage while streaming."""
    return max(0, (len(text or "") + 3) // 4)


def estimate_input_tokens(req: OmniRequest) -> int:
    parts: List[str] = [req.prompt or "", req.document_context or "", req.user_preferences.system_instruction or ""]
    for m in req.messages or []:
        parts.append(str(m.get("content", "") if isinstance(m, dict) else getattr(m, "content", "")))
    return estimate_tokens("\n".join(parts))


# A failure of one of these kinds is a property of the whole credential (rejected key, key out of quota), not of a
# single model. Trying the account's other models would only repeat the same failure and use up the attempt budget
# before any other provider is reached, so the account is skipped for the rest of the request.
ACCOUNT_WIDE_FAILURES = {"AUTH_REQUIRED", "QUOTA_EXHAUSTED", "TOKEN_EXHAUSTED", "CAPACITY_EXHAUSTED"}

_KIND_HINT = {
    "AUTH_REQUIRED": "the key was rejected",
    "QUOTA_EXHAUSTED": "the quota is used up",
    "TOKEN_EXHAUSTED": "the token allowance is used up",
    "CAPACITY_EXHAUSTED": "the request was too large",
    "RATE_LIMITED": "rate limited",
    "PROVIDER_UNAVAILABLE": "the provider is down",
    "RETRYABLE_ACCOUNT_FAILURE": "temporary provider error",
}


def summarize_trail(trail) -> str:
    """One short, secret-free line per provider: 'Gemini: the key was rejected (10 tries); Groq: rate limited'."""
    seen: Dict[str, Dict[str, Any]] = {}
    for t in trail:
        row = seen.setdefault(t.provider or "?", {"kind": t.status, "n": 0})
        row["n"] += 1
        row["kind"] = t.status
    parts = []
    for prov, row in seen.items():
        why = _KIND_HINT.get(row["kind"], str(row["kind"]).lower().replace("_", " "))
        parts.append(f"{prov}: {why}" + (f" ({row['n']} tries)" if row["n"] > 1 else ""))
    return "; ".join(parts)


class FallbackEngine:
    MAX_TOTAL_ATTEMPTS = 12

    def __init__(
        self,
        decrypt_fn: Callable[[str], str],
        touch_account_fn: Callable[..., Any],
        record_execution_fn: Callable[..., Any]
    ):
        self.decrypt_fn = decrypt_fn
        self.touch_account_fn = touch_account_fn
        self.record_execution_fn = record_execution_fn

    @staticmethod
    def _attempt_timeout(req: OmniRequest, routing_config: Dict[str, Any]) -> float:
        """Seconds to wait on one try. Ordinary chats give up on a silent model after 20 s so the next one can answer;
        long documents keep the configured allowance."""
        configured = float(routing_config.get("timeoutMs", 60000)) / 1000.0
        long_job = bool(req.document_context or req.files) or len(req.prompt or "") > 6000
        return configured if long_job else min(configured, 20.0)

    async def execute_request(
        self,
        req: OmniRequest,
        accounts: List[Dict[str, Any]],
        discovered_models: List[Dict[str, Any]],
        routing_config: Dict[str, Any],
        user: Any = None,
        scope_info: Dict[str, Any] = None
    ) -> OmniResponse:
        candidates = health.order(CANDIDATE_SELECTOR.build_candidate_list(
            req, accounts, discovered_models, routing_config
        ))

        if not candidates:
            raise ProviderError(
                "PROVIDER_UNAVAILABLE",
                "No healthy AI providers or compatible models are currently available.",
                status_code=503
            )

        trail: List[FallbackAttempt] = []
        max_attempts = min(self.MAX_TOTAL_ATTEMPTS, int(routing_config.get("maxTotalAttempts", 12)))
        timeout = self._attempt_timeout(req, routing_config)

        attempts = 0
        started = time.perf_counter()

        dead_accounts: set = set()
        for account, model_cap in candidates:
            if attempts >= max_attempts:
                break
            if account.get("id") in dead_accounts:
                continue
            attempts += 1
            pid = account.get("provider")
            adapter = ADAPTER_REGISTRY.get_adapter(pid)
            if not adapter:
                trail.append(FallbackAttempt(
                    attempt=attempts,
                    provider=pid,
                    account_id=account.get("id"),
                    account_name=account.get("name"),
                    model=model_cap.id,
                    status="NO_ADAPTER",
                    reason=f"No provider adapter registered for {pid}."
                ))
                continue

            key = self.decrypt_fn(account.get("credential_encrypted", ""))
            attempt_start = time.perf_counter()

            # Mock simulation flag for testing
            if req.mock_simulate_exhaustion and attempts == 1:
                e = ProviderError("QUOTA_EXHAUSTED", "Simulated quota exhaustion for fallback verification.", 429)
                latency = int((time.perf_counter() - attempt_start) * 1000)
                await self.touch_account_fn(account, False, e.kind, latency=latency, error=e.message)
                trail.append(FallbackAttempt(
                    attempt=attempts,
                    provider=pid,
                    account_id=account.get("id"),
                    account_name=account.get("name"),
                    model=model_cap.id,
                    status=e.kind,
                    reason=e.message,
                    latency_ms=latency
                ))
                continue

            try:
                adapter.validate_request(req, model_cap.id)
                response = await adapter.send_request(
                    account, key, model_cap.id, req, timeout=timeout
                )
                latency = int((time.perf_counter() - attempt_start) * 1000)
                response.latency_ms = latency
                response.fallback_trail = trail
                response.model_name = model_cap.name

                health.mark_ok(pid, model_cap.id, latency)
                await self.touch_account_fn(
                    account, True, latency=latency,
                    inp=response.usage.input_tokens,
                    out=response.usage.output_tokens
                )

                if self.record_execution_fn:
                    await self.record_execution_fn(
                        response, req, account, model_cap, trail, user, scope_info
                    )

                return response

            except ProviderError as pe:
                latency = int((time.perf_counter() - attempt_start) * 1000)
                gone = {"model": model_cap.id} if health.model_gone(pe.message) else {}
                await self.touch_account_fn(account, False, pe.kind, latency=latency, error=pe.message, **gone)
                health.mark_failed(pid, str(account.get("id")), model_cap.id, pe.kind, pe.message)
                logger.warning("AIWeave provider attempt failed: provider=%s, model=%s, kind=%s", pid, model_cap.id, pe.kind)
                if pe.kind in ACCOUNT_WIDE_FAILURES:
                    dead_accounts.add(account.get("id"))
                trail.append(FallbackAttempt(
                    attempt=attempts,
                    provider=pid,
                    account_id=account.get("id"),
                    account_name=account.get("name"),
                    model=model_cap.id,
                    status=pe.kind,
                    reason=pe.message[:250],
                    latency_ms=latency
                ))

            except Exception as ex:
                latency = int((time.perf_counter() - attempt_start) * 1000)
                await self.touch_account_fn(account, False, "UNEXPECTED_ERROR", latency=latency, error=str(ex))
                trail.append(FallbackAttempt(
                    attempt=attempts,
                    provider=pid,
                    account_id=account.get("id"),
                    account_name=account.get("name"),
                    model=model_cap.id,
                    status="UNEXPECTED_ERROR",
                    reason=str(ex)[:250],
                    latency_ms=latency
                ))

        summary = " -> ".join(f"{t.provider}:{t.model}:{t.status}" for t in trail)
        raise ProviderError(
            "ALL_PROVIDERS_EXHAUSTED",
            f"No AI provider could answer ({summarize_trail(trail)}). Trail: {summary}",
            status_code=503
        )

    async def stream_request(
        self,
        req: OmniRequest,
        accounts: List[Dict[str, Any]],
        discovered_models: List[Dict[str, Any]],
        routing_config: Dict[str, Any],
        user: Any = None,
        scope_info: Dict[str, Any] = None
    ) -> AsyncIterator[OmniStreamChunk]:
        candidates = health.order(CANDIDATE_SELECTOR.build_candidate_list(
            req, accounts, discovered_models, routing_config
        ))

        if not candidates:
            yield OmniStreamChunk(
                id=f"err-{uuid.uuid4().hex[:12]}",
                event="error",
                error={"code": "PROVIDER_UNAVAILABLE", "message": "No healthy AI providers available."}
            )
            return

        timeout = self._attempt_timeout(req, routing_config)
        max_attempts = min(self.MAX_TOTAL_ATTEMPTS, int(routing_config.get("maxTotalAttempts", 12)))
        attempts = 0
        trail: List[FallbackAttempt] = []

        dead_accounts: set = set()
        for account, model_cap in candidates:
            if attempts >= max_attempts:
                break
            if account.get("id") in dead_accounts:
                continue
            attempts += 1
            pid = account.get("provider")
            adapter = ADAPTER_REGISTRY.get_adapter(pid)
            if not adapter:
                continue

            key = self.decrypt_fn(account.get("credential_encrypted", ""))
            attempt_start = time.perf_counter()
            received_chunks = False
            total_text = ""
            total_reasoning = ""
            finish_reason = "stop"
            usage_reported: Optional[TokenUsage] = None

            try:
                adapter.validate_request(req, model_cap.id)
                async for chunk in adapter.stream_response(account, key, model_cap.id, req, timeout=timeout):
                    received_chunks = True
                    if chunk.delta:
                        total_text += chunk.delta
                    if chunk.reasoning_delta:
                        total_reasoning += chunk.reasoning_delta
                    if chunk.event == "finish":
                        finish_reason = chunk.finish_reason or finish_reason
                        if chunk.usage:
                            usage_reported = chunk.usage
                    yield chunk

                # Successful stream completion: account for it exactly like a
                # non-streaming run, so streamed answers show up in executions,
                # statistics and the saved conversation.
                latency = int((time.perf_counter() - attempt_start) * 1000)
                if usage_reported and (usage_reported.input_tokens or usage_reported.output_tokens):
                    usage = usage_reported
                else:
                    inp = estimate_input_tokens(req)
                    out = estimate_tokens(total_text)
                    usage = TokenUsage(input_tokens=inp, output_tokens=out, total_tokens=inp + out, provider_reported=False)
                health.mark_ok(pid, model_cap.id, latency)
                await self.touch_account_fn(
                    account, True, latency=latency,
                    inp=usage.input_tokens, out=usage.output_tokens
                )
                response = OmniResponse(
                    content=total_text,
                    reasoning_content=total_reasoning or None,
                    model=model_cap.id,
                    model_name=model_cap.name,
                    provider=pid,
                    account_id=account.get("id"),
                    account_name=account.get("name"),
                    finish_reason=finish_reason,
                    usage=usage,
                    fallback_trail=trail,
                    latency_ms=latency,
                )
                execution_id = None
                if self.record_execution_fn:
                    try:
                        execution_id = await self.record_execution_fn(
                            response, req, account, model_cap, trail, user, scope_info
                        )
                    except Exception:
                        logger.exception("AIWeave could not record a completed stream")
                yield OmniStreamChunk(
                    id=f"done-{uuid.uuid4().hex[:12]}",
                    event="done",
                    model=model_cap.id,
                    provider=pid,
                    finish_reason=finish_reason,
                    usage=usage,
                    metadata={
                        "execution_id": execution_id,
                        "model_name": model_cap.name,
                        "account_name": account.get("name"),
                        "latency_ms": latency,
                        "fallback_trail": [t.model_dump() for t in trail],
                    },
                )
                return

            except Exception as ex:
                latency = int((time.perf_counter() - attempt_start) * 1000)
                pe_kind = getattr(ex, "kind", "STREAMING_ERROR")
                msg = getattr(ex, "message", str(ex))
                gone = {"model": model_cap.id} if health.model_gone(msg) else {}
                await self.touch_account_fn(account, False, pe_kind, latency=latency, error=msg, **gone)
                health.mark_failed(pid, str(account.get("id")), model_cap.id, pe_kind, msg)
                if pe_kind in ACCOUNT_WIDE_FAILURES:
                    dead_accounts.add(account.get("id"))

                trail.append(FallbackAttempt(
                    attempt=attempts,
                    provider=pid,
                    account_id=account.get("id"),
                    account_name=account.get("name"),
                    model=model_cap.id,
                    status=pe_kind,
                    reason=msg[:250],
                    latency_ms=latency
                ))

                if received_chunks:
                    # Chunks were already flushed to client; cannot cleanly restart stream from another provider
                    yield OmniStreamChunk(
                        id=f"err-{uuid.uuid4().hex[:12]}",
                        event="error",
                        error={"code": pe_kind, "message": f"Stream interrupted: {msg}"}
                    )
                    return

                # Send fallback notification chunk so client UI knows automatic fallback is underway
                yield OmniStreamChunk(
                    id=f"fallback-{uuid.uuid4().hex[:12]}",
                    event="fallback",
                    metadata={
                        "from_provider": pid,
                        "from_model": model_cap.id,
                        "reason": msg[:150],
                        "kind": pe_kind,
                        "attempt": attempts
                    }
                )

        # If we exhausted all candidates
        yield OmniStreamChunk(
            id=f"err-{uuid.uuid4().hex[:12]}",
            event="error",
            error={"code": "ALL_PROVIDERS_EXHAUSTED", "message": f"No AI provider could answer ({summarize_trail(trail)})." if trail else "All fallback candidates exhausted."}
        )

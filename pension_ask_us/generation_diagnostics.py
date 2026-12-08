"""Bounded, content-free diagnostics shared by API and generation paths."""
from typing import Literal

FallbackReason = Literal[
    "model_busy", "model_unreachable", "model_not_found", "model_timeout",
    "provider_error", "empty_response", "incomplete_response", "invalid_response",
    "unsupported_number", "unsupported_date", "scope_rejected", "missing_table", "internal_error",
]

class GenerationRejected(ValueError):
    def __init__(self, reason: FallbackReason, kind: str | None = None, finish_reason=None):
        super().__init__(reason)  # Never retain user/model text or numeric values.
        self.reason = reason
        self.kind = kind
        self.finish_reason = finish_reason


def failure_reason(exc, provider: str) -> FallbackReason:
    import httpx
    if isinstance(exc, GenerationRejected): return exc.reason
    if isinstance(exc, httpx.TimeoutException) or type(exc).__name__ == "APITimeoutError":
        return "model_timeout"
    if isinstance(exc, httpx.ConnectError) or type(exc).__name__ == "APIConnectionError":
        return "model_unreachable"
    status = getattr(exc, "status_code", None)
    if isinstance(exc, httpx.HTTPStatusError): status = exc.response.status_code
    if status is not None:
        return "model_not_found" if provider == "ollama" and status == 404 else "provider_error"
    if isinstance(exc, (ValueError, TypeError, AttributeError, IndexError, KeyError)):
        return "invalid_response"
    return "internal_error"


def record_fallback(provider: str, reason: FallbackReason, exc=None, duration_seconds=None):
    import json
    import logging
    from .observability import FALLBACKS, FALLBACK_REASONS, request_id
    FALLBACKS.inc()
    FALLBACK_REASONS.labels(provider, reason).inc()
    event = {"event": "generation_fallback", "provider": provider, "reason": reason,
             "request_id": request_id.get()}
    if exc is not None:
        event["error_type"] = type(exc).__name__
        if getattr(exc, "kind", None) in {"number", "percentage", "GBP", "date", "invalid_date", "invalid_number", "months", "years", "weeks", "days"}:
            event["validation_kind"] = exc.kind
        finish = getattr(exc, "finish_reason", None)
        if finish is not None:
            event["finish_reason"] = finish if isinstance(finish, str) and finish in {"stop", "length", "content_filter", "tool_calls", "max_tokens"} else "other"
    if duration_seconds is not None:
        event["duration_seconds"] = round(duration_seconds, 4)
    logging.getLogger("pension_ask_us.generation.generator").warning(json.dumps(event))

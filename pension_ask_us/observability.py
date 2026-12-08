import json
import logging
from contextvars import ContextVar
from time import perf_counter
from uuid import uuid4

from prometheus_client import Counter, Histogram, Gauge
from starlette.middleware.base import BaseHTTPMiddleware

request_id = ContextVar("request_id", default="")
INDEXED_CHUNKS = Gauge("pension_indexed_chunks", "Chunks in the currently published local index")
INGESTION = Gauge("pension_ingestion_pages", "Pages by status in the most recent ingestion attempt", ["status"])
REQUESTS = Counter("pension_http_requests_total", "Completed requests", ["route", "method", "status"])
LATENCY = Histogram("pension_http_duration_seconds", "HTTP latency", ["route", "method"], buckets=(0.05,0.1,0.25,0.5,1,2,5,10,20,30,60,90,120))
STAGES = Histogram("pension_rag_stage_duration_seconds", "RAG stage latency", ["stage"], buckets=(0.01,0.05,0.1,0.5,1,2,5,10,20,30,60,90,120))
RESULTS = Histogram("pension_retrieved_chunks", "Chunks above the relevance threshold", buckets=(0, 1, 2, 4, 8, 20))
FALLBACKS = Counter("pension_generation_fallback_total", "Provider generation failures")
FALLBACK_REASONS = Counter("pension_generation_fallback_reason_total", "Generation fallbacks by provider and reason", ["provider", "reason"])
TOKENS = Counter("pension_generation_tokens_total", "Provider token usage", ["kind"])
logger = logging.getLogger("pension.telemetry")
if not logger.handlers:
    logger.addHandler(logging.StreamHandler())
logger.setLevel(logging.INFO)
logger.propagate = False

class RequestTelemetry(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        identifier = uuid4().hex  # Do not trust client-supplied identifiers.
        token = request_id.set(identifier)
        started = perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers["X-Request-ID"] = identifier
            return response
        finally:
            route = getattr(request.scope.get("route"), "path", "unmatched")
            method = request.method if request.method in {"GET", "POST", "OPTIONS", "HEAD"} else "OTHER"
            duration = perf_counter() - started
            REQUESTS.labels(route, method, str(status)).inc()
            LATENCY.labels(route, method).observe(duration)
            logger.info(json.dumps({"event": "http_request", "request_id": identifier,
                "route": route, "method": method, "status": status, "duration_seconds": round(duration, 4)}))
            request_id.reset(token)

"""FastAPI application: thin transport layer over the service layer."""
from __future__ import annotations

import logging
import json
import secrets

from fastapi import Header, HTTPException
from fastapi.responses import Response, JSONResponse
from prometheus_client import generate_latest, CONTENT_TYPE_LATEST
from ..observability import RequestTelemetry

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from ..schemas import (
    AskRequest,
    AskResponse,
    IngestRequest,
    IngestResponse,
    ShareRequest,
    ShareResponse,
)
from ..services import AskService, IngestService, ShareService
from ..vector_store.store import VectorStore
from . import dependencies as deps
from .exception_handlers import register_exception_handlers

logger = logging.getLogger(__name__)


def create_app() -> FastAPI:
    app = FastAPI(
        title="Pension Ask Us",
        description="AI-powered NHS pension knowledge search (RAG demo)",
        version="0.1.0",
    )
    app.add_middleware(RequestTelemetry)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=deps._settings().cors_origins,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "X-Admin-Key"],
        expose_headers=["X-Request-ID"],
    )
    register_exception_handlers(app)

    def require_admin(x_admin_key: str | None = Header(default=None)) -> None:
        expected = deps._settings().admin_api_key
        if not expected:
            raise HTTPException(status_code=503, detail="Administrative API is disabled.")
        if not x_admin_key or not secrets.compare_digest(x_admin_key, expected):
            raise HTTPException(status_code=401, detail="Invalid administrative credentials.")

    @app.get("/live")
    def live():
        return {"status": "ok"}

    @app.get("/ready")
    def ready(vector_store: VectorStore = Depends(deps.get_vector_store)):
        count = vector_store.count()
        return JSONResponse(status_code=200 if count else 503,
            content={"status": "ready" if count else "not_ready", "indexed_chunks": count})

    @app.get("/coverage", dependencies=[Depends(require_admin)])
    def coverage():
        path = deps._settings().chroma_persist_dir.parent / "ingestion-report.json"
        if not path.exists():
            raise HTTPException(status_code=404, detail="No ingestion report is available.")
        report = json.loads(path.read_text())
        from ..observability import INGESTION
        for status in ("indexed", "failed", "skipped"):
            INGESTION.labels(status).set(sum(p["status"] == status for p in report.get("pages", [])))
        return report

    @app.get("/metrics", dependencies=[Depends(require_admin)])
    def metrics(vector_store: VectorStore = Depends(deps.get_vector_store)):
        path = deps._settings().chroma_persist_dir.parent / "ingestion-report.json"
        if path.exists():
            coverage()
        from ..observability import INDEXED_CHUNKS
        INDEXED_CHUNKS.set(vector_store.count())
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    @app.get("/health")
    def health(
        vector_store: VectorStore = Depends(deps.get_vector_store),
    ) -> dict:
        return {"status": "ok", "indexed_chunks": vector_store.count()}

    @app.post("/ask", response_model=AskResponse)
    def ask(
        payload: AskRequest,
        service: AskService = Depends(deps.get_ask_service),
    ) -> AskResponse:
        return service.ask(payload.question, top_k=payload.top_k)

    @app.post("/ingest", response_model=IngestResponse, dependencies=[Depends(require_admin)])
    def ingest(
        payload: IngestRequest | None = None,
        service: IngestService = Depends(deps.get_ingest_service),
    ) -> IngestResponse:
        urls = payload.urls if payload else None
        return service.ingest(urls=urls)

    @app.post("/share", response_model=ShareResponse, dependencies=[Depends(require_admin)])
    def share(
        payload: ShareRequest,
        service: ShareService = Depends(deps.get_share_service),
    ) -> ShareResponse:
        return service.share(payload)

    return app


app = create_app()

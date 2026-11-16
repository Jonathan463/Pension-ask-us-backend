from types import SimpleNamespace
from unittest.mock import Mock
import pytest
import httpx
from fastapi.testclient import TestClient
from pension_ask_us.config import Settings
from pension_ask_us.api import dependencies as deps
from pension_ask_us.api.app import create_app
from pension_ask_us.exceptions import ArticleFetchError, IngestionFailedError
from pension_ask_us.ingestion.fetcher import HttpArticleFetcher
from pension_ask_us.ingestion.pipeline import IngestionPipeline
from pension_ask_us.retrieval.service import RetrievalService

@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(deps, "_settings", lambda: Settings(_env_file=None, admin_api_key="x" * 32))
    app = create_app()
    app.dependency_overrides[deps.get_vector_store] = lambda: SimpleNamespace(count=lambda: 0)
    app.dependency_overrides[deps.get_ingest_service] = lambda: Mock()
    app.dependency_overrides[deps.get_share_service] = lambda: Mock()
    with TestClient(app) as client: yield client

@pytest.mark.parametrize("path", ["/ingest", "/share", "/metrics", "/coverage"])
def test_admin_routes_reject_anonymous(client, path):
    response = client.get(path) if path in ("/metrics", "/coverage") else client.post(path, json={})
    assert response.status_code == 401

def test_probes_and_metrics(client):
    assert client.get("/live").status_code == 200
    assert client.get("/ready").status_code == 503
    response = client.get("/metrics", headers={"X-Admin-Key": "x" * 32})
    assert response.status_code == 200
    assert "pension_http_requests_total" in response.text
    assert len(response.headers["x-request-id"]) == 32

@pytest.mark.parametrize("url", ["http://127.0.0.1", "https://evil.test", "https://faq.nhsbsa.nhs.uk.evil.test", "https://u:p@faq.nhsbsa.nhs.uk", "https://faq.nhsbsa.nhs.uk:444/x"])
def test_fetcher_blocks_untrusted_urls(url):
    fetcher = HttpArticleFetcher()
    try:
        with pytest.raises(ArticleFetchError): fetcher.fetch(url)
    finally: fetcher.close()

def test_redirect_does_not_follow_private_target():
    fetcher = HttpArticleFetcher()
    fetcher._client.close()
    fetcher._client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(302, headers={"location": "http://127.0.0.1"})))
    try:
        with pytest.raises(ArticleFetchError): fetcher.fetch("https://faq.nhsbsa.nhs.uk/test")
    finally: fetcher.close()

def test_failed_fetch_never_touches_existing_store():
    store = Mock()
    fetcher = Mock()
    fetcher.fetch.side_effect = ArticleFetchError("failed")
    pipeline = IngestionPipeline(Mock(urls=lambda: ["https://faq.nhsbsa.nhs.uk/knowledgebase/article/test"]), fetcher, Mock(), Mock(), Mock(), store)
    with pytest.raises(IngestionFailedError): pipeline.run()
    store.reset.assert_not_called()
    store.replace.assert_not_called()

def test_embedding_failure_never_publishes():
    store, embedder = Mock(), Mock()
    embedder.embed.side_effect = RuntimeError("embedding failed")
    pipeline = IngestionPipeline(Mock(urls=lambda: ["https://faq.nhsbsa.nhs.uk/knowledgebase/article/test"]), Mock(fetch=lambda u: "html"),
        Mock(clean=lambda u,h: SimpleNamespace(title="title")), Mock(chunk=lambda a: [SimpleNamespace(text="text", title="title", section="section")]), embedder, store)
    with pytest.raises(RuntimeError): pipeline.run()
    store.reset.assert_not_called()
    store.replace.assert_not_called()

def test_low_similarity_is_filtered():
    store = Mock(query=lambda vector, top_k: [SimpleNamespace(score=0.1), SimpleNamespace(score=0.8)])
    service = RetrievalService(Mock(embed_one=lambda q: [1]), store, min_similarity=0.3)
    assert [r.score for r in service.retrieve("query")] == [0.8]

def test_settings_reject_bad_chunking():
    with pytest.raises(ValueError): Settings(_env_file=None, chunk_size=100, chunk_overlap=100)

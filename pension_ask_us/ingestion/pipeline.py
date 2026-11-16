"""Bounded source discovery, structured extraction and staged index publication."""
from __future__ import annotations
import json
import logging
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit
from ..exceptions import ArticleFetchError, IngestionFailedError
from ..observability import INGESTION
from .cleaner import canonical_url

logger = logging.getLogger(__name__)

@dataclass
class IngestionResult:
    articles_ingested: int
    chunks_indexed: int
    coverage: dict = field(default_factory=dict)

class IngestionPipeline:
    def __init__(self, source, fetcher, cleaner, chunker, embedder, vector_store,
                 max_depth=0, max_pages=100, delay_seconds=0,
                 allowed_hosts=None, report_path: Path | None = None):
        self._source, self._fetcher, self._cleaner = source, fetcher, cleaner
        self._chunker, self._embedder, self._vector_store = chunker, embedder, vector_store
        self._max_depth, self._max_pages, self._delay = max_depth, max_pages, delay_seconds
        self._hosts = set(allowed_hosts or ["faq.nhsbsa.nhs.uk", "www.nhsbsa.nhs.uk"])
        self._report_path = report_path
        self.coverage = {}

    def _policy(self, url):
        p = urlsplit(url)
        if p.hostname not in self._hosts or p.query:
            return "outside_scope"
        if p.path.lower().endswith((".pdf", ".doc", ".docx", ".xls", ".xlsx")):
            return "unsupported_document_type"
        if not p.path.lower().startswith(("/knowledgebase/article/", "/member-hub/", "/employer-hub/", "/nhs-pensions", "/current-processing-times")):
            return "outside_pension_paths"
        return None

    def _record(self, url, status, parent=None, reason=None):
        self.coverage["pages"].append({"url": url, "status": status, "parent_url": parent, "reason": reason})

    def _save_report(self):
        events = self.coverage.get("pages", [])
        priority = {"skipped": 0, "failed": 1, "indexed": 2}
        unique = {}
        if "links" not in self.coverage:
            self.coverage["links"] = [{"parent_url": p["parent_url"], "target_url": p["url"]}
                                      for p in events if p.get("parent_url")]
        for page in events:
            if page.get("reason") == "depth_limit":
                page["reason"] = self._policy(page["url"]) or "depth_limit"
            previous = unique.get(page["url"])
            if previous is None or priority[page["status"]] > priority[previous["status"]]:
                unique[page["url"]] = page
        self.coverage["pages"] = list(unique.values())
        self.coverage["discovered_urls"] = len(unique)
        for status in ("indexed", "failed", "skipped"):
            INGESTION.labels(status).set(sum(p["status"] == status for p in self.coverage.get("pages", [])))
        if self._report_path:
            self._report_path.parent.mkdir(parents=True, exist_ok=True)
            self._report_path.write_text(json.dumps(self.coverage, indent=2))

    def run(self, *, reset=True):
        self.coverage = {"published": False, "pages": [], "indexed_pages": 0, "indexed_chunks": 0}
        try:
            return self._run(reset=reset)
        finally:
            self._save_report()
            close = getattr(self._fetcher, "close", None)
            if close is not None:
                close()

    def _run(self, *, reset):
        urls = self._source.urls()
        queue = deque((url, 0, None, True) for url in urls)
        seen, chunks, indexed, failures = set(), [], 0, []
        while queue:
            raw, depth, parent, required = queue.popleft()
            try:
                url = canonical_url(raw)
            except ValueError:
                self._record(raw, "skipped", parent, "invalid_url")
                if required: failures.append(raw)
                continue
            if url in seen:
                continue
            seen.add(url)
            reason = self._policy(url)
            if reason or len([p for p in self.coverage["pages"] if p["status"] in ("indexed", "failed")]) >= self._max_pages:
                self._record(url, "skipped", parent, reason or "page_limit")
                if required: failures.append(url)
                continue
            can_fetch = getattr(self._fetcher, "can_fetch", None)
            if can_fetch and not can_fetch(url):
                self._record(url, "skipped", parent, "robots_disallowed_or_unavailable")
                if required: failures.append(url)
                continue
            if self._delay: time.sleep(self._delay)
            try:
                html = self._fetcher.fetch(url)
                article = self._cleaner.clean(url, html) if html else None
                article_chunks = self._chunker.chunk(article) if article else []
                if not article_chunks:
                    raise ArticleFetchError("No usable article content")
            except ArticleFetchError:
                self._record(url, "failed", parent, "fetch_or_extraction_failed")
                if required: failures.append(url)
                continue
            chunks.extend(article_chunks)
            indexed += 1
            self._record(url, "indexed", parent)
            logger.info("Prepared %d chunks from %s", len(article_chunks), url)
            for link in getattr(article, "links", []):
                if depth < self._max_depth:
                    queue.append((link.url, depth + 1, url, False))
                elif link.url not in seen:
                    self._record(link.url, "skipped", url, "depth_limit")
        self.coverage.update(indexed_pages=indexed, indexed_chunks=len(chunks),
            discovered_urls=len(seen), failed_required_urls=failures)
        if failures or not chunks:
            raise IngestionFailedError("Required sources failed; existing index retained.")
        vectors = self._embedder.embed([c.title + "\n" + c.section + "\n" + c.text for c in chunks])
        if reset: self._vector_store.replace(chunks, vectors)
        else: self._vector_store.add(chunks, vectors)
        self.coverage["published"] = True
        return IngestionResult(indexed, len(chunks), self.coverage)

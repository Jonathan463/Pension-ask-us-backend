"""Use-case service for answering a question against the knowledge base."""
from __future__ import annotations

from typing import List, Optional
from ..observability import STAGES, RESULTS

from ..exceptions import EmptyKnowledgeBaseError, InvalidQuestionError
from ..generation.generator import AnswerGenerator
from ..generation_diagnostics import record_fallback
from ..retrieval.service import RetrievalService
from ..retrieval.evidence import assemble, choose_tables, select_member_rate
from ..schemas import AskResponse, RetrievedChunk, Source
from ..vector_store.store import VectorStore


class AskService:
    """Coordinates retrieval, generation, and source formatting for /ask.

    The service depends only on abstractions and signals failures by raising
    domain exceptions from :mod:`pension_ask_us.exceptions`; transport layers
    translate those into the appropriate response.
    """

    def __init__(
        self,
        retrieval: RetrievalService,
        generator: AnswerGenerator,
        vector_store: VectorStore,
    ) -> None:
        self._retrieval = retrieval
        self._generator = generator
        self._vector_store = vector_store

    def ask(self, question: str, top_k: Optional[int] = None) -> AskResponse:
        cleaned = (question or "").strip()
        if not cleaned:
            raise InvalidQuestionError("Question must not be empty.")

        if self._vector_store.count() == 0:
            raise EmptyKnowledgeBaseError(
                "Knowledge base is empty. Run ingestion before asking."
            )

        with STAGES.labels("retrieval").time():
            retrieved = self._retrieval.retrieve(cleaned, top_k=top_k)
        RESULTS.observe(len(retrieved))
        with STAGES.labels("evidence_assembly").time():
            selected = assemble(cleaned, retrieved, self._vector_store)
        tables = choose_tables(selected, cleaned)
        rate = select_member_rate(cleaned, tables)
        with STAGES.labels("generation").time():
            generated = self._generator.generate_result(cleaned, selected)
        sources = self._build_sources(selected)
        top_source = self._pick_top_source(sources)
        response = AskResponse(
            question=cleaned,
            answer=generated.answer,
            generation_mode=generated.mode,
            fallback_reason=generated.fallback_reason,
            evidence_tables=tables,
            selected_rate=rate,
            sources=sources,
            top_source=top_source,
        )
        if response.fallback_reason and response.fallback_reason != generated.fallback_reason:
            record_fallback("response_contract", response.fallback_reason)
        return response

    @staticmethod
    def _build_sources(retrieved: List[RetrievedChunk]) -> List[Source]:
        """Collapse retrieved chunks to one Source per URL, keeping best score."""
        unique: dict[str, Source] = {}
        for rc in retrieved:
            candidate = Source(title=rc.chunk.title, url=rc.chunk.url, score=rc.score, fetched_at=rc.chunk.fetched_at)
            existing = unique.get(candidate.url)
            if existing is None or candidate.score > existing.score:
                unique[candidate.url] = candidate
        return list(unique.values())

    @staticmethod
    def _pick_top_source(sources: List[Source]) -> Optional[Source]:
        """Return the single highest-scoring deduplicated source, if any."""
        if not sources:
            return None
        return max(sources, key=lambda s: s.score)

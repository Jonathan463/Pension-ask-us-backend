"""Pydantic data models shared across modules."""
from __future__ import annotations

from typing import List, Optional, Literal

import re
from pydantic import BaseModel, Field, model_validator
from .generation_diagnostics import FallbackReason


class DocumentLink(BaseModel):
    url: str
    label: str
    section: str = ""


class DocumentTable(BaseModel):
    title: str
    headers: List[str]
    rows: List[List[str]]
    effective_from: Optional[str] = None
    source_url: str = ""

    def as_text(self) -> str:
        lines = [self.title]
        if self.effective_from:
            lines.append("Effective from: " + self.effective_from)
        lines.append(" | ".join(self.headers))
        lines.extend(" | ".join(row) for row in self.rows)
        return "\n".join(lines)


class DocumentSection(BaseModel):
    heading: str
    text: str


class Article(BaseModel):
    """A cleaned source article ready for chunking."""

    url: str
    title: str
    content: str
    links: List[DocumentLink] = Field(default_factory=list)
    tables: List[DocumentTable] = Field(default_factory=list)
    sections: List[DocumentSection] = Field(default_factory=list)
    fetched_at: str = ""
    content_hash: str = ""


class Chunk(BaseModel):
    """A retrievable unit of text derived from an :class:`Article`."""

    id: str
    url: str
    title: str
    text: str
    position: int = 0
    section: str = ""
    kind: Literal["text", "table"] = "text"
    links: List[DocumentLink] = Field(default_factory=list)
    table: Optional[DocumentTable] = None
    fetched_at: str = ""
    content_hash: str = ""


class RetrievedChunk(BaseModel):
    """A chunk returned by similarity search, with its score."""

    chunk: Chunk
    score: float


class AskRequest(BaseModel):
    question: str = Field(..., min_length=2, max_length=4000, description="Natural-language query")
    top_k: Optional[int] = Field(None, ge=1, le=20)


class Source(BaseModel):
    title: str
    url: str
    score: float
    fetched_at: str = ""


class AskResponse(BaseModel):
    question: str
    answer: str
    sources: List[Source]
    top_source: Optional[Source] = None
    generation_mode: Literal["model", "extractive", "fallback", "no_evidence"] = "extractive"
    evidence_tables: List[DocumentTable] = Field(default_factory=list)
    selected_rate: Optional[str] = None
    fallback_reason: Optional[FallbackReason] = None

    @model_validator(mode="after")
    def enforce_display_consistency(self):
        # This is a response contract for every generation path, not a prompt heuristic.
        self.evidence_tables = [
            t for t in self.evidence_tables
            if t.headers and all(h.strip() for h in t.headers) and t.rows
            and all(len(row) == len(t.headers) and all(cell.strip() for cell in row)
                    for row in t.rows)
        ]
        if not self.evidence_tables:
            self.selected_rate = None
            if re.search(r"\b(?:tables?|tabular)\b", self.answer, re.I):
                self.answer = (
                    "I couldn't produce a reliable answer from the retrieved information. "
                    "Please check the linked source articles or clarify your question."
                )
                self.generation_mode = "no_evidence"
                self.fallback_reason = "missing_table"
        return self


class IngestRequest(BaseModel):
    urls: Optional[List[str]] = Field(
        default=None,
        max_length=100,
        description="Override the configured article URLs. Uses defaults when omitted.",
    )


class IngestResponse(BaseModel):
    articles_ingested: int
    chunks_indexed: int
    coverage: dict = Field(default_factory=dict)


class ShareRequest(BaseModel):
    recipient: str = Field(..., min_length=3, max_length=320, description="Recipient email address")
    question: str = Field(..., min_length=1, max_length=4000)
    article_title: str = Field(..., min_length=1, max_length=500)
    article_url: str = Field(..., min_length=1, max_length=2048)
    note: Optional[str] = Field(default=None, max_length=2000)


class ShareResponse(BaseModel):
    recipient: str
    article_url: str

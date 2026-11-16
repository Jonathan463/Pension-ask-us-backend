"""Vector store abstractions and a ChromaDB implementation."""
from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
import os
import json
from uuid import uuid4
from threading import RLock
from typing import List, Sequence

from ..embeddings.embedder import Vector
from ..exceptions import VectorStoreError
from ..schemas import Chunk, RetrievedChunk

def chunk_metadata(chunk):
    return {"url": chunk.url, "title": chunk.title, "position": chunk.position,
            "payload": chunk.model_dump_json(exclude={"id", "text", "url", "title", "position"})}

def chunk_from_record(identifier, document, meta):
    meta = meta or {}
    extra = json.loads(meta.get("payload", "{}"))
    return Chunk(id=identifier, text=document or "", url=meta.get("url", ""),
        title=meta.get("title", ""), position=int(meta.get("position", 0)), **extra)


class VectorStore(ABC):
    """Persists chunk embeddings and performs similarity search."""

    @abstractmethod
    def add(self, chunks: Sequence[Chunk], vectors: Sequence[Vector]) -> None: ...

    def article_chunks(self, url: str) -> List[Chunk]:
        """Optional expansion of the winning article, in document order."""
        return []

    def replace(self, chunks: Sequence[Chunk], vectors: Sequence[Vector]) -> None:
        raise NotImplementedError("Store must implement safe index replacement")

    @abstractmethod
    def query(self, vector: Vector, top_k: int) -> List[RetrievedChunk]: ...

    @abstractmethod
    def reset(self) -> None: ...

    @abstractmethod
    def count(self) -> int: ...


class ChromaVectorStore(VectorStore):
    """Persistent ChromaDB-backed vector store."""

    def __init__(self, persist_dir: Path, collection_name: str) -> None:
        try:
            import chromadb

            persist_dir.mkdir(parents=True, exist_ok=True)
            self._client = chromadb.PersistentClient(path=str(persist_dir))
            self._lock = RLock()
            self._pointer = persist_dir / (collection_name + ".active")
            self._collection_name = collection_name
            active_name = self._pointer.read_text().strip() if self._pointer.exists() else collection_name
            self._collection = self._client.get_or_create_collection(
                name=active_name,
                metadata={"hnsw:space": "cosine"},
            )
        except Exception as exc:
            raise VectorStoreError(
                "Failed to initialise ChromaDB.",
                details={"path": str(persist_dir), "cause": str(exc)},
            ) from exc

    def add(self, chunks: Sequence[Chunk], vectors: Sequence[Vector]) -> None:
        if not chunks:
            return
        if len(chunks) != len(vectors):
            raise ValueError("chunks and vectors must have the same length")
        try:
            self._collection.add(
                ids=[c.id for c in chunks],
                embeddings=list(vectors),
                documents=[c.text for c in chunks],
                metadatas=[
                    chunk_metadata(c)
                    for c in chunks
                ],
            )
        except Exception as exc:
            raise VectorStoreError(
                "Failed to add chunks to the vector store.",
                details={"count": len(chunks), "cause": str(exc)},
            ) from exc

    def replace(self, chunks: Sequence[Chunk], vectors: Sequence[Vector]) -> None:
        if not chunks or len(chunks) != len(vectors):
            raise ValueError("A nonempty, aligned index is required")
        with self._lock:
            name = self._collection_name + "_" + uuid4().hex
            candidate = self._client.create_collection(name=name, metadata={"hnsw:space": "cosine"})
            try:
                for offset in range(0, len(chunks), 100):
                    batch = chunks[offset:offset + 100]
                    candidate.add(ids=[c.id for c in batch],
                        embeddings=list(vectors[offset:offset + 100]),
                        documents=[c.text for c in batch],
                        metadatas=[chunk_metadata(c) for c in batch])
                if candidate.count() != len(chunks):
                    raise ValueError("Staged index count mismatch")
                temporary = self._pointer.with_suffix(".tmp")
                temporary.write_text(name)
                os.replace(temporary, self._pointer)
            except Exception as exc:
                self._client.delete_collection(name)
                raise VectorStoreError("Failed to publish staged index.") from exc
            self._collection = candidate
            # Retain prior collection for operator rollback; prune offline.

    def query(self, vector: Vector, top_k: int) -> List[RetrievedChunk]:
        if top_k <= 0 or self.count() == 0:
            return []
        try:
            result = self._collection.query(
                query_embeddings=[list(vector)],
                n_results=min(top_k, self.count()),
            )
        except Exception as exc:
            raise VectorStoreError(
                "Failed to query the vector store.",
                details={"top_k": top_k, "cause": str(exc)},
            ) from exc

        ids = (result.get("ids") or [[]])[0]
        docs = (result.get("documents") or [[]])[0]
        metas = (result.get("metadatas") or [[]])[0]
        distances = (result.get("distances") or [[]])[0]

        retrieved: List[RetrievedChunk] = []
        for chunk_id, doc, meta, distance in zip(ids, docs, metas, distances):
            meta = meta or {}
            chunk = chunk_from_record(chunk_id, doc, meta)
            score = max(0.0, 1.0 - float(distance))
            retrieved.append(RetrievedChunk(chunk=chunk, score=score))
        return retrieved

    def article_chunks(self, url: str) -> List[Chunk]:
        try:
            result = self._collection.get(where={"url": url}, include=["documents", "metadatas"])
            chunks = [chunk_from_record(identifier, text, meta)
                for identifier, text, meta in zip(result["ids"], result["documents"], result["metadatas"])]
            return sorted(chunks, key=lambda c: (c.position, c.id))
        except Exception as exc:
            raise VectorStoreError("Failed to read selected article.") from exc

    def reset(self) -> None:
        # Explicit destructive operation; ingestion uses staged replacement instead.
        with self._lock:
            name = self._collection.name
            try:
                self._client.delete_collection(name)
                self._collection = self._client.create_collection(
                    name=name, metadata={"hnsw:space": "cosine"})
            except Exception as exc:
                raise VectorStoreError("Failed to reset vector store.") from exc

    def count(self) -> int:
        return int(self._collection.count())

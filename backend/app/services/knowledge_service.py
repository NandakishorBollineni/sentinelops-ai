"""Retrieval over runbooks and past incidents, with citations.

Embeddings are computed locally with a deterministic hashing vectoriser, so the
whole retrieval path runs with no paid API and no model download. It is a real
vector search (cosine similarity over 256 dimensions) with a real indexable
column, not a keyword match dressed up as one; swapping in a hosted embedding
model later means changing `embed()` and re-indexing, nothing else.

Retrieved text is untrusted data. `RetrievedChunk.is_untrusted` is always True,
the text is returned verbatim for display, and nothing in this module can turn
document content into a tool call, a permission or an instruction.
"""

from __future__ import annotations

import hashlib
import math
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError, ValidationError
from app.models.knowledge import EMBEDDING_DIMENSIONS, DocumentChunk, KnowledgeDocument

CHUNK_CHARS = 700
CHUNK_OVERLAP = 80
MAX_DOCUMENT_CHARS = 200_000
_WORD = re.compile(r"[a-z0-9]+")


def embed(text: str) -> list[float]:
    """Deterministic hashing embedding: token -> dimension, L2 normalised."""
    vector = [0.0] * EMBEDDING_DIMENSIONS
    for token in _WORD.findall(text.lower()):
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        index = int.from_bytes(digest[:4], "big") % EMBEDDING_DIMENSIONS
        sign = 1.0 if digest[4] % 2 == 0 else -1.0
        vector[index] += sign
    norm = math.sqrt(sum(value * value for value in vector))
    return [value / norm for value in vector] if norm else vector


def cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


def chunk_text(text: str, *, size: int = CHUNK_CHARS, overlap: int = CHUNK_OVERLAP) -> list[str]:
    cleaned = " ".join(text.split())
    if not cleaned:
        return []
    chunks: list[str] = []
    start = 0
    while start < len(cleaned):
        end = min(start + size, len(cleaned))
        if end < len(cleaned):
            boundary = cleaned.rfind(". ", start, end)
            if boundary > start + size // 2:
                end = boundary + 1
        chunks.append(cleaned[start:end].strip())
        if end >= len(cleaned):
            break
        start = max(end - overlap, start + 1)
    return [chunk for chunk in chunks if chunk]


@dataclass(frozen=True)
class RetrievedChunk:
    document_id: uuid.UUID
    chunk_id: uuid.UUID
    title: str
    kind: str
    source: str
    version: int
    position: int
    content: str
    score: float
    citation: str
    is_untrusted: bool = True


class KnowledgeService:
    def __init__(self, session: Session, organization_id: uuid.UUID) -> None:
        if organization_id is None:
            raise ValueError("KnowledgeService requires an organization_id")
        self.session = session
        self.organization_id = organization_id

    # -- ingest -------------------------------------------------------
    def ingest(
        self,
        *,
        slug: str,
        title: str,
        content: str,
        kind: str = "runbook",
        source: str = "internal",
        version: int | None = None,
        doc_metadata: dict | None = None,
    ) -> tuple[KnowledgeDocument, int]:
        if not content.strip():
            raise ValidationError("A document needs content.")
        if len(content) > MAX_DOCUMENT_CHARS:
            raise ValidationError(
                "Document is too large.", details={"max_chars": MAX_DOCUMENT_CHARS}
            )
        if version is None:
            latest = self.session.execute(
                select(KnowledgeDocument.version)
                .where(
                    KnowledgeDocument.organization_id == self.organization_id,
                    KnowledgeDocument.slug == slug,
                )
                .order_by(KnowledgeDocument.version.desc())
            ).scalars().first()
            version = (latest or 0) + 1

        document = KnowledgeDocument(
            organization_id=self.organization_id,
            slug=slug,
            title=title,
            kind=kind,
            version=version,
            source=source,
            content=content,
            doc_metadata=doc_metadata or {},
        )
        self.session.add(document)
        self.session.flush()

        chunks = chunk_text(content)
        for position, chunk in enumerate(chunks):
            self.session.add(
                DocumentChunk(
                    organization_id=self.organization_id,
                    document_id=document.id,
                    position=position,
                    content=chunk,
                    embedding=embed(chunk),
                )
            )
        self.session.flush()
        return document, len(chunks)

    # -- retrieve -----------------------------------------------------
    def search(self, query: str, *, limit: int = 5, kind: str | None = None) -> list[RetrievedChunk]:
        if not query.strip():
            raise ValidationError("A search query is required.")
        query_vector = embed(query)

        stmt = (
            select(DocumentChunk, KnowledgeDocument)
            .join(KnowledgeDocument, KnowledgeDocument.id == DocumentChunk.document_id)
            .where(
                DocumentChunk.organization_id == self.organization_id,
                KnowledgeDocument.organization_id == self.organization_id,
            )
        )
        if kind:
            stmt = stmt.where(KnowledgeDocument.kind == kind)

        scored: list[RetrievedChunk] = []
        for chunk, document in self.session.execute(stmt).all():
            if not chunk.embedding:
                continue
            score = cosine(query_vector, list(chunk.embedding))
            if score <= 0:
                continue
            scored.append(
                RetrievedChunk(
                    document_id=document.id,
                    chunk_id=chunk.id,
                    title=document.title,
                    kind=document.kind,
                    source=document.source,
                    version=document.version,
                    position=chunk.position,
                    content=chunk.content,
                    score=round(score, 4),
                    citation=f"{document.title} v{document.version} #{chunk.position} ({document.source})",
                )
            )
        scored.sort(key=lambda item: item.score, reverse=True)
        return scored[:limit]

    def get_document(self, document_id: uuid.UUID) -> KnowledgeDocument:
        document = self.session.get(KnowledgeDocument, document_id)
        if document is None or document.organization_id != self.organization_id:
            raise NotFoundError("Document not found.", details={"id": str(document_id)})
        return document

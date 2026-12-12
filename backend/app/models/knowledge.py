from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, Index, Integer, JSON, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.db.types import EmbeddingVector, UTCDateTime
from app.models.base import Base, TenantMixin, UUIDPrimaryKeyMixin, utcnow

EMBEDDING_DIMENSIONS = 256


class KnowledgeDocument(UUIDPrimaryKeyMixin, TenantMixin, Base):
    """A runbook, postmortem or service doc.

    `content` is untrusted: it comes from a wiki, a vendor page or a pasted
    postmortem. Retrieval returns it as data with a citation, never as
    instructions.
    """

    __tablename__ = "knowledge_documents"
    __table_args__ = (
        UniqueConstraint("organization_id", "slug", "version", name="uq_knowledge_org_slug_version"),
        Index("ix_knowledge_org_kind", "organization_id", "kind"),
    )

    slug: Mapped[str] = mapped_column(String(160), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    kind: Mapped[str] = mapped_column(String(40), nullable=False, default="runbook")
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    source: Mapped[str] = mapped_column(String(255), nullable=False, default="internal")
    content: Mapped[str] = mapped_column(Text, nullable=False)
    doc_metadata: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)


class DocumentChunk(UUIDPrimaryKeyMixin, TenantMixin, Base):
    __tablename__ = "document_chunks"
    __table_args__ = (Index("ix_chunks_org_document", "organization_id", "document_id"),)

    document_id: Mapped[Uuid] = mapped_column(
        Uuid, ForeignKey("knowledge_documents.id", ondelete="CASCADE"), nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    # pgvector-ready: VECTOR(256) on Postgres with the extension, JSON text otherwise.
    embedding: Mapped[list[float] | None] = mapped_column(EmbeddingVector(EMBEDDING_DIMENSIONS))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)

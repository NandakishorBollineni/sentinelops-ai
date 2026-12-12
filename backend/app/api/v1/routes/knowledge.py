"""Knowledge base: ingest and search runbooks, postmortems and service docs.

Search results are citations, not instructions. The response shape has no field a
document could use to request an action, which is the structural half of the
prompt-injection defence; the other half is that retrieved text never reaches a
tool call in this codebase.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import require_min_role, require_org_principal
from app.core.exceptions import ValidationError
from app.db.session import get_db
from app.models.enums import OrgRole
from app.services.knowledge_service import KnowledgeService

router = APIRouter(prefix="/knowledge", tags=["knowledge"])


class DocumentCreate(BaseModel):
    slug: str = Field(min_length=1, max_length=160)
    title: str = Field(min_length=1, max_length=300)
    content: str = Field(min_length=1)
    kind: str = Field(default="runbook", max_length=40)
    source: str = Field(default="internal", max_length=255)
    version: int | None = None
    doc_metadata: dict[str, Any] = Field(default_factory=dict)


class DocumentCreated(BaseModel):
    id: uuid.UUID
    slug: str
    title: str
    version: int
    chunks: int


class ChunkOut(BaseModel):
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
    retrieved_at: datetime


@router.post(
    "/documents",
    response_model=DocumentCreated,
    summary="Ingest a runbook, postmortem or service doc (admin+)",
)
def create_document(
    payload: DocumentCreate,
    principal=Depends(require_min_role(OrgRole.ADMIN)),
    session: Session = Depends(get_db),
) -> DocumentCreated:
    service = KnowledgeService(session, principal.organization_id)
    document, chunk_count = service.ingest(
        slug=payload.slug,
        title=payload.title,
        content=payload.content,
        kind=payload.kind,
        source=payload.source,
        version=payload.version,
        doc_metadata=payload.doc_metadata,
    )
    session.commit()
    return DocumentCreated(
        id=document.id,
        slug=document.slug,
        title=document.title,
        version=document.version,
        chunks=chunk_count,
    )


@router.get("/search", response_model=list[ChunkOut], summary="Semantic search with citations")
def search(
    q: str = Query(min_length=2, max_length=300),
    limit: int = Query(default=5, ge=1, le=20),
    kind: str | None = Query(default=None, max_length=40),
    principal=Depends(require_org_principal),
    session: Session = Depends(get_db),
) -> list[ChunkOut]:
    if not q.strip():
        raise ValidationError("A search query is required.")
    from datetime import timezone

    service = KnowledgeService(session, principal.organization_id)
    now = datetime.now(timezone.utc)
    return [
        ChunkOut(
            document_id=item.document_id,
            chunk_id=item.chunk_id,
            title=item.title,
            kind=item.kind,
            source=item.source,
            version=item.version,
            position=item.position,
            content=item.content,
            score=item.score,
            citation=item.citation,
            is_untrusted=item.is_untrusted,
            retrieved_at=now,
        )
        for item in service.search(q, limit=limit, kind=kind)
    ]

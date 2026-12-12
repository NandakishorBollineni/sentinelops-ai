"""Dialect-portable column types.

`EmbeddingVector` is the pgvector-ready column type required for Phase 5 RAG. On
Postgres with the `pgvector` package installed it compiles to `vector(N)`; on any
other dialect (SQLite in tests, or Postgres without the extension) it falls back
to TEXT holding a JSON array. That keeps models identical across environments
and keeps migrations runnable before the extension is provisioned.
"""

from __future__ import annotations

import json
from typing import Any

from datetime import datetime, timezone

from sqlalchemy import DateTime, Text
from sqlalchemy.types import TypeDecorator

try:  # pragma: no cover - exercised only where pgvector is installed
    from pgvector.sqlalchemy import Vector as _PgVector
except ImportError:  # pragma: no cover
    _PgVector = None


class EmbeddingVector(TypeDecorator):
    """Fixed-dimension float vector, pgvector when available."""

    impl = Text
    cache_ok = True

    def __init__(self, dimensions: int = 1536) -> None:
        if dimensions <= 0:
            raise ValueError("dimensions must be positive")
        self.dimensions = dimensions
        super().__init__()

    def load_dialect_impl(self, dialect):  # type: ignore[no-untyped-def]
        if dialect.name == "postgresql" and _PgVector is not None:
            return dialect.type_descriptor(_PgVector(self.dimensions))
        return dialect.type_descriptor(Text())

    def process_bind_param(self, value: Any, dialect):  # type: ignore[no-untyped-def]
        if value is None:
            return None
        if dialect.name == "postgresql" and _PgVector is not None:
            return list(value)
        return json.dumps([float(item) for item in value])

    def process_result_value(self, value: Any, dialect):  # type: ignore[no-untyped-def]
        if value is None:
            return None
        if dialect.name == "postgresql" and _PgVector is not None:
            return list(value)
        if isinstance(value, str):
            return json.loads(value)
        return list(value)

    def __repr__(self) -> str:
        return f"EmbeddingVector({self.dimensions})"


class UTCDateTime(TypeDecorator):
    """Timezone-aware UTC datetimes on every dialect.

    SQLite stores DATETIME as text and hands back naive values, which then get
    serialised without an offset and are read as local time by a browser. That
    is a silent five-hour error in a product whose whole job is timestamps.
    This type stores UTC and always returns an aware datetime.
    """

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect):  # type: ignore[no-untyped-def]
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        value = value.astimezone(timezone.utc)
        if dialect.name == "sqlite":
            # SQLite has no timezone support; store the UTC wall clock.
            return value.replace(tzinfo=None)
        return value

    def process_result_value(self, value: datetime | None, dialect):  # type: ignore[no-untyped-def]
        if value is None:
            return None
        if isinstance(value, str):
            value = datetime.fromisoformat(value)
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

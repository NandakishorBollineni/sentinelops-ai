"""Pagination envelope maths and the pgvector-ready column type."""

from __future__ import annotations

from sqlalchemy.dialects import postgresql, sqlite

from app.core.pagination import Page, PageParams
from app.db.types import EmbeddingVector


def test_page_params_offset_and_bounds():
    params = PageParams(page=3, page_size=25)
    assert params.offset == 50
    assert params.limit == 25
    built = Page.build(items=[1, 2], total=52, params=params)
    assert built.pages == 3


def test_empty_page_has_zero_pages():
    built = Page.build(items=[], total=0, params=PageParams())
    assert built.pages == 0


def test_embedding_vector_falls_back_to_text_without_pgvector():
    column_type = EmbeddingVector(1536)
    sqlite_sql = column_type.compile(dialect=sqlite.dialect())
    postgres_sql = column_type.compile(dialect=postgresql.dialect())
    assert "TEXT" in sqlite_sql.upper()
    # Without pgvector installed it degrades to TEXT on Postgres too, keeping
    # migrations runnable; with pgvector it compiles to VECTOR(1536).
    assert postgres_sql.upper() in ("TEXT", "VECTOR(1536)")


def test_embedding_vector_round_trips_on_sqlite():
    column_type = EmbeddingVector(3)
    bound = column_type.process_bind_param([0.1, 0.2, 0.3], sqlite.dialect())
    assert isinstance(bound, str)
    assert column_type.process_result_value(bound, sqlite.dialect()) == [0.1, 0.2, 0.3]


def test_utc_datetime_returns_aware_values():
    from datetime import datetime, timezone

    from app.db.types import UTCDateTime

    column_type = UTCDateTime()
    stored = column_type.process_bind_param(datetime(2026, 12, 12, 11, 17), sqlite.dialect())
    assert stored.tzinfo is None  # SQLite keeps the UTC wall clock
    restored = column_type.process_result_value(stored, sqlite.dialect())
    assert restored.tzinfo == timezone.utc
    assert restored.hour == 11

"""Persistent cache for exact-text embedding vectors."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

import numpy as np
from sqlalchemy import delete, func, literal, select
from sqlalchemy.dialects.sqlite import insert

from app.infrastructure.database import Database
from app.infrastructure.models import EmbeddingCacheBlob, EmbeddingCacheEntry
from app.infrastructure.repositories._helpers import (
    SQLITE_BIND_CHUNK,
    iter_chunks,
    row_chunk_size,
)


def _decode_cache_vector(blob: bytes, dimension: int) -> np.ndarray:
    """Decode a cached vector; older rows used float64, new rows use float32."""

    dtype = "<f8" if len(blob) == dimension * 8 else "<f4"
    return np.frombuffer(blob, dtype=dtype)


class EmbeddingCacheRepository:
    """Stores vectors keyed by ``(model_name, sha256(text))``.

    The schema is created by ``Base.metadata.create_all`` like every other
    table; no column is added to an existing table, so older databases upgrade
    safely on the next start.
    """

    def __init__(self, db: Database) -> None:
        self._db = db

    def get_many(
        self, model_name: str, text_hashes: Sequence[str]
    ) -> dict[str, np.ndarray]:
        if not text_hashes:
            return {}
        requested = list(dict.fromkeys(text_hashes))
        result: dict[str, np.ndarray] = {}
        with self._db.session() as session:
            for chunk in iter_chunks(requested, SQLITE_BIND_CHUNK - 1):
                rows = session.scalars(
                    select(EmbeddingCacheBlob).where(
                        EmbeddingCacheBlob.model_name == model_name,
                        EmbeddingCacheBlob.text_hash.in_(chunk),
                    )
                ).all()
                result.update(
                    {
                        row.text_hash: _decode_cache_vector(row.vector, row.dimension)
                        for row in rows
                        if len(row.vector) == row.dimension * 8
                        or len(row.vector) == row.dimension * 4
                    }
                )
                legacy = session.scalars(
                    select(EmbeddingCacheEntry).where(
                        EmbeddingCacheEntry.model_name == model_name,
                        EmbeddingCacheEntry.text_hash.in_(chunk),
                    )
                ).all()
                result.update(
                    {
                        row.text_hash: np.asarray(row.vector, dtype=np.float32)
                        for row in legacy
                        if row.text_hash not in result and len(row.vector) == row.dimension
                    }
                )
        return result

    def set_many(self, model_name: str, vectors: Mapping[str, np.ndarray]) -> None:
        if not vectors:
            return
        payload = [
            {
                "model_name": model_name,
                "text_hash": text_hash,
                "dimension": int(vector.size),
                "vector": np.asarray(vector, dtype="<f4").tobytes(),
            }
            for text_hash, vector in vectors.items()
        ]
        with self._db.session() as session:
            for chunk in iter_chunks(payload, row_chunk_size(4)):
                chunk_statement = insert(EmbeddingCacheBlob).values(chunk)
                chunk_statement = chunk_statement.on_conflict_do_update(
                    index_elements=["model_name", "text_hash"],
                    set_={
                        "dimension": chunk_statement.excluded.dimension,
                        "vector": chunk_statement.excluded.vector,
                    },
                )
                session.execute(chunk_statement)

    def prune(self, max_entries: int = 10_000) -> int:
        limit = max(1, max_entries)
        with self._db.session() as session:
            total = sum(
                session.scalar(select(func.count()).select_from(table)) or 0
                for table in (EmbeddingCacheBlob, EmbeddingCacheEntry)
            )
            excess = total - limit
            if excess <= 0:
                return 0
            oldest = (
                select(
                    EmbeddingCacheBlob.id.label("id"),
                    EmbeddingCacheBlob.created_at.label("created_at"),
                    literal("blob").label("source"),
                )
                .union_all(
                    select(
                        EmbeddingCacheEntry.id,
                        EmbeddingCacheEntry.created_at,
                        literal("legacy"),
                    )
                )
                .order_by("created_at", "id")
                .limit(excess)
            )
            rows = session.execute(oldest).all()
            blob_ids = [row.id for row in rows if row.source == "blob"]
            legacy_ids = [row.id for row in rows if row.source == "legacy"]
            deleted = 0
            for chunk in iter_chunks(blob_ids, SQLITE_BIND_CHUNK - 1):
                deleted += session.execute(
                    delete(EmbeddingCacheBlob).where(EmbeddingCacheBlob.id.in_(chunk))
                ).rowcount or 0
            legacy = 0
            for chunk in iter_chunks(legacy_ids, SQLITE_BIND_CHUNK - 1):
                legacy += session.execute(
                    delete(EmbeddingCacheEntry).where(EmbeddingCacheEntry.id.in_(chunk))
                ).rowcount or 0
            return int(deleted) + int(legacy)

"""Persistent caches that survive a session reset."""

from __future__ import annotations

import io
import json
import os
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
from sqlalchemy import delete, func, or_, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.infrastructure.database import Database
from app.infrastructure.models import AnalysisCacheEntry, FileFingerprint
from app.infrastructure.repositories._helpers import (
    SQLITE_BIND_CHUNK,
    iter_chunks,
    row_chunk_size,
)


class FileFingerprintRepository:
    """Remembers ``(size, mtime_ns, sha256)`` for unchanged paths."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def all_for_root(self, root: str) -> dict[str, tuple[int, int, str]]:
        base = root.rstrip("/\\")
        prefixes = tuple({f"{base}/", f"{base}\\"}) if base else (os.sep,)
        with self._db.session() as session:
            rows = session.scalars(
                select(FileFingerprint).where(
                    or_(FileFingerprint.path == base, *(FileFingerprint.path.startswith(p) for p in prefixes))
                )
            ).all()
            return {
                row.path: (row.size, row.mtime_ns, row.sha256)
                for row in rows
            }

    def set_many(self, items: Sequence[tuple[str, int, int, str]]) -> None:
        if not items:
            return
        with self._db.session() as session:
            for chunk in iter_chunks(items, row_chunk_size(4)):
                values = [
                    {"path": path, "size": size, "mtime_ns": mtime_ns, "sha256": sha256}
                    for path, size, mtime_ns, sha256 in chunk
                ]
                statement = sqlite_insert(FileFingerprint).values(values)
                statement = statement.on_conflict_do_update(
                    index_elements=["path"],
                    set_={
                        "size": statement.excluded.size,
                        "mtime_ns": statement.excluded.mtime_ns,
                        "sha256": statement.excluded.sha256,
                    },
                )
                session.execute(statement)


class AnalysisCacheRepository:
    """Stores derived analysis results keyed by content and pipeline versions."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def all_keys(self) -> set[str]:
        with self._db.session() as session:
            return set(session.scalars(select(AnalysisCacheEntry.key)))

    def contains(self, key: str) -> bool:
        with self._db.engine.connect() as connection:
            return (
                connection.execute(
                    select(AnalysisCacheEntry.key).where(AnalysisCacheEntry.key == key)
                ).first()
                is not None
            )

    def get(self, key: str) -> tuple[dict[str, Any], list[np.ndarray]] | None:
        with self._db.session() as session:
            row = session.get(AnalysisCacheEntry, key)
            if row is None:
                return None
            payload = json.loads(row.payload)
            matrix = np.load(io.BytesIO(row.vectors), allow_pickle=False)
            vectors = [np.asarray(matrix[index], dtype=np.float32) for index in range(len(matrix))]
            return payload, vectors

    def set(
        self,
        key: str,
        payload: Mapping[str, Any],
        vectors: Sequence[np.ndarray],
    ) -> None:
        matrix = (
            np.vstack([np.asarray(vector, dtype=np.float32) for vector in vectors])
            if vectors
            else np.zeros((0, 0), dtype=np.float32)
        )
        buffer = io.BytesIO()
        np.save(buffer, matrix, allow_pickle=False)
        encoded = json.dumps(payload, sort_keys=True)
        with self._db.session() as session:
            row = session.get(AnalysisCacheEntry, key)
            if row is None:
                session.add(AnalysisCacheEntry(key=key, payload=encoded, vectors=buffer.getvalue()))
                return
            row.payload = encoded
            row.vectors = buffer.getvalue()

    def prune(self, max_entries: int = 10_000) -> int:
        limit = max(1, max_entries)
        with self._db.engine.connect() as connection:
            total = connection.scalar(select(func.count()).select_from(AnalysisCacheEntry)) or 0
        excess = total - limit
        if excess <= 0:
            return 0
        with self._db.session() as session:
            oldest = list(
                session.scalars(
                    select(AnalysisCacheEntry.key)
                    .order_by(AnalysisCacheEntry.created_at, AnalysisCacheEntry.key)
                    .limit(excess)
                ).all()
            )
            deleted = 0
            for chunk in iter_chunks(oldest, SQLITE_BIND_CHUNK - 1):
                deleted += session.execute(
                    delete(AnalysisCacheEntry).where(AnalysisCacheEntry.key.in_(chunk))
                ).rowcount or 0
            return int(deleted)

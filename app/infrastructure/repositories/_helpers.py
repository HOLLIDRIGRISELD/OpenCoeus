"""Repository helpers shared by the read models."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from typing import TypeVar

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.infrastructure.models import Category

SQLITE_BIND_CHUNK = 500
_T = TypeVar("_T")


def iter_chunks(values: Iterable[_T], size: int = SQLITE_BIND_CHUNK) -> Iterator[list[_T]]:
    """Yield lists of at most ``size`` values for bounded SQL parameters."""

    if size < 1:
        raise ValueError("chunk size must be positive")
    chunk: list[_T] = []
    for value in values:
        chunk.append(value)
        if len(chunk) >= size:
            yield chunk
            chunk = []
    if chunk:
        yield chunk


def row_chunk_size(columns: int) -> int:
    """Return how many multi-column rows fit in one bind-parameter batch."""

    return max(1, SQLITE_BIND_CHUNK // max(1, columns))


def category_path_map(session: Session) -> dict[int, str]:
    """Return ``{category_id: "Parent/Child"}`` for the whole category tree.

    The tree is tiny (tens of rows), so loading it once per query is cheaper
    than emitting a recursive self-join for every file.
    """

    rows = session.execute(select(Category.id, Category.name, Category.parent_id)).all()
    nodes = {row.id: (row.name, row.parent_id) for row in rows}
    paths: dict[int, str] = {}

    def build(category_id: int) -> str:
        if category_id in paths:
            return paths[category_id]
        parts: list[str] = []
        seen: set[int] = set()
        current: int | None = category_id
        while current is not None and current in nodes and current not in seen:
            seen.add(current)
            name, parent = nodes[current]
            parts.append(name)
            current = parent
        path = "/".join(reversed(parts))
        paths[category_id] = path
        return path

    for category_id in nodes:
        build(category_id)
    return paths

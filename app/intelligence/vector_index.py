"""Lightweight in-memory cosine vector index for kNN routing."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from app.intelligence.clustering import normalise


@dataclass(slots=True)
class _Item:
    label: str
    vector: np.ndarray


class VectorIndex:
    def __init__(self) -> None:
        self._items: list[_Item] = []

    def add(self, label: str, vector: np.ndarray) -> None:
        self._items.append(_Item(label=label, vector=normalise(vector)))

    def extend(self, labels: list[str], vectors: list[np.ndarray]) -> None:
        for label, vector in zip(labels, vectors, strict=False):
            self.add(label, vector)

    def knn(self, query: np.ndarray, *, k: int = 5) -> list[tuple[str, float]]:
        if not self._items:
            return []
        q = normalise(query)
        scored = [(item.label, float(np.dot(q, item.vector))) for item in self._items]
        scored.sort(key=lambda x: x[1], reverse=True)
        return scored[: max(1, k)]

    def by_label(self) -> dict[str, np.ndarray]:
        buckets: dict[str, list[np.ndarray]] = {}
        for item in self._items:
            buckets.setdefault(item.label, []).append(item.vector)
        out: dict[str, np.ndarray] = {}
        for label, vecs in buckets.items():
            m = np.mean(np.vstack(vecs), axis=0, dtype=np.float32)
            out[label] = normalise(m)
        return out

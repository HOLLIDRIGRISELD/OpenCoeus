"""Simple deterministic k-means clustering for document vectors (no sklearn dep)."""

from __future__ import annotations

import numpy as np


def normalise(v: np.ndarray) -> np.ndarray:
    v = np.asarray(v, dtype=np.float32).reshape(-1)
    n = float(np.linalg.norm(v))
    return v / n if n > 0 else v


def cluster_documents(vectors: list[np.ndarray], *, k: int, seed: int = 0, max_iter: int = 25) -> list[int]:
    if not vectors:
        return []
    mat = np.vstack([normalise(v) for v in vectors]).astype(np.float32)
    n = mat.shape[0]
    k = max(1, min(k, n))
    rng = np.random.default_rng(seed)
    # deterministic-ish init: pick spread-out points starting from random
    first = int(rng.integers(0, n))
    centroids = [mat[first]]
    while len(centroids) < k:
        sims = np.max(np.vstack(centroids) @ mat.T, axis=0)
        probs = np.clip(1.0 - sims, 0.0, None)
        total = float(probs.sum())
        idx = (
            int(rng.integers(0, n))
            if total <= 0
            else int(rng.choice(n, p=probs / total))
        )
        centroids.append(mat[idx])
    centroids_arr = np.vstack(centroids)

    labels = np.zeros(n, dtype=int)
    for _ in range(max_iter):
        scores = mat @ centroids_arr.T
        new_labels = np.argmax(scores, axis=1)
        if np.array_equal(new_labels, labels):
            break
        labels = new_labels
        for i in range(k):
            mask = labels == i
            if not np.any(mask):
                centroids_arr[i] = mat[int(rng.integers(0, n))]
            else:
                v = np.mean(mat[mask], axis=0)
                norm = float(np.linalg.norm(v))
                centroids_arr[i] = v / norm if norm > 0 else v
    return [int(x) for x in labels]


def nearest_centroid(vector: np.ndarray, centroids: dict[str, np.ndarray]) -> tuple[str | None, float, float]:
    if not centroids:
        return None, 0.0, 0.0
    q = normalise(vector)
    scored = [(label, float(np.dot(q, normalise(c)))) for label, c in centroids.items()]
    scored.sort(key=lambda x: x[1], reverse=True)
    best_label, best_score = scored[0]
    second = scored[1][1] if len(scored) > 1 else -1.0
    return best_label, best_score, best_score - second

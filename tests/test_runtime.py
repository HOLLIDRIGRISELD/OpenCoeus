"""Local runtime lifecycle and GPU-capable embedding startup."""

from __future__ import annotations

import numpy as np

from app.core.config import AppConfig
from app.intelligence.embeddings import EmbeddingEngine
from app.intelligence.runtime import LocalRuntime
from app.services.context import AppContext


def test_ensure_started_returns_true_without_spawning_when_reachable(monkeypatch) -> None:
    runtime = LocalRuntime("http://127.0.0.1:11434")
    started: list[int] = []
    monkeypatch.setattr(runtime, "_reachable", lambda: True)
    monkeypatch.setattr(runtime, "start", lambda: started.append(1))

    assert runtime.ensure_started() is True
    assert started == []


def test_ensure_started_returns_false_when_no_binary(monkeypatch) -> None:
    runtime = LocalRuntime("http://127.0.0.1:11434")
    monkeypatch.setattr(runtime, "_reachable", lambda: False)
    monkeypatch.setattr("app.intelligence.runtime._launch_command", lambda: None)

    assert runtime.ensure_started() is False
    assert runtime.process is None


class _StubOllamaBackend:
    is_semantic = True

    def __init__(self, base_url: str, model: str, *, timeout: float = 60.0) -> None:
        self.name = model
        self.dimension = 4

    def encode(self, texts) -> np.ndarray:  # type: ignore[no-untyped-def]
        return np.ones((len(texts), 4), dtype=np.float32)


def test_embedding_engine_starts_runtime_once_before_ollama(monkeypatch) -> None:
    calls: list[int] = []
    monkeypatch.setattr(
        "app.intelligence.embeddings.OllamaEmbeddingBackend", _StubOllamaBackend
    )
    engine = EmbeddingEngine(
        "stub-embed",
        ollama_base_url="http://127.0.0.1:11434",
        runtime_starter=lambda: calls.append(1) or True,
    )

    assert engine.backend.is_semantic is True
    assert engine.backend.is_semantic is True
    assert calls == [1]


def test_context_owns_and_closes_runtime(tmp_path) -> None:  # type: ignore[no-untyped-def]
    config = AppConfig(
        data_dir=tmp_path / "data", prefer_transformer=False, enable_llm=False
    )
    ctx = AppContext(config)
    try:
        assert isinstance(ctx.runtime, LocalRuntime)
        assert ctx.runtime.process is None
        stopped: list[int] = []
        ctx.runtime.stop = lambda: stopped.append(1)  # type: ignore[method-assign]
    finally:
        ctx.close()
    assert stopped == [1]

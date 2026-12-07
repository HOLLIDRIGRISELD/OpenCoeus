"""Local runtime lifecycle and GPU-capable embedding startup."""

from __future__ import annotations

from app.intelligence.runtime import LocalRuntime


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

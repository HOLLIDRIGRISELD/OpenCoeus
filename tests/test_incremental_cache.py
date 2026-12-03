"""Incremental scan and analysis caches survive a session reset."""

from __future__ import annotations

from pathlib import Path

from app.domain.models import ClassificationResult
from app.intelligence.llm import LocalLLMResult
from app.services import scanning_service
from app.services.context import AppContext
from tests.test_quality_gate import _library, _snapshot


def test_analysis_survives_reset_without_reextracting(
    context: AppContext, tmp_path: Path
) -> None:
    root = tmp_path / "library"
    expected_texts = _library(root)

    original = context.analysis._extract
    calls: list[str] = []

    def counting_extract(path, detected, filename):
        calls.append(filename)
        return original(path, detected, filename)

    context.analysis._extract = counting_extract

    context.scanning.scan(root)
    report = context.analysis.analyse_pending(use_llm=False)
    assert report.failed == 0
    assert report.analysed == len(expected_texts) + 4
    first_calls = len(calls)
    first_snapshot = _snapshot(context, root)

    context.db.purge_session_data()
    context.scanning.scan(root)
    report = context.analysis.analyse_pending(use_llm=False)
    assert report.failed == 0
    assert len(calls) == first_calls
    assert _snapshot(context, root) == first_snapshot


def test_analysis_cache_is_used_when_the_llm_is_enabled(
    context: AppContext, tmp_path: Path, monkeypatch
) -> None:
    """Caching extraction must not disable the model on a later analysis."""

    root = tmp_path / "library"
    _library(root)

    original = context.analysis._extract
    extraction_calls: list[str] = []

    def counting_extract(path, detected, filename):
        extraction_calls.append(filename)
        return original(path, detected, filename)

    context.analysis._extract = counting_extract

    llm_calls: list[str] = []
    monkeypatch.setattr(context.analysis, "_llm_available_with_backoff", lambda: True)
    monkeypatch.setattr(
        context.analysis._llm,
        "analyze_document",
        lambda text, categories, **kwargs: llm_calls.append(text) or None,
    )

    context.scanning.scan(root)
    first = context.analysis.analyse_pending(use_llm=True)
    first_extractions = len(extraction_calls)
    first_llm_calls = len(llm_calls)
    assert first_extractions > 0
    assert first_llm_calls > 0

    context.db.purge_session_data()
    context.scanning.scan(root)
    second = context.analysis.analyse_pending(use_llm=True)

    assert second.analysed == first.analysed
    assert len(extraction_calls) == first_extractions
    assert len(llm_calls) == first_llm_calls * 2


def test_validated_llm_output_is_reused_from_the_analysis_cache(
    context: AppContext, tmp_path: Path, monkeypatch
) -> None:
    root = tmp_path / "library"
    _library(root)

    llm_calls: list[str] = []
    monkeypatch.setattr(context.analysis, "_llm_available_with_backoff", lambda: True)
    monkeypatch.setattr(
        context.analysis._llm,
        "analyze_document",
        lambda text, categories, **kwargs: llm_calls.append(text)
        or LocalLLMResult(title="Model title", summary="Model summary"),
    )

    context.scanning.scan(root)
    first = context.analysis.analyse_pending(use_llm=True)
    first_calls = len(llm_calls)
    assert first_calls > 0

    context.db.purge_session_data()
    context.scanning.scan(root)
    second = context.analysis.analyse_pending(use_llm=True)

    assert second.analysed == first.analysed
    assert len(llm_calls) == first_calls


def test_confident_classification_skips_the_llm(
    context: AppContext, tmp_path: Path, monkeypatch
) -> None:
    root = tmp_path / "library"
    _library(root)
    context.scanning.scan(root)

    llm_calls: list[str] = []
    monkeypatch.setattr(context.analysis, "_llm_available_with_backoff", lambda: True)
    monkeypatch.setattr(
        context.analysis._llm,
        "analyze_document",
        lambda text, categories, **kwargs: llm_calls.append(text),
    )
    monkeypatch.setattr(
        context.analysis,
        "_classify",
        lambda *args, **kwargs: ClassificationResult(
            primary_category="Finance",
            secondary_category="Invoices",
            category_path="Finance/Invoices",
            confidence=0.99,
            method="hybrid",
            tags=[],
            needs_review=False,
        ),
    )

    report = context.analysis.analyse_pending(use_llm=True)

    assert report.analysed > 0
    assert llm_calls == []


def test_unchanged_files_are_not_rehashed(
    context: AppContext, tmp_path: Path, monkeypatch
) -> None:
    root = tmp_path / "library"
    _library(root)

    original = scanning_service.sha256_file
    calls: list[Path] = []

    def counting_hash(path: Path) -> str:
        calls.append(path)
        return original(path)

    monkeypatch.setattr(scanning_service, "sha256_file", counting_hash)

    context.scanning.scan(root)
    first = len(calls)
    assert first > 0

    context.db.purge_session_data()
    context.scanning.scan(root)
    assert len(calls) == first

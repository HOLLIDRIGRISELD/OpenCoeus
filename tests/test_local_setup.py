"""Local AI setup planning and execution."""

from __future__ import annotations

import pytest

from app.processing.ocr import OcrStatus
from app.services import setup as setup_api
from app.services.setup import LocalSetup, SetupError


def _setup() -> LocalSetup:
    return LocalSetup(
        base_url="http://127.0.0.1:11434",
        llm_model="qwen2.5:3b-instruct",
        embedding_model="nomic-embed-text",
    )


def test_plan_empty_when_everything_ready(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        setup_api,
        "_tags",
        lambda _url: {"nomic-embed-text:latest", "qwen2.5:3b-instruct"},
    )
    monkeypatch.setattr(setup_api, "probe_tesseract", lambda: OcrStatus(True, "tesseract 5"))
    assert _setup().plan() == []


def test_plan_pulls_only_missing_model_and_ocr(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(setup_api, "_tags", lambda _url: {"qwen2.5:3b-instruct"})
    monkeypatch.setattr(setup_api, "probe_tesseract", lambda: OcrStatus(False, "missing"))
    monkeypatch.setattr(setup_api, "_winget_available", lambda: True)
    monkeypatch.setattr(setup_api, "_ollama_binary", lambda: "ollama")
    steps = _setup().plan()
    assert [step.key for step in steps] == ["embeddings", "ocr"]
    assert steps[0].model == "nomic-embed-text"
    assert steps[1].manual is None


def test_plan_manual_when_runtime_installed_but_stopped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(setup_api, "_tags", lambda _url: None)
    monkeypatch.setattr(setup_api, "_ollama_binary", lambda: "ollama")
    monkeypatch.setattr(setup_api, "_winget_available", lambda: True)
    monkeypatch.setattr(setup_api, "probe_tesseract", lambda: OcrStatus(True, "tesseract 5"))
    steps = _setup().plan()
    assert [step.key for step in steps] == ["ollama-start"]
    assert steps[0].manual is not None


def test_plan_installs_runtime_and_both_models(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(setup_api, "_tags", lambda _url: None)
    monkeypatch.setattr(setup_api, "_ollama_binary", lambda: None)
    monkeypatch.setattr(setup_api, "_winget_available", lambda: True)
    monkeypatch.setattr(setup_api, "probe_tesseract", lambda: OcrStatus(True, "tesseract 5"))
    assert [step.key for step in _setup().plan()] == ["ollama", "embeddings", "llm"]


def test_run_reports_progress_in_order(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, str]] = []

    class _Probe:
        def __call__(self) -> OcrStatus:
            return OcrStatus(False, "missing")

        def cache_clear(self) -> None:
            calls.append(("clear", ""))

    monkeypatch.setattr(
        setup_api,
        "_tags",
        lambda _url: {"nomic-embed-text:latest", "qwen2.5:3b-instruct"},
    )
    monkeypatch.setattr(setup_api, "_winget_available", lambda: True)
    monkeypatch.setattr(setup_api, "probe_tesseract", _Probe())
    monkeypatch.setattr(
        setup_api, "_install", lambda package: calls.append(("install", package))
    )
    monkeypatch.setattr(
        setup_api, "_refresh_tesseract_path", lambda: calls.append(("path", ""))
    )
    steps = _setup().plan()
    progress: list[str] = []
    _setup().run(steps, progress.append)
    assert calls == [
        ("install", "UB-Mannheim.TesseractOCR"),
        ("path", ""),
        ("clear", ""),
    ]
    assert progress == [steps[0].label + "…"]


def test_run_stops_at_manual_step() -> None:
    step = setup_api.SetupStep(
        "ollama-start",
        "Start Ollama",
        "Ollama is not running.",
        manual="ollama serve",
    )
    with pytest.raises(SetupError, match="ollama serve"):
        _setup().run([step], lambda _text: None)


@pytest.fixture(scope="module")
def qt_app():
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def test_settings_page_has_setup_button(qt_app, context) -> None:
    from app.ui.pages.settings import SettingsPage

    page = SettingsPage(context)
    try:
        assert page.setup_button.text() == "Set up missing tools"
    finally:
        page.close()


def test_offer_setup_on_start_runs_once(qt_app, context, monkeypatch) -> None:
    from app.ui.pages.settings import SettingsPage

    page = SettingsPage(context)
    try:
        calls: list[bool] = []
        monkeypatch.setattr(page, "_setup_local_ai", lambda: calls.append(True))
        page.offer_setup_on_start()
        page.offer_setup_on_start()
        assert calls == [True]
    finally:
        page.close()

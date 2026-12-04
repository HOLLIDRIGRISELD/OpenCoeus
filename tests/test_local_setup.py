"""Local AI setup planning and execution."""

from __future__ import annotations

import json
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.core.progress import CancellationToken, OperationCancelled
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
        available = False

        def __call__(self) -> OcrStatus:
            return OcrStatus(self.available, "tesseract")

        def cache_clear(self) -> None:
            self.available = True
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


def test_plan_manual_install_when_runtime_absent_and_no_winget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(setup_api, "_tags", lambda _url: None)
    monkeypatch.setattr(setup_api, "_ollama_binary", lambda: None)
    monkeypatch.setattr(setup_api, "_winget_available", lambda: False)
    monkeypatch.setattr(setup_api, "probe_tesseract", lambda: OcrStatus(False, "missing"))
    steps = _setup().plan()
    assert [step.key for step in steps] == ["ollama", "ocr"]
    assert steps[0].manual is not None
    assert steps[1].manual is not None


def test_plan_waits_for_a_starting_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    ready = {"value": False}

    def _tags(_url: str) -> set[str] | None:
        return {"nomic-embed-text:latest", "qwen2.5:3b-instruct"} if ready["value"] else None

    monkeypatch.setattr(setup_api, "_tags", _tags)
    monkeypatch.setattr(setup_api, "_ollama_binary", lambda: "ollama")
    monkeypatch.setattr(setup_api, "_wait_for_runtime", lambda *_a, **_k: ready.update(value=True) or True)
    monkeypatch.setattr(setup_api, "probe_tesseract", lambda: OcrStatus(True, "tesseract 5"))
    assert _setup().plan(wait_seconds=5) == []


def test_wait_for_runtime_times_out(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(setup_api, "_tags", lambda _url: None)
    assert setup_api._wait_for_runtime("http://127.0.0.1:11434", timeout=0.1) is False


def test_wait_for_runtime_honours_cancel(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(setup_api, "_tags", lambda _url: None)
    token = CancellationToken()
    token.cancel(wait=False)
    with pytest.raises(OperationCancelled):
        setup_api._wait_for_runtime("http://127.0.0.1:11434", timeout=30, cancel=token)


def test_install_failure_reports_command(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(setup_api.shutil, "which", lambda _name: r"C:\winget.exe")

    def _run(command, **_kwargs):
        return subprocess.CompletedProcess(command, 1, "", "boom")

    monkeypatch.setattr(setup_api.subprocess, "run", _run)
    with pytest.raises(SetupError, match="boom") as caught:
        setup_api._install(setup_api.TESSERACT_PACKAGE)
    assert "winget.exe install --id" in str(caught.value)


def _stub_ollama(payload: bytes) -> tuple[ThreadingHTTPServer, dict[str, object]]:
    seen: dict[str, object] = {}

    class _Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802 - http.server naming
            length = int(self.headers.get("Content-Length", 0))
            seen["path"] = self.path
            seen["body"] = json.loads(self.rfile.read(length))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_args) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, seen


def test_pull_model_posts_model_and_reads_success() -> None:
    server, seen = _stub_ollama(b'{"status": "success"}')
    try:
        base = f"http://127.0.0.1:{server.server_port}"
        setup_api._pull_model(base, "nomic-embed-text")
    finally:
        server.shutdown()
        server.server_close()
    assert seen["path"] == "/api/pull"
    assert seen["body"] == {"model": "nomic-embed-text", "stream": False}


def test_pull_model_reports_error_field() -> None:
    server, _seen = _stub_ollama(b'{"error": "no such model"}')
    try:
        base = f"http://127.0.0.1:{server.server_port}"
        with pytest.raises(SetupError, match="no such model"):
            setup_api._pull_model(base, "nomic-embed-text")
    finally:
        server.shutdown()
        server.server_close()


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
        monkeypatch.setattr(page, "_setup_local_ai", lambda **_kwargs: calls.append(True))
        page.offer_setup_on_start()
        page.offer_setup_on_start()
        assert calls == [True]
    finally:
        page.close()

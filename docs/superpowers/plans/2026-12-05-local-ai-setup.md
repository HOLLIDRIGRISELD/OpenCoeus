# Local AI Setup Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give OpenCoeus one in-app action that installs/pulls whatever local AI capability is missing, offered at startup and from Settings.

**Architecture:** A new `LocalSetup` service computes a plan (only missing items) and executes it sequentially: winget installs for Ollama/Tesseract on Windows, Ollama `/api/pull` for models. Settings hosts the confirmation + background run; `MainWindow` offers the same check once after the window is shown.

**Tech Stack:** Python 3.11+, `urllib` (Ollama HTTP), `subprocess` (winget), PySide6 (`QMessageBox`, existing `BasePage.run_task`), pytest.

**Spec:** `docs/superpowers/specs/2026-12-05-local-ai-setup-design.md`

## Global Constraints

- No silent installs: every action runs only after the confirmation dialog.
- Windows auto-install only; macOS/Linux steps carry a command string and are not executed.
- Package ids: `Ollama.Ollama`, `UB-Mannheim.TesseractOCR`.
- Use the configured `llm.base_url`, `llm.model`, `embeddings.model`; never hardcode model names in the service.
- No new dependencies.
- Tests must never run winget, Ollama, or network calls.

## Review Focus

- Runtime unreachable but Ollama binary present: plan must show a manual "start Ollama" step, not an install/pull that will fail.
- Ollama reachable but one model present: pull only the missing model.
- `winget` missing or install fails: error names the failing command and its output.
- Tesseract installed by winget but not on this process's PATH: probe must succeed after setup without restart.
- Empty plan (all ready): startup shows no dialog; Settings reports "already ready".

---

### Task 1: `LocalSetup` service

**Files:**
- Create: `app/services/setup.py`
- Test: `tests/test_local_setup.py`

**Interfaces:**
- Consumes: `probe_tesseract()` from `app.processing.ocr`, `validate_loopback_url()` from `app.core.config`.
- Produces:
  - `@dataclass(frozen=True, slots=True) class SetupStep: key: str; label: str; detail: str; model: str | None = None; manual: str | None = None`
  - `class SetupError(RuntimeError)`
  - `class LocalSetup: __init__(self, *, base_url: str, llm_model: str, embedding_model: str) -> None; plan(self) -> list[SetupStep]; run(self, steps: list[SetupStep], progress: Callable[[str], None]) -> None`

- [ ] **Step 1: Write the failing tests**

```python
import pytest

from app.processing.ocr import OcrStatus
from app.services import setup as setup_module
from app.services.setup import LocalSetup, SetupError

def _setup():
    return LocalSetup(
        base_url="http://127.0.0.1:11434",
        llm_model="qwen2.5:3b-instruct",
        embedding_model="nomic-embed-text",
    )

def test_plan_empty_when_everything_ready(monkeypatch):
    monkeypatch.setattr(setup_module, "_tags", lambda _url: {"nomic-embed-text:latest", "qwen2.5:3b-instruct"})
    monkeypatch.setattr(setup_module, "probe_tesseract", lambda: OcrStatus(True, "tesseract 5"))
    assert _setup().plan() == []

def test_plan_pulls_only_missing_model_and_ocr(monkeypatch):
    monkeypatch.setattr(setup_module, "_tags", lambda _url: {"qwen2.5:3b-instruct"})
    monkeypatch.setattr(setup_module, "probe_tesseract", lambda: OcrStatus(False, "missing"))
    monkeypatch.setattr(setup_module, "_winget_available", lambda: True)
    monkeypatch.setattr(setup_module, "_ollama_binary", lambda: "ollama")
    steps = _setup().plan()
    assert [s.key for s in steps] == ["embeddings", "ocr"]
    assert steps[0].model == "nomic-embed-text"
    assert steps[1].manual is None

def test_plan_manual_when_runtime_installed_but_stopped(monkeypatch):
    monkeypatch.setattr(setup_module, "_tags", lambda _url: None)
    monkeypatch.setattr(setup_module, "_ollama_binary", lambda: "ollama")
    monkeypatch.setattr(setup_module, "_winget_available", lambda: True)
    monkeypatch.setattr(setup_module, "probe_tesseract", lambda: OcrStatus(True, "tesseract 5"))
    steps = _setup().plan()
    assert [s.key for s in steps] == ["ollama-start"]
    assert steps[0].manual is not None

def test_plan_installs_runtime_and_both_models(monkeypatch):
    monkeypatch.setattr(setup_module, "_tags", lambda _url: None)
    monkeypatch.setattr(setup_module, "_ollama_binary", lambda: None)
    monkeypatch.setattr(setup_module, "_winget_available", lambda: True)
    monkeypatch.setattr(setup_module, "probe_tesseract", lambda: OcrStatus(True, "tesseract 5"))
    assert [s.key for s in _setup().plan()] == ["ollama", "embeddings", "llm"]

def test_run_reports_progress_in_order(monkeypatch):
    calls = []

    class _Probe:
        available = False

        def __call__(self):
            return OcrStatus(False, "missing")

        def cache_clear(self):
            calls.append(("clear", ""))

    monkeypatch.setattr(setup_module, "_tags", lambda _url: {"nomic-embed-text:latest", "qwen2.5:3b-instruct"})
    monkeypatch.setattr(setup_module, "_winget_available", lambda: True)
    monkeypatch.setattr(setup_module, "probe_tesseract", _Probe())
    monkeypatch.setattr(setup_module, "_install", lambda package: calls.append(("install", package)))
    monkeypatch.setattr(setup_module, "_refresh_tesseract_path", lambda: calls.append(("path", "")))
    steps = _setup().plan()
    progress = []
    _setup().run(steps, progress.append)
    assert calls == [
        ("install", "UB-Mannheim.TesseractOCR"),
        ("path", ""),
        ("clear", ""),
    ]
    assert progress == [steps[0].label + "…"]

def test_run_stops_at_manual_step(monkeypatch):
    step = setup_module.SetupStep("ollama-start", "Start Ollama", "Ollama is not running.", manual="ollama serve")
    with pytest.raises(SetupError, match="ollama serve"):
        _setup().run([step], lambda _text: None)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv\Scripts\python.exe -m pytest tests/test_local_setup.py -q`
Expected: FAIL with `ModuleNotFoundError: app.services.setup`.

- [ ] **Step 3: Implement `app/services/setup.py`**

Module-level helpers below are monkeypatched by tests, so keep the names exact.

```python
OLLAMA_PACKAGE = "Ollama.Ollama"
TESSERACT_PACKAGE = "UB-Mannheim.TesseractOCR"
_TESSERACT_DIRS = (r"C:\Program Files\Tesseract-OCR", r"C:\Program Files (x86)\Tesseract-OCR")

def _tags(base_url: str) -> set[str] | None: ...        # GET /api/tags; None on any failure
def _ollama_binary() -> str | None: ...                # shutil.which("ollama")
def _winget_available() -> bool: ...                   # os.name == "nt" and shutil.which("winget")
def _has_model(names: set[str], wanted: str) -> bool:  # exact or f"{wanted}:latest"
def _install(package_id: str) -> None: ...             # winget install, raise SetupError with output
def _pull_model(base_url: str, model: str) -> None: ...# POST /api/pull {"model", "stream": False}
def _wait_for_runtime(base_url: str) -> bool: ...      # poll _tags every 2s up to 120s
def _refresh_tesseract_path() -> None: ...             # prepend existing dir from _TESSERACT_DIRS to PATH
```

`plan()`:

1. `tags = _tags(self.base_url)`.
2. If `tags is None`:
   - If `_winget_available()` and `_ollama_binary() is None`: append `SetupStep("ollama", "Install Ollama", "Downloads and installs the local runtime (winget).",)` then embedding and LLM pull steps with details `"~275 MB download."` and `"~1.9 GB download."`.
   - Else: append `SetupStep("ollama-start", "Start Ollama", "Ollama is installed but not running.", manual="ollama serve")` and return.
3. If reachable: append a pull step for each model not matched by `_has_model`.
4. If `not probe_tesseract().available`: Windows + winget → `SetupStep("ocr", "Install Tesseract", "Adds OCR for scanned images (winget).")`; otherwise `manual` set to `brew install tesseract` on darwin or `sudo apt install tesseract-ocr` elsewhere.
5. Embedding pull steps use `key="embeddings"`, label `f"Pull embedding model {self.embedding_model}"`; LLM uses `key="llm"`, label `f"Pull language model {self.llm_model}"`; both carry `model=<configured name>`.

`run(steps, progress)`:

```python
for step in steps:
    progress(f"{step.label}…")
    if step.manual is not None:
        raise SetupError(f"{step.detail} Run: {step.manual}")
    if step.key == "ollama":
        _install(OLLAMA_PACKAGE)
        if not _wait_for_runtime(self.base_url):
            raise SetupError("Ollama was installed but its server did not start. Start the Ollama app, then run setup again.")
    elif step.key in {"embeddings", "llm"}:
        _pull_model(self.base_url, step.model or "")
    elif step.key == "ocr":
        _install(TESSERACT_PACKAGE)
        _refresh_tesseract_path()
        probe_tesseract.cache_clear()
```

`_install` runs `[winget, "install", "--id", package_id, "-e", "--silent", "--accept-package-agreements", "--accept-source-agreements"]` with `capture_output=True, text=True, timeout=1800`. On non-zero exit raise `SetupError(f"{package_id} install failed: {stderr or stdout}")`. On `OSError`/`TimeoutExpired` raise `SetupError` with the reason.

`_pull_model` validates the loopback URL with `validate_loopback_url`, POSTs JSON, reads the body, and raises `SetupError` when the response contains an `error` key or the request fails. (`urllib.error.HTTPError` body must be read before raising.)

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv\Scripts\python.exe -m pytest tests/test_local_setup.py -q`
Expected: PASS (6 passed).

- [ ] **Step 5: Commit**

```bash
git add app/services/setup.py tests/test_local_setup.py
git commit -m "feat: add local AI setup service"
```

---

### Task 2: Settings page setup action

**Files:**
- Modify: `app/ui/pages/settings.py`
- Test: `tests/test_local_setup.py` (append)

**Interfaces:**
- Consumes: `LocalSetup`, `SetupStep`, `SetupError` from Task 1; `BasePage.run_task`.
- Produces: `SettingsPage.setup_button: QPushButton`, `SettingsPage.offer_setup_on_start() -> None`, `SettingsPage._setup_local_ai() -> None`.

- [ ] **Step 1: Write the failing test**

```python
import pytest

@pytest.fixture(scope="module")
def qt_app():
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

def test_settings_page_has_setup_button(qt_app, context):
    from app.ui.pages.settings import SettingsPage
    page = SettingsPage(context)
    assert page.setup_button.text() == "Set up missing tools"
    page.close()

def test_offer_setup_on_start_runs_once(qt_app, context, monkeypatch):
    from app.ui.pages.settings import SettingsPage
    page = SettingsPage(context)
    calls = []
    monkeypatch.setattr(page, "_setup_local_ai", lambda: calls.append(True))
    page.offer_setup_on_start()
    page.offer_setup_on_start()
    assert calls == [True]
    page.close()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv\Scripts\python.exe -m pytest tests/test_local_setup.py -q`
Expected: FAIL with `AttributeError: 'SettingsPage' object has no attribute 'setup_button'`.

- [ ] **Step 3: Implement the button and flow**

In `_build_capabilities_card`, add `self.setup_button = QPushButton("Set up missing tools")` after `probe_button`, connected to `self._setup_local_ai`, before the stretch. Add `QMessageBox` to the `PySide6.QtWidgets` import, `FAINT` to the `app.ui.theme` import, and `from app.services.setup import LocalSetup, SetupStep`.

In `__init__`, set `self._setup_offered = False`.

```python
def offer_setup_on_start(self) -> None:
    if self._setup_offered:
        return
    self._setup_offered = True
    self._setup_local_ai()

def _local_setup(self) -> LocalSetup:
    return LocalSetup(
        base_url=self.ctx.settings.llm_base_url,
        llm_model=self.ctx.settings.llm_model,
        embedding_model=self.ctx.settings.embedding_model,
    )

def _setup_local_ai(self) -> None:
    self.setup_button.setEnabled(False)
    self._feedback("Checking missing capabilities…", FAINT)

    def check(_progress, _cancel):
        return self._local_setup().plan()

    def confirmed(steps: object) -> None:
        self.setup_button.setEnabled(True)
        plan = list(steps)  # type: ignore[arg-type]
        if not plan:
            self._feedback("All local capabilities are ready.", GREEN)
            return
        body = "\n".join(f"• {step.label} — {step.detail}" for step in plan)
        answer = QMessageBox.question(
            self,
            "Set up local AI",
            f"OpenCoeus will perform these actions:\n\n{body}\n\nContinue?",
        )
        if answer != QMessageBox.StandardButton.Yes:
            self._feedback("Setup skipped. Use “Set up missing tools” when ready.", AMBER)
            return
        self._run_setup(plan)

    def failed(error: str) -> None:
        self.setup_button.setEnabled(True)
        self._feedback(f"Could not check capabilities: {error}", RED)

    self.run_task(check, label="Capability check", on_done=confirmed, on_failed=failed)

def _run_setup(self, plan: list[SetupStep]) -> None:
    self.setup_button.setEnabled(False)

    def work(progress, _cancel):
        self._local_setup().run(plan, progress)

    def done(_result: object) -> None:
        self.setup_button.setEnabled(True)
        try:
            self.ctx.apply_settings({})
        except Exception as exc:
            self._feedback(f"Setup finished but models could not be reloaded: {exc}", RED)
            return
        self._probe()
        self._feedback("Local AI setup finished.", GREEN)
        self.message.emit("Local AI setup finished.")

    def failed(error: str) -> None:
        self.setup_button.setEnabled(True)
        self._feedback(f"Setup failed: {error}", RED)

    self.run_task(work, label="Local AI setup", on_done=done, on_failed=failed,
                  on_progress=lambda text: self._feedback(str(text), FAINT))
```

Use the existing colour constants (add `FAINT` to the `app.ui.theme` import) and existing imports; add `from app.services.setup import LocalSetup, SetupStep`.

- [ ] **Step 4: Run tests**

Run: `.venv\Scripts\python.exe -m pytest tests/test_local_setup.py tests/test_ui_polish.py tests/test_ui_unification.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add app/ui/pages/settings.py tests/test_local_setup.py
git commit -m "feat: add in-app local AI setup action"
```

---

### Task 3: Offer setup once after startup

**Files:**
- Modify: `app/ui/main_window.py`
- Test: `tests/test_ui_smoke.py`

**Interfaces:**
- Consumes: `SettingsPage.offer_setup_on_start()` from Task 2.
- Produces: no new public API.

- [ ] **Step 1: Write the failing test**

```python
def test_main_window_schedules_setup_offer(qt_app, context, monkeypatch):
    from app.ui.pages.settings import SettingsPage
    calls = []
    monkeypatch.setattr(SettingsPage, "offer_setup_on_start", lambda self: calls.append(True))
    window = MainWindow(context)
    try:
        window._offer_setup()  # direct call: the QTimer is not needed in the assertion
        assert calls == [True]
    finally:
        window.close()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv\Scripts\python.exe -m pytest tests/test_ui_smoke.py::test_main_window_schedules_setup_offer -q`
Expected: FAIL with `AttributeError: 'MainWindow' object has no attribute '_offer_setup'`.

- [ ] **Step 3: Implement**

In `MainWindow.__init__` after `self.navigate("dashboard", force=True)`:

```python
QTimer.singleShot(0, self._offer_setup_if_visible)
```

Add `QTimer` to the `PySide6.QtCore` import and:

```python
def _offer_setup_if_visible(self) -> None:
    if self.isVisible():
        self._offer_setup()

def _offer_setup(self) -> None:
    settings_page = self.pages.get("settings")
    offer = getattr(settings_page, "offer_setup_on_start", None)
    if callable(offer):
        offer()
```

The visibility guard keeps the offer out of headless construction tests, where `singleShot(0)` can fire if an event loop runs before the window is shown.

- [ ] **Step 4: Run tests**

Run: `.venv\Scripts\python.exe -m pytest tests/test_ui_smoke.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add app/ui/main_window.py tests/test_ui_smoke.py
git commit -m "feat: offer local AI setup at startup"
```

---

### Task 4: Document the setup flow

**Files:**
- Modify: `README.md` (Quick start, after the Ollama requirement line)

**Interfaces:**
- Consumes: nothing.
- Produces: nothing.

- [ ] **Step 1: Update the README**

Replace the manual "Required: an Ollama-compatible local runtime…" instruction with a line stating that on first launch OpenCoeus offers to install Ollama/Tesseract (Windows) and pull the configured models, and that the same action lives in Settings → Capabilities → “Set up missing tools”. Keep the manual `ollama pull` command as the fallback for macOS/Linux/offline machines.

- [ ] **Step 2: Verify no broken markdown**

Run: `git diff --check`
Expected: no output.

- [ ] **Step 3: Commit**

```bash
git add README.md
git commit -m "docs: describe the in-app local AI setup"
```

---

## Self-review notes

- Spec coverage: service (Task 1), Settings action + confirmation + rebuild (Task 2), startup offer (Task 3), docs (Task 4). Manual non-Windows commands are covered by the `manual` field.
- `run()` takes the plan computed earlier so the confirmation dialog and execution cannot disagree.
- Types: `SetupStep`, `LocalSetup`, `offer_setup_on_start` names match across tasks.
- Review Focus tests: ready/partial/missing-runtime plans in Task 1; PATH refresh asserted indirectly in `test_run_reports_progress_in_order`; manual-step error in Task 1; one-shot startup in Task 2; scheduling in Task 3.

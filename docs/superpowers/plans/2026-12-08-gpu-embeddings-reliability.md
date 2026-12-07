# GPU embeddings reliability and re-embed Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make every analysis use the GPU semantic embedding model served by local Ollama, and backfill vectors for files that were embedded by the hashing fallback.

**Architecture:** `AppContext` owns one `LocalRuntime`; `EmbeddingEngine` calls `runtime.ensure_started()` once before its first Ollama attempt. A repository query finds files missing vectors for the current model and a service loop fills them through the existing `save_embeddings` path. Naming, classification and folder logic are untouched.

**Tech Stack:** Python 3.11+, SQLAlchemy/SQLite, numpy, Ollama HTTP API, pytest, ruff.

**Spec:** `docs/superpowers/specs/2026-12-08-gpu-embeddings-reliability-design.md`

## Global Constraints

- No CUDA torch, no `sentence-transformers` install, no model or quantization change.
- No change to classification, naming, or folder rules.
- Tests never start a real Ollama server and never touch the network.
- All existing tests and `ruff check app tests` stay green.
- Use `.venv\Scripts\python.exe` for every Python command.

## Review Focus

- Ollama absent or binary missing: analysis must still fall back to hashing, not crash.
- Tray-run Ollama: OpenCoeus must reuse it and must not kill it on exit.
- Re-embed interrupted: rerunning must skip files already filled and resume the rest.
- Files with zero chunks: re-embed must skip them, not raise a chunk/vector mismatch.
- Re-running `ensure_started`: must be idempotent, never spawn a second server.

---

### Task 1: `LocalRuntime.ensure_started` and GPU env

**Files:**
- Modify: `app/intelligence/runtime.py`
- Test: `tests/test_runtime.py` (create)

**Interfaces:**
- Consumes: existing `LocalRuntime.start()`, `LocalRuntime._reachable()`.
- Produces: `LocalRuntime.ensure_started() -> bool`.

- [ ] **Step 1: Write the failing tests**

```python
from app.intelligence.runtime import LocalRuntime


def test_ensure_started_returns_true_without_spawning_when_reachable(monkeypatch):
    runtime = LocalRuntime("http://127.0.0.1:11434")
    started: list[int] = []
    monkeypatch.setattr(runtime, "_reachable", lambda: True)
    monkeypatch.setattr(runtime, "start", lambda: started.append(1))

    assert runtime.ensure_started() is True
    assert started == []


def test_ensure_started_returns_false_when_no_binary(monkeypatch):
    runtime = LocalRuntime("http://127.0.0.1:11434")
    monkeypatch.setattr(runtime, "_reachable", lambda: False)
    monkeypatch.setattr("app.intelligence.runtime._launch_command", lambda: None)

    assert runtime.ensure_started() is False
    assert runtime.process is None
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv\Scripts\python.exe -m pytest tests/test_runtime.py -q`
Expected: FAIL with `AttributeError: 'LocalRuntime' object has no attribute 'ensure_started'`

- [ ] **Step 3: Add `_SERVER_ENV` and `ensure_started`**

In `app/intelligence/runtime.py`, add a module constant near `logger`:

```python
_GPU_ENV = {
    "OLLAMA_FLASH_ATTENTION": "1",
    "OLLAMA_NUM_PARALLEL": "2",
    "OLLAMA_MAX_LOADED_MODELS": "2",
    "OLLAMA_KEEP_ALIVE": "-1",
}
```

Pass `env={**os.environ, **_GPU_ENV}` to the existing `subprocess.Popen` only when the runtime launches the server itself. Add:

```python
    def ensure_started(self) -> bool:
        """Return True when the server answers, starting it once if needed."""

        if self._reachable():
            return True
        self.start()
        return self._reachable()
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv\Scripts\python.exe -m pytest tests/test_runtime.py -q`
Expected: `2 passed`

- [ ] **Step 5: Commit**

```bash
git add app/intelligence/runtime.py tests/test_runtime.py
git commit -m "perf: start local runtime on demand with GPU env"
```

---

### Task 2: `EmbeddingEngine` starts the runtime before backend selection

**Files:**
- Modify: `app/intelligence/embeddings.py`
- Test: `tests/test_runtime.py` (append)

**Interfaces:**
- Consumes: `LocalRuntime.ensure_started() -> bool`.
- Produces: `EmbeddingEngine(..., runtime_starter: Callable[[], bool] | None = None)`.

- [ ] **Step 1: Write the failing test**

```python
import numpy as np

from app.intelligence.embeddings import EmbeddingEngine


class _StubOllamaBackend:
    is_semantic = True

    def __init__(self, base_url: str, model: str, *, timeout: float = 60.0) -> None:
        self.name = model
        self.dimension = 4

    def encode(self, texts):
        return np.ones((len(texts), 4), dtype=np.float32)


def test_embedding_engine_starts_runtime_once_before_ollama(monkeypatch):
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv\Scripts\python.exe -m pytest tests/test_runtime.py::test_embedding_engine_starts_runtime_once_before_ollama -q`
Expected: FAIL with `TypeError: __init__() got an unexpected keyword argument 'runtime_starter'`

- [ ] **Step 3: Add `runtime_starter`**

In `EmbeddingEngine.__init__`, accept `runtime_starter: Callable[[], bool] | None = None`, store it, and add `self._runtime_checked = False`. At the start of the `if self._prefer_transformer:` branch in `_ensure_backend`, before the Ollama attempt:

```python
                if self._ollama_base_url and not self._runtime_checked:
                    self._runtime_checked = True
                    if self._runtime_starter is not None:
                        try:
                            self._runtime_starter()
                        except Exception as exc:  # pragma: no cover - defensive
                            logger.warning("Could not start the local runtime: %s", exc)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv\Scripts\python.exe -m pytest tests/test_runtime.py -q`
Expected: `3 passed`

- [ ] **Step 5: Commit**

```bash
git add app/intelligence/embeddings.py tests/test_runtime.py
git commit -m "perf: wait for local runtime before embedding backend"
```

---

### Task 3: `AppContext` owns the runtime

**Files:**
- Modify: `app/services/context.py`
- Test: `tests/test_runtime.py` (append)

**Interfaces:**
- Consumes: `LocalRuntime.ensure_started`.
- Produces: `AppContext.runtime: LocalRuntime`; `AppContext.close()` stops it.

- [ ] **Step 1: Write the failing test**

```python
from app.core.config import AppConfig
from app.services.context import AppContext


def test_context_owns_and_closes_runtime(tmp_path):
    config = AppConfig(
        data_dir=tmp_path / "data", prefer_transformer=False, enable_llm=False
    )
    ctx = AppContext(config)
    try:
        assert isinstance(ctx.runtime, LocalRuntime)
    finally:
        ctx.close()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv\Scripts\python.exe -m pytest tests/test_runtime.py::test_context_owns_and_closes_runtime -q`
Expected: FAIL with `AttributeError: 'AppContext' object has no attribute 'runtime'`

- [ ] **Step 3: Wire the runtime**

In `app/services/context.py`, import `LocalRuntime`. After `self.settings = SettingsService(...)` create `self.runtime = LocalRuntime(self.settings.llm_base_url)`. Pass `runtime_starter=self.runtime.ensure_started` to `EmbeddingEngine` in both `__init__` and `apply_settings`. In `apply_settings`, stop the previous runtime and create a new one before rebuilding the engine. In `close()`, call `self.runtime.stop()` inside its own `try/except` before disposing the database.

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv\Scripts\python.exe -m pytest tests/test_runtime.py -q`
Expected: `4 passed`

- [ ] **Step 5: Commit**

```bash
git add app/services/context.py tests/test_runtime.py
git commit -m "perf: let the app context own the local runtime"
```

---

### Task 4: GUI drops its own runtime thread

**Files:**
- Modify: `app/ui/app.py`

**Interfaces:**
- Consumes: `AppContext.runtime` lifecycle.
- Produces: unchanged `run()` behavior.

- [ ] **Step 1: Remove the separate runtime startup**

Delete the `threading`, `QTimer` and `LocalRuntime` imports if no longer used. In `_run_locked`, delete the `runtime`/`runtime_thread` block and the `runtime.stop()` / `threading.join` lines in `finally`. Keep the `QThreadPool` drain and `context.close()`.

- [ ] **Step 2: Verify imports and syntax**

Run: `.venv\Scripts\python.exe -m compileall -q app`
Expected: exit code 0.

- [ ] **Step 3: Commit**

```bash
git add app/ui/app.py
git commit -m "refactor: move runtime lifecycle out of the GUI entry"
```

---

### Task 5: Re-embed missing vectors (repository, service, CLI)

**Files:**
- Modify: `app/infrastructure/repositories/analysis.py`
- Modify: `app/services/analysis_service.py`
- Modify: `app/cli.py`
- Test: `tests/test_analysis.py` (append)

**Interfaces:**
- Consumes: `AnalysisRepository.chunks_for`, `save_embeddings`; `AnalysisService._embed`.
- Produces:
  - `AnalysisRepository.files_missing_embeddings(model_name: str, *, limit: int | None = None) -> list[int]`
  - `AnalysisService.reembed_missing(*, limit: int | None = None, progress=None, cancel=None) -> ServiceReport`
  - CLI `opencoeus reembed [--limit N]`

- [ ] **Step 1: Write the failing test**

```python
import numpy as np


class _StubEmbeddingBackend:
    is_semantic = True
    name = "stub-reembed"
    dimension = 8

    def encode(self, texts):
        return np.ones((len(texts), 8), dtype=np.float32)


def test_reembed_fills_missing_vectors(context, analysed_library):
    context.analysis._embeddings._backend = _StubEmbeddingBackend()
    missing = context.analyses.files_missing_embeddings("stub-reembed")
    assert len(missing) == 4
    expected = sum(len(context.analyses.chunks_for(fid)) for fid in missing)

    report = context.analysis.reembed_missing()

    assert report.processed == 4
    assert report.failed == 0
    assert context.analyses.files_missing_embeddings("stub-reembed") == []
    assert context.analyses.count_embeddings("stub-reembed") == expected
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv\Scripts\python.exe -m pytest tests/test_analysis.py::test_reembed_fills_missing_vectors -q`
Expected: FAIL with `AttributeError: 'AnalysisRepository' object has no attribute 'files_missing_embeddings'`

- [ ] **Step 3: Implement the repository query**

In `AnalysisRepository`, import `exists` from `sqlalchemy` alongside the existing helpers and add:

```python
    def files_missing_embeddings(
        self, model_name: str, *, limit: int | None = None
    ) -> list[int]:
        """Return files with chunks but no vector row for ``model_name``."""

        missing = ~exists(
            select(EmbeddingBlob.id).where(
                EmbeddingBlob.chunk_id == DocumentChunkRecord.id,
                EmbeddingBlob.model_name == model_name,
            )
        )
        statement = (
            select(DocumentChunkRecord.file_id)
            .where(missing)
            .distinct()
            .order_by(DocumentChunkRecord.file_id)
        )
        if limit is not None:
            statement = statement.limit(limit)
        with self._db.session() as session:
            return [int(file_id) for file_id in session.scalars(statement)]
```

- [ ] **Step 4: Run test to verify it still fails on the service**

Run: `.venv\Scripts\python.exe -m pytest tests/test_analysis.py::test_reembed_fills_missing_vectors -q`
Expected: FAIL with `AttributeError: 'AnalysisService' object has no attribute 'reembed_missing'`

- [ ] **Step 5: Implement `AnalysisService.reembed_missing`**

```python
    def reembed_missing(
        self,
        *,
        limit: int | None = None,
        progress: ProgressCallback | None = None,
        cancel: CancellationToken | None = None,
    ) -> ServiceReport:
        """Fill vectors for files that lack them for the current model."""

        started = time.perf_counter()
        model_name = self._embeddings.model_name
        file_ids = self._analyses.files_missing_embeddings(model_name, limit=limit)
        report = ServiceReport(total=len(file_ids))
        for index, file_id in enumerate(file_ids, start=1):
            if cancel is not None:
                cancel.raise_if_cancelled()
            chunks = self._analyses.chunks_for(file_id)
            if not chunks:
                report.skipped += 1
                continue
            vectors = self._embed(file_id, chunks)
            if not vectors:
                report.failed += 1
                continue
            try:
                self._analyses.save_embeddings(file_id, model_name, vectors)
            except DatabaseError as exc:
                report.failed += 1
                report.errors.append((str(file_id), str(exc)))
                continue
            report.processed += 1
            emit(
                progress,
                "reembed",
                index,
                len(file_ids),
                f"Re-embedded {index} of {len(file_ids)}",
            )
        report.duration_seconds = round(time.perf_counter() - started, 3)
        return report
```

- [ ] **Step 6: Run test to verify it passes**

Run: `.venv\Scripts\python.exe -m pytest tests/test_analysis.py::test_reembed_fills_missing_vectors -q`
Expected: PASS

- [ ] **Step 7: Add the CLI command**

In `app/cli.py`, add:

```python
def cmd_reembed(args: argparse.Namespace, ctx: AppContext) -> int:
    report = ctx.analysis.reembed_missing(limit=args.limit)
    print(f"Re-embedded {report.processed} file(s); {report.failed} failed.")
    return 0 if report.failed == 0 else 1
```

Register under `build_parser`:

```python
    reembed = sub.add_parser("reembed", help="Fill missing vectors for the current model.")
    reembed.add_argument("--limit", type=int, default=None)
    reembed.set_defaults(handler=cmd_reembed)
```

Place it next to `clusters`.

- [ ] **Step 8: Run the full suite and linter**

Run: `.venv\Scripts\python.exe -m pytest -q --no-header` followed by `.venv\Scripts\python.exe -m ruff check app tests`
Expected: all tests pass, `All checks passed!`

- [ ] **Step 9: Commit**

```bash
git add app/infrastructure/repositories/analysis.py app/services/analysis_service.py app/cli.py tests/test_analysis.py
git commit -m "feat: add reembed command for missing vectors"
```

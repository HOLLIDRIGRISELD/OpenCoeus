# GPU embeddings reliability and one-time re-embed (short design)

## Intent
Make analysis always use the GPU semantic embedding model that local Ollama
already serves, and upgrade vectors that were produced by the CPU/hash fallback
during an earlier run. Naming and folder rules are not touched, so rename and
path quality can only stay the same or improve.

## Why (measured on this machine)
- GPU is already used when Ollama is up: `nomic-embed-text` (137M, F16) sits
  fully in VRAM on the GTX 1660 Ti (6 GB, ~1 GB used).
- `AppContext` and `MainWindow` are built, and the dashboard probes
  capabilities, before `LocalRuntime` starts. A failed probe locks
  `EmbeddingEngine` to the hashing fallback for the rest of the process.
- Only the GUI starts Ollama, and only when `enable_llm` is true. The CLI never
  starts it.
- Current database: 747 analysed files, 22,897 chunks, 18,903 hash vectors vs
  3,994 nomic vectors. **631 files have only hash vectors.**
- `torch` is CPU-only and `sentence-transformers` is not installed; Ollama is
  the only GPU path.

## Goals
- The first embedding use waits for, or starts, Ollama, so the backend is
  semantic instead of silently hashing.
- One command re-embeds files that have chunks but no vectors for the current
  model.
- Same classification, naming, and folder logic. Works in GUI and CLI.

## Non-goals
- CUDA torch or sentence-transformers.
- Changing embedding model, quantization, or prompts.
- Overlapping embedding with extraction (approach B, deferred).
- A GUI button for re-embedding.

## Approaches
- **A (picked): reliable GPU + re-embed.** Start the runtime on demand before
  backend selection; add a re-embed pass. Small diff, no quality risk.
- **B: A plus pipeline overlap.** Embed/classify on a worker while the next
  file extracts. Bigger rewrite of the analysis loop; deferred.
- **C: CUDA torch + sentence-transformers.** ~3 GB download, slower per batch
  than Ollama, fights Ollama for 6 GB VRAM. Rejected.

## Design
1. `LocalRuntime`
   - Add idempotent `ensure_started() -> bool`: return True when reachable,
     otherwise start and wait for readiness (existing `start` loop).
   - When OpenCoeus launches the server itself, pass GPU-oriented env:
     `OLLAMA_FLASH_ATTENTION=1`, `OLLAMA_NUM_PARALLEL=2`,
     `OLLAMA_MAX_LOADED_MODELS=2`, `OLLAMA_KEEP_ALIVE=-1`. A server already
     running (for example the tray app) is reused and never restarted.
2. `AppContext`
   - Own `self.runtime = LocalRuntime(settings.llm_base_url)`.
   - Pass `runtime_starter=self.runtime.ensure_started` to `EmbeddingEngine` in
     `__init__` and `apply_settings`.
   - `close()` stops the runtime (it only stops a process it started).
3. `EmbeddingEngine`
   - Optional `runtime_starter` argument. In `_ensure_backend`, before the first
     Ollama attempt, call it once when `prefer_transformer` and an Ollama URL are
     configured. Failure keeps the existing hashing fallback.
4. `app/ui/app.py`
   - Drop the separate runtime thread and its `QTimer` start; the context now
     owns the runtime lifecycle. Startup stays non-blocking because the start
     happens on first embedding probe/search/analysis.
5. Re-embed
   - `AnalysisRepository.files_missing_embeddings(model_name, limit)` returns
     files that have chunks but no vector row for that model.
   - `AnalysisService.reembed_missing(limit, progress, cancel) -> ServiceReport`
     loads chunk text, encodes through the current backend, and calls the
     existing `save_embeddings` per file.
   - CLI `reembed [--limit N]` prints a summary.
   - Stale hash rows are left in place; nothing is deleted.

## Constraints and risks
- A cold CLI start that needs embeddings may wait a few seconds for Ollama; when
  Ollama is absent the current fallback still applies.
- `ensure_started` env only affects a server OpenCoeus launches; a user-run tray
  server keeps its own environment.
- Re-embed is additive writes. It is safe to interrupt but will resume from the
  remaining missing files on the next run.

## Left to the builder
- Exact GPU env list and re-embed batch/limit defaults.
- Whether to log a one-time warning when the hashing fallback is selected.

## Verification
- `ensure_started` is idempotent and does not spawn a second server.
- `EmbeddingEngine` calls the starter before its first Ollama attempt.
- `reembed_missing` fills vectors for a hash-only file using a stub backend.
- Full suite and `ruff` stay green; re-embed on a copy of the real database
  shrinks "files missing current-model vectors" to zero.

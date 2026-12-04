# Local AI setup on first run — design

Date: 2026-12-05
Status: approved 2026-12-05

## Intent

Make the "Local capabilities" card go from "required missing" to "all ready" without
leaving the app, and make that work after the repository is cloned onto another PC.

Today the app detects what is missing but offers no action: the embedding model
(`nomic-embed-text`) must be pulled with the Ollama CLI and Tesseract must be
installed by hand. On a fresh clone, the LLM model may be missing too, and Ollama
itself may not be installed.

## Goals

- One in-app action, reached from Settings and offered once at startup, that:
  - installs Ollama if it is not present (Windows, via winget);
  - pulls the configured embedding and language models that are missing;
  - installs Tesseract (Windows, via winget);
  - reports progress and the exact failing command when a step fails.
- Never install or download anything without an explicit confirmation dialog that
  lists every action and its approximate download size.
- Re-probe and rebuild the model services after a successful setup, so the card
  flips to "all ready" without restarting the app.

## Non-goals

- Installing Python or the project's Python dependencies; that stays in the README.
- Silent/unattended installs, or bypassing UAC.
- Automatic installation on macOS/Linux. Those platforms get the command to run,
  copied into the setup dialog; automatic install there is a later change.
- Choosing different models; setup uses the models already configured in settings.

## Approaches considered

- **A — in-app setup with consent (chosen).** A service runs the missing steps in a
  background task; Settings and the startup check both call it. Works after a clone
  because it repairs whatever the new machine lacks. Trade-off: needs network and,
  on Windows, one or two UAC prompts.
- **B — bootstrap scripts only.** Simpler to write and fully offline-friendly, but
  the user has to leave the app and run a script, which does not satisfy "when the
  app runs".
- **C — silent install on first launch.** Best-looking first run, but downloads
  gigabytes and installs system software without consent. Rejected.

## Design

### Service: `app/services/setup.py`

`LocalSetup` takes the configured `llm_base_url`, `llm_model` and `embedding_model`.

- `plan() -> list[SetupStep]` inspects only what is missing, in this order:
  1. Ollama reachable (`GET /api/tags`) or binary on PATH → otherwise "install Ollama".
  2. configured embedding model absent from the tag list → "pull model".
  3. configured LLM model absent → "pull model".
  4. `probe_tesseract()` unavailable → "install Tesseract".
  Each step carries a human label and a download-size hint.
- `run(progress)` executes the steps sequentially and calls `progress(text)` before
  each one.
  - Models: `POST /api/pull` with `{"model": ..., "stream": false}` and a long
    timeout. This is local HTTP only, so it reuses the loopback URL validation.
  - Ollama/Tesseract on Windows: `winget install --id <id> -e --silent
    --accept-package-agreements --accept-source-agreements`, captured output, long
    timeout. Package ids: `Ollama.Ollama`, `UB-Mannheim.TesseractOCR`.
  - After installing Tesseract, clear `probe_tesseract`'s cache and add the default
    `C:\Program Files\Tesseract-OCR` directory to this process's PATH so the new
    binary is visible without a restart.
  - After installing Ollama, poll `/api/tags` briefly; if the server is still down,
    report that the user must start Ollama.
  - On macOS/Linux, steps that need installation are returned as manual commands
    instead of being run.
- Failure of one step stops the run and reports which step and which command failed.

### UI

- **Settings → Capabilities:** a `Set up missing tools` button next to `Probe models`.
  It closes over the plan, shows a confirmation dialog listing the actions, then runs
  `LocalSetup.run` with `BasePage.run_task`. Progress goes to the existing feedback
  label/status bar. On success: clear the Tesseract probe cache, call
  `context.apply_settings({})` to rebuild the embedding/LLM clients, and re-probe.
- **Startup:** after the window is shown, the Settings page checks the plan in the
  background. If anything is missing, it shows the same confirmation dialog once per
  launch (Yes → run setup; No → leave the card as-is). No dialog when everything is
  ready. The check never blocks window construction.

### Tests

- Unit tests for `LocalSetup.plan` with fake probes (all missing, partially missing,
  all ready) and for `run` ordering/failure reporting, using a fake runner and a
  local HTTP stub for `/api/pull`. No real installs in tests.
- A widget test that the settings page always shows the button and offers setup
  once per launch (no dialogs opened in tests).

## Risks and open calls

- Windows UAC: winget may raise a prompt while the app shows a background task.
  Accepted; the dialog tells the user to approve it.
- Download volume: LLM ~1.9 GB, embedding ~275 MB, Tesseract ~100 MB. The
  confirmation dialog states this per step.
- Network required; failures are reported with the command output, not swallowed.
- Non-Windows automatic install is out of scope for this change (manual command shown).
- A user who declines the startup prompt is asked again on the next launch; the
  Settings button is always available.

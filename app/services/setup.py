"""Detect and install the local AI capabilities OpenCoeus depends on.

The plan contains only what is missing. Execution is explicit and sequential:
Windows installs go through winget, models are pulled through the local Ollama
HTTP API, and platforms without an automatic installer receive a command to run
instead of being modified silently.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from app.core.config import validate_loopback_url
from app.core.progress import CancellationToken, OperationCancelled
from app.processing.ocr import probe_tesseract

OLLAMA_PACKAGE = "Ollama.Ollama"
TESSERACT_PACKAGE = "UB-Mannheim.TesseractOCR"

_PROBE_TIMEOUT_SECONDS = 5.0
_INSTALL_TIMEOUT_SECONDS = 1800.0
_PULL_TIMEOUT_SECONDS = 1800.0
_RUNTIME_WAIT_SECONDS = 120.0
_MAX_RESPONSE_BYTES = 1_000_000


@dataclass(frozen=True, slots=True)
class SetupStep:
    """One missing capability and how to obtain it."""

    key: str
    label: str
    detail: str
    model: str | None = None
    manual: str | None = None


class SetupError(RuntimeError):
    """A setup step failed or requires a manual action."""


def _tags(base_url: str) -> set[str] | None:
    """Return installed model names, or ``None`` when the runtime is unreachable."""

    if validate_loopback_url(base_url):
        return None
    try:
        with urllib.request.urlopen(
            f"{base_url.rstrip('/')}/api/tags", timeout=_PROBE_TIMEOUT_SECONDS
        ) as response:
            raw = response.read(_MAX_RESPONSE_BYTES)
        data = json.loads(raw.decode("utf-8"))
    except Exception:
        return None
    models = data.get("models") if isinstance(data, dict) else None
    if not isinstance(models, list):
        return None
    return {str(item.get("name", "")) for item in models if isinstance(item, dict)}


def _ollama_binary() -> str | None:
    return shutil.which("ollama")


def _winget_available() -> bool:
    return os.name == "nt" and shutil.which("winget") is not None


def _has_model(names: set[str], wanted: str) -> bool:
    return wanted in names or f"{wanted}:latest" in names


def _install(package_id: str) -> None:
    winget = shutil.which("winget")
    if winget is None:
        raise SetupError(
            f"{package_id} needs to be installed manually: winget is not available."
        )
    command = [
        winget,
        "install",
        "--id",
        package_id,
        "-e",
        "--silent",
        "--accept-package-agreements",
        "--accept-source-agreements",
    ]
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=_INSTALL_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SetupError(f"Installing {package_id} failed: {exc}") from exc
    if completed.returncode != 0:
        output = (completed.stderr or completed.stdout).strip()
        reason = output or f"winget returned {completed.returncode}"
        # winget returns "No available upgrade found"/"No newer package versions..." when already installed.
        low = reason.lower()
        if "no available upgrade" in low or "no newer package versions" in low or "found an existing package" in low:
            return
        raise SetupError(
            f"Installing {package_id} failed:\n{' '.join(command)}\n{reason}"
        )


def _pull_model(base_url: str, model: str) -> None:
    problem = validate_loopback_url(base_url)
    if problem:
        raise SetupError(problem)
    payload = json.dumps({"model": model, "stream": False}).encode("utf-8")
    request = urllib.request.Request(
        f"{base_url.rstrip('/')}/api/pull",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=_PULL_TIMEOUT_SECONDS) as response:
            raw = response.read(_MAX_RESPONSE_BYTES)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace").strip()
        raise SetupError(f"Pulling {model} failed: {detail or exc}") from exc
    except (OSError, ValueError) as exc:
        raise SetupError(f"Pulling {model} failed: {exc}") from exc
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError as exc:
        raise SetupError(f"Pulling {model} returned an unreadable response.") from exc
    if isinstance(data, dict) and data.get("error"):
        raise SetupError(f"Pulling {model} failed: {data['error']}")


def _wait_for_runtime(
    base_url: str,
    timeout: float = _RUNTIME_WAIT_SECONDS,
    *,
    cancel: CancellationToken | None = None,
    progress: Callable[[str], None] | None = None,
) -> bool:
    deadline = time.monotonic() + timeout
    announced = False
    while time.monotonic() < deadline:
        if _tags(base_url) is not None:
            return True
        if cancel is not None and cancel.cancelled:
            raise OperationCancelled()
        if progress is not None and not announced:
            progress("Waiting for the local runtime to start…")
            announced = True
        time.sleep(0.5)
    return False


def _tesseract_candidates() -> tuple[str, ...]:
    roots = (
        os.environ.get("PROGRAMW6432"),
        os.environ.get("PROGRAMFILES"),
        os.environ.get("PROGRAMFILES(X86)"),
    )
    directories = [
        os.path.join(root, "Tesseract-OCR") for root in roots if root
    ]
    local = os.environ.get("LOCALAPPDATA")
    if local:
        directories.append(os.path.join(local, "Programs", "Tesseract-OCR"))
    return tuple(dict.fromkeys(directories))


def _refresh_tesseract_path() -> None:
    """Make a freshly installed Tesseract visible without restarting the app."""

    for directory in _tesseract_candidates():
        if Path(directory, "tesseract.exe").is_file():
            current = os.environ.get("PATH", "")
            if directory not in current.split(os.pathsep):
                os.environ["PATH"] = directory + os.pathsep + current
            return


def _manual_ollama_command() -> str:
    if sys.platform == "darwin":
        return "brew install ollama"
    if os.name == "nt":
        return "Install Ollama from https://ollama.com/download/windows"
    return "curl -fsSL https://ollama.com/install.sh | sh"


def _manual_ocr_command() -> str:
    if sys.platform == "darwin":
        return "brew install tesseract"
    if os.name == "nt":
        return "Install Tesseract from https://github.com/UB-Mannheim/tesseract/wiki"
    return "sudo apt install tesseract-ocr"


class LocalSetup:
    """Plan and execute the missing local capabilities."""

    def __init__(self, *, base_url: str, llm_model: str, embedding_model: str) -> None:
        self.base_url = base_url
        self.llm_model = llm_model
        self.embedding_model = embedding_model

    def plan(self, *, wait_seconds: float = 0.0) -> list[SetupStep]:
        """Return the steps needed to reach a fully ready machine.

        ``wait_seconds`` only matters at startup: OpenCoeus spawns its own
        runtime a moment after the window appears, so an immediate probe would
        wrongly report the installed-but-starting runtime as missing.
        """

        steps: list[SetupStep] = []
        tags = _tags(self.base_url)
        if (
            tags is None
            and wait_seconds > 0
            and _ollama_binary() is not None
            and _wait_for_runtime(self.base_url, timeout=wait_seconds)
        ):
            tags = _tags(self.base_url)

        if tags is None:
            if _ollama_binary() is not None:
                steps.append(
                    SetupStep(
                        "ollama-start",
                        "Start Ollama",
                        "Ollama is installed but not running.",
                        manual="ollama serve",
                    )
                )
            elif _winget_available():
                steps.append(
                    SetupStep(
                        "ollama",
                        "Install Ollama",
                        "Downloads and installs the local runtime (winget).",
                    )
                )
                steps.append(self._pull_step("embeddings", self.embedding_model))
                steps.append(self._pull_step("llm", self.llm_model))
            else:
                steps.append(
                    SetupStep(
                        "ollama",
                        "Install Ollama",
                        "Install the local runtime, then run setup again.",
                        manual=_manual_ollama_command(),
                    )
                )
        else:
            if not _has_model(tags, self.embedding_model):
                steps.append(self._pull_step("embeddings", self.embedding_model))
            if not _has_model(tags, self.llm_model):
                steps.append(self._pull_step("llm", self.llm_model))

        if not probe_tesseract().available:
            if _winget_available():
                steps.append(
                    SetupStep(
                        "ocr",
                        "Install Tesseract",
                        "Adds OCR for scanned images (~100 MB, winget).",
                    )
                )
            else:
                steps.append(
                    SetupStep(
                        "ocr",
                        "Install Tesseract",
                        "OCR for scanned images is unavailable.",
                        manual=_manual_ocr_command(),
                    )
                )
        return steps

    @staticmethod
    def _pull_step(key: str, model: str) -> SetupStep:
        if key == "embeddings":
            return SetupStep(
                key,
                f"Pull embedding model {model}",
                "~275 MB download.",
                model=model,
            )
        return SetupStep(
            key,
            f"Pull language model {model}",
            "~1.9 GB download.",
            model=model,
        )

    def run(
        self,
        steps: Sequence[SetupStep],
        progress: Callable[[str], None],
        *,
        cancel: CancellationToken | None = None,
    ) -> None:
        # shortcut: a running winget or model pull cannot be interrupted mid-call;
        # cancellation is honoured between steps and while waiting for the runtime.
        for step in steps:
            if cancel is not None and cancel.cancelled:
                raise OperationCancelled()
            progress(f"{step.label}…")
            if step.manual is not None:
                raise SetupError(f"{step.detail} Run: {step.manual}")
            if step.key == "ollama":
                _install(OLLAMA_PACKAGE)
                if not _wait_for_runtime(
                    self.base_url, cancel=cancel, progress=progress
                ):
                    raise SetupError(
                        "Ollama was installed but its server did not start. "
                        "Start the Ollama app, then run setup again."
                    )
            elif step.key in {"embeddings", "llm"}:
                if not step.model:
                    raise SetupError(f"{step.label}: no model is configured.")
                _pull_model(self.base_url, step.model)
            elif step.key == "ocr":
                _install(TESSERACT_PACKAGE)
                _refresh_tesseract_path()
                probe_tesseract.cache_clear()
                if not probe_tesseract().available:
                    raise SetupError(
                        "Tesseract was installed but is not available yet. "
                        "Restart OpenCoeus and run setup again."
                    )


__all__ = ["SetupError", "SetupStep", "LocalSetup"]

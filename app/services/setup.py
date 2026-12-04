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
from app.processing.ocr import probe_tesseract

OLLAMA_PACKAGE = "Ollama.Ollama"
TESSERACT_PACKAGE = "UB-Mannheim.TesseractOCR"

_TESSERACT_DIRS = (
    r"C:\Program Files\Tesseract-OCR",
    r"C:\Program Files (x86)\Tesseract-OCR",
)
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
            text=True,
            timeout=_INSTALL_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SetupError(f"Installing {package_id} failed: {exc}") from exc
    if completed.returncode != 0:
        output = (completed.stderr or completed.stdout).strip()
        reason = output or f"winget returned {completed.returncode}"
        raise SetupError(f"Installing {package_id} failed: {reason}")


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


def _wait_for_runtime(base_url: str) -> bool:
    deadline = time.monotonic() + _RUNTIME_WAIT_SECONDS
    while time.monotonic() < deadline:
        if _tags(base_url) is not None:
            return True
        time.sleep(2)
    return False


def _refresh_tesseract_path() -> None:
    """Make a freshly installed Tesseract visible without restarting the app."""

    for directory in _TESSERACT_DIRS:
        if Path(directory, "tesseract.exe").is_file():
            current = os.environ.get("PATH", "")
            if directory not in current.split(os.pathsep):
                os.environ["PATH"] = directory + os.pathsep + current
            return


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

    def plan(self) -> list[SetupStep]:
        steps: list[SetupStep] = []
        tags = _tags(self.base_url)

        if tags is None:
            if _winget_available() and _ollama_binary() is None:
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
                        "ollama-start",
                        "Start Ollama",
                        "Ollama is installed but not running.",
                        manual="ollama serve",
                    )
                )
                return steps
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
                        "Adds OCR for scanned images (winget).",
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

    def run(self, steps: Sequence[SetupStep], progress: Callable[[str], None]) -> None:
        for step in steps:
            progress(f"{step.label}…")
            if step.manual is not None:
                raise SetupError(f"{step.detail} Run: {step.manual}")
            if step.key == "ollama":
                _install(OLLAMA_PACKAGE)
                if not _wait_for_runtime(self.base_url):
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


__all__ = ["SetupError", "SetupStep", "LocalSetup"]

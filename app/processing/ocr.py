"""Local OCR support through the Tesseract command-line tool.

OpenCoeus uses Tesseract directly instead of depending on the optional
``pytesseract`` wrapper: both need the same binary, and the command-line path
works on every machine where the capability probe reports Tesseract as ready.
All work stays local and every call is bounded by a timeout.
"""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from functools import lru_cache

from app.core.exceptions import ExtractionError

_DEFAULT_TIMEOUT_SECONDS = 30.0
_PROBE_TIMEOUT_SECONDS = 5.0


@dataclass(frozen=True, slots=True)
class OcrStatus:
    """Result of probing the local OCR engine."""

    available: bool
    detail: str
    languages: tuple[str, ...] = ()


@lru_cache(maxsize=1)
def probe_tesseract() -> OcrStatus:
    """Return whether Tesseract can be used for OCR on this machine."""

    binary = shutil.which("tesseract")
    if not binary:
        return OcrStatus(False, "Tesseract binary is not installed.")
    try:
        version = subprocess.run(
            [binary, "--version"],
            capture_output=True,
            timeout=_PROBE_TIMEOUT_SECONDS,
            check=True,
        )
        languages = subprocess.run(
            [binary, "--list-langs"],
            capture_output=True,
            timeout=_PROBE_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return OcrStatus(False, f"Tesseract is installed but could not be started: {exc}")
    first_line = version.stdout.decode("utf-8", "replace").splitlines()[0].strip()
    names = tuple(
        line.strip()
        for line in languages.stdout.decode("utf-8", "replace").splitlines()[1:]
        if line.strip()
    )
    language_detail = f"; languages: {', '.join(names)}" if names else ""
    return OcrStatus(True, f"{first_line}{language_detail}", names)


def ocr_text(path: str, *, timeout: float = _DEFAULT_TIMEOUT_SECONDS) -> str:
    """Extract text from an image with the local Tesseract binary."""

    binary = shutil.which("tesseract")
    if not binary:
        raise ExtractionError("Tesseract binary is not installed.")
    try:
        completed = subprocess.run(
            [binary, path, "stdout"],
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ExtractionError(f"OCR failed for {path}: {exc}") from exc
    if completed.returncode != 0:
        message = completed.stderr.decode("utf-8", "replace").strip()
        raise ExtractionError(f"OCR failed for {path}: {message or 'unknown error'}")
    return completed.stdout.decode("utf-8", "replace").strip()


__all__ = ["OcrStatus", "ocr_text", "probe_tesseract"]

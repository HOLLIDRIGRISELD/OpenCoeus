"""Structured, rotating file logging plus concise console output."""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from contextlib import suppress
from logging.handlers import RotatingFileHandler
from pathlib import Path

_CONFIGURED = False
_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
_LOG_FILTER: "_SensitivePathFilter | None" = None
_DRIVE_PREFIX = re.compile(r"(?i)\b[A-Z]:\\")
_UNC_PREFIX = re.compile(r"\\\\[^\\\s]+\\[^\\\s]+\\")


class _SensitivePathFilter(logging.Filter):
    """Redact identifying filesystem prefixes from log messages.

    Logs are useful for diagnosis, but they should not become a plaintext index
    of everything the user keeps on their machine.
    """

    def __init__(self, roots: Mapping[str, str] | None = None) -> None:
        super().__init__()
        self._roots: list[tuple[str, str]] = []
        for prefix, token in (roots or {}).items():
            self.add_root(prefix, token)

    def add_root(self, prefix: object, token: str) -> None:
        text = str(prefix or "")
        if not text:
            return
        self._roots = [item for item in self._roots if item[0] != text]
        self._roots.append((text, token))
        self._roots.sort(key=lambda item: len(item[0]), reverse=True)

    def _redact(self, value: object) -> object:
        if isinstance(value, Path):
            value = str(value)
        if not isinstance(value, str):
            return value
        for prefix, token in self._roots:
            value = value.replace(prefix, token)
        value = _DRIVE_PREFIX.sub("\\\\", value)
        return _UNC_PREFIX.sub(r"\\\\<unc>\\", value)

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = self._redact(record.msg)
        if record.args:
            record.args = tuple(self._redact(arg) for arg in record.args)
        return True


def configure_logging(
    log_dir: Path,
    level: str = "INFO",
    sensitive_paths: Mapping[str, str] | None = None,
) -> None:
    """Configure root logging once per process.

    Args:
        log_dir: Directory for ``opencoeus.log``.
        level: Logging level name (e.g. ``INFO``).
        sensitive_paths: Extra path prefixes to redact, mapped to their token.
    """

    global _CONFIGURED, _LOG_FILTER
    if _CONFIGURED:
        return

    log_dir.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    root.setLevel(getattr(logging, level.upper(), logging.INFO))

    formatter = logging.Formatter(_FORMAT)
    roots = {str(Path.home()): "~", str(log_dir.parent): "<data>"}
    roots.update(sensitive_paths or {})
    _LOG_FILTER = _SensitivePathFilter(roots)

    file_handler = RotatingFileHandler(
        log_dir / "opencoeus.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8"
    )
    with suppress(OSError):
        (log_dir / "opencoeus.log").chmod(0o600)
    file_handler.setFormatter(formatter)
    file_handler.addFilter(_LOG_FILTER)
    root.addHandler(file_handler)

    console = logging.StreamHandler()
    console.setFormatter(formatter)
    console.setLevel(logging.WARNING)
    console.addFilter(_LOG_FILTER)
    root.addHandler(console)

    _CONFIGURED = True


def register_sensitive_path(prefix: object, token: str) -> None:
    """Add a path prefix to redact from logs once logging is configured."""

    if _LOG_FILTER is not None:
        _LOG_FILTER.add_root(prefix, token)


def get_logger(name: str) -> logging.Logger:
    """Return a module logger."""

    return logging.getLogger(name)

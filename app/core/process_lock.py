"""Cross-process advisory lock for state shared by GUI and CLI processes."""

from __future__ import annotations

import os
import threading
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import BinaryIO

from app.core.exceptions import OperationConflictError

if os.name == "nt":
    import msvcrt
else:  # pragma: no cover - non-Windows hosts
    import fcntl

DATA_LOCK_NAME = "organisation.lock"
APP_LOCK_NAME = "app.lock"


class ProcessLock:
    """Non-blocking advisory lock backed by one byte in a shared file."""

    _state_lock = threading.Lock()
    _active: dict[str, tuple[BinaryIO, int]] = {}

    def __init__(self, path: Path) -> None:
        self._path = Path(path)

    @contextmanager
    def locked(self) -> Iterator[None]:
        """Hold the lock for the duration of the context, or fail immediately."""

        key = os.path.abspath(os.fspath(self._path))
        with self._state_lock:
            active = self._active.get(key)
            if active is not None:
                handle, depth = active
                self._active[key] = (handle, depth + 1)
                nested = True
            else:
                nested = False

        if nested:
            try:
                yield
            finally:
                with self._state_lock:
                    handle, depth = self._active[key]
                    if depth <= 1:
                        self._active.pop(key, None)
                    else:
                        self._active[key] = (handle, depth - 1)
            return

        self._path.parent.mkdir(parents=True, exist_ok=True)
        handle = self._path.open("a+b")
        acquired = False
        try:
            handle.seek(0)
            try:
                self._acquire(handle.fileno())
            except OSError as exc:
                raise OperationConflictError(
                    "Another OpenCoeus process is using this data. Wait and try again.",
                    user_message="Another OpenCoeus process is using this data. Wait and try again.",
                ) from exc
            acquired = True
            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                handle.write(b"0")
                handle.flush()
            with self._state_lock:
                self._active[key] = (handle, 1)
            try:
                yield
            finally:
                with self._state_lock:
                    self._active.pop(key, None)
                self._release(handle.fileno())
                acquired = False
        finally:
            if acquired:
                with suppress(OSError):
                    self._release(handle.fileno())
            handle.close()

    @staticmethod
    def _acquire(file_descriptor: int) -> None:
        if os.name == "nt":
            msvcrt.locking(file_descriptor, msvcrt.LK_NBLCK, 1)
        else:  # pragma: no cover - non-Windows hosts
            fcntl.flock(file_descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)

    @staticmethod
    def _release(file_descriptor: int) -> None:
        if os.name == "nt":
            # msvcrt locks the byte at the current file position, so rewind
            # before unlocking the byte acquired at offset 0.
            os.lseek(file_descriptor, 0, os.SEEK_SET)
            msvcrt.locking(file_descriptor, msvcrt.LK_UNLCK, 1)
        else:  # pragma: no cover - non-Windows hosts
            fcntl.flock(file_descriptor, fcntl.LOCK_UN)


__all__ = ["APP_LOCK_NAME", "DATA_LOCK_NAME", "ProcessLock"]

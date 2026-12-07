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
    """Non-blocking advisory lock backed by one byte in a shared file.

    Re-entrant for the thread that already holds it. A different thread in the
    same process is a conflict, not a nested call, because the lock protects
    shared filesystem state.
    """

    _state_lock = threading.Lock()
    _thread_locks: dict[str, threading.Lock] = {}
    _local = threading.local()

    def __init__(self, path: Path) -> None:
        self._path = Path(path)

    def _depths(self) -> dict[str, int]:
        depths: dict[str, int] | None = getattr(self._local, "depths", None)
        if depths is None:
            depths = {}
            self._local.depths = depths
        return depths

    @contextmanager
    def locked(self) -> Iterator[None]:
        """Hold the lock for the duration of the context, or fail immediately."""

        key = os.path.abspath(os.fspath(self._path))
        depths = self._depths()
        if depths.get(key, 0):
            depths[key] += 1
            try:
                yield
            finally:
                depths[key] -= 1
                if depths[key] == 0:
                    depths.pop(key, None)
            return

        with self._state_lock:
            thread_lock = self._thread_locks.setdefault(key, threading.Lock())
        if not thread_lock.acquire(blocking=False):
            raise OperationConflictError(
                "Another OpenCoeus process is using this data. Wait and try again.",
                user_message="Another OpenCoeus process is using this data. Wait and try again.",
            )

        handle: BinaryIO | None = None
        acquired = False
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            handle = self._path.open("a+b")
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
            depths[key] = 1
            try:
                yield
            finally:
                depths.pop(key, None)
                with suppress(OSError):
                    self._release(handle.fileno())
                acquired = False
        finally:
            if handle is not None:
                if acquired:
                    with suppress(OSError):
                        self._release(handle.fileno())
                handle.close()
            thread_lock.release()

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

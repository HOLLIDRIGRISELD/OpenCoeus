"""Cross-process lock: reentrant for one thread, conflict for another."""

from __future__ import annotations

import threading
from pathlib import Path

import pytest

from app.core.exceptions import OperationConflictError
from app.core.process_lock import ProcessLock


def test_lock_is_reentrant_and_reusable(tmp_path: Path) -> None:
    lock = ProcessLock(tmp_path / "app.lock")
    with lock.locked(), lock.locked():
        pass
    with lock.locked():
        pass


def test_second_thread_is_a_conflict(tmp_path: Path) -> None:
    lock = ProcessLock(tmp_path / "app.lock")
    holding = threading.Event()
    release = threading.Event()

    def hold() -> None:
        with lock.locked():
            holding.set()
            release.wait(timeout=5)

    thread = threading.Thread(target=hold)
    thread.start()
    assert holding.wait(timeout=5)
    try:
        with pytest.raises(OperationConflictError), lock.locked():
            pass
    finally:
        release.set()
        thread.join(timeout=5)

"""Cross-process lock lifecycle."""

from __future__ import annotations

from pathlib import Path

from app.core.process_lock import ProcessLock


def test_lock_releases_and_can_be_reacquired(tmp_path: Path) -> None:
    lock_path = tmp_path / "app.lock"
    with ProcessLock(lock_path).locked():
        pass
    with ProcessLock(lock_path).locked():
        pass
    assert lock_path.read_bytes() == b"0"

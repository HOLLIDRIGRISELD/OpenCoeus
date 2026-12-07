"""Polling file watch service (no hard watchdog dependency)."""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path


@dataclass(slots=True)
class WatchEvent:
    kind: str  # created|modified|deleted
    path: Path


class WatchService:
    def __init__(
        self,
        root: Path,
        *,
        excluded_names: set[str] | None = None,
        should_ignore: Callable[[Path], bool] | None = None,
    ) -> None:
        self.root = Path(root)
        self._excluded_names = {n.lower() for n in (excluded_names or set())}
        self._should_ignore = should_ignore
        self._seen: dict[str, tuple[int, int]] = {}
        self._snapshotted = False

    def snapshot(self) -> None:
        self._seen = self._scan()
        self._snapshotted = True

    def _ignored(self, path: Path) -> bool:
        parts = {p.lower() for p in path.parts}
        if parts & self._excluded_names:
            return True
        return bool(self._should_ignore and self._should_ignore(path))

    def _scan(self) -> dict[str, tuple[int, int]]:
        out: dict[str, tuple[int, int]] = {}
        if not self.root.exists():
            return out

        def walk(directory: Path) -> None:
            try:
                entries = os.scandir(directory)
            except OSError:
                return
            with entries:
                for entry in entries:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            # Prune excluded trees instead of walking then discarding.
                            if self._excluded_names & {
                                part.lower() for part in Path(entry.path).parts
                            }:
                                continue
                            walk(Path(entry.path))
                        elif entry.is_file():
                            path = Path(entry.path)
                            if self._ignored(path):
                                continue
                            st = entry.stat()
                            out[str(path)] = (int(st.st_mtime_ns), int(st.st_size))
                    except OSError:
                        continue

        walk(self.root)
        return out

    def poll(self) -> list[WatchEvent]:
        current = self._scan()
        events: list[WatchEvent] = []
        old_keys = set(self._seen)
        new_keys = set(current)
        for k in sorted(new_keys - old_keys):
            events.append(WatchEvent("created", Path(k)))
        for k in sorted(old_keys - new_keys):
            events.append(WatchEvent("deleted", Path(k)))
        for k in sorted(old_keys & new_keys):
            if current[k] != self._seen[k]:
                events.append(WatchEvent("modified", Path(k)))
        self._seen = current
        return events

    def watch(
        self,
        *,
        interval: float = 2.0,
        debounce: float = 1.0,
        max_cycles: int | None = None,
        on_events: Callable[[list[WatchEvent]], None] | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> int:
        """Poll loop; returns number of cycles. Review-queue-only by itself (caller decides actions)."""
        if not self._snapshotted:
            self.snapshot()
        cycles = 0
        pending: dict[str, WatchEvent] = {}
        last_emit = 0.0
        while max_cycles is None or cycles < max_cycles:
            if should_stop and should_stop():
                break
            for ev in self.poll():
                pending[str(ev.path)] = ev
            now = time.monotonic()
            if pending and (now - last_emit) >= debounce:
                events = list(pending.values())
                pending.clear()
                last_emit = now
                if on_events:
                    on_events(events)
            cycles += 1
            if max_cycles is None or cycles < max_cycles:
                time.sleep(max(0.05, interval))
        if pending and on_events:
            on_events(list(pending.values()))
        return cycles

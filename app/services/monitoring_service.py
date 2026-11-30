"""Incremental, polling-based library monitoring.

The monitor deliberately detects filesystem changes and delegates all writes to
the existing scanning and analysis services.  It never moves or renames a file,
so the review-and-approval boundary remains intact when a watched folder
changes outside OpenCoeus.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from app.core.progress import CancellationToken, ProgressCallback
from app.domain.models import ScannedFile
from app.infrastructure.repositories.files import FileRepository
from app.processing.scanner import FileScanner
from app.services.analysis_service import AnalysisReport, AnalysisService
from app.services.scanning_service import ScanningService, ScanReport

FileSignature = tuple[int, datetime]


@dataclass(frozen=True, slots=True)
class FileChange:
    """One observed change to a file inside a monitored root."""

    path: Path
    kind: str


@dataclass(slots=True)
class MonitorReport:
    """Result of one incremental monitor poll."""

    root: Path
    changes: list[FileChange] = field(default_factory=list)
    scan: ScanReport | None = None
    analysis: AnalysisReport | None = None
    initialised: bool = False

    @property
    def created(self) -> int:
        return sum(change.kind == "created" for change in self.changes)

    @property
    def modified(self) -> int:
        return sum(change.kind == "modified" for change in self.changes)

    @property
    def deleted(self) -> int:
        return sum(change.kind == "deleted" for change in self.changes)

    @property
    def changed(self) -> bool:
        return bool(self.changes)


class MonitoringService:
    """Detect changes and feed them through the existing safe pipeline.

    Polling uses only the standard library and works consistently on Linux,
    macOS and Windows.  A later native watcher can be introduced behind this
    same service API without changing the UI or CLI.
    """

    def __init__(
        self,
        scanning: ScanningService,
        analysis: AnalysisService,
        files: FileRepository,
    ) -> None:
        self._scanning = scanning
        self._analysis = analysis
        self._files = files
        self._snapshots: dict[Path, dict[Path, FileSignature]] = {}

    def poll_once(
        self,
        root: Path,
        *,
        analyse: bool = False,
        use_llm: bool = False,
        initial_scan: bool = True,
        progress: ProgressCallback | None = None,
        cancel: CancellationToken | None = None,
    ) -> MonitorReport:
        """Detect and register one generation of changes below ``root``.

        The first poll establishes a baseline and, by default, performs the
        same read-only registration as a normal scan. Later polls only trigger
        a scan when a created or modified file is observed. Deleted files are
        marked unavailable, preserving their audit and analysis history.
        """

        resolved = Path(root).expanduser().resolve()
        current = self._snapshot(resolved, cancel=cancel)
        previous = self._snapshots.get(resolved)
        report = MonitorReport(root=resolved)

        if previous is None:
            self._snapshots[resolved] = current
            report.initialised = True
            if initial_scan:
                report.scan = self._scanning.scan(
                    resolved, progress=progress, cancel=cancel
                )
                if analyse:
                    report.analysis = self._analysis.analyse_pending(
                        use_llm=use_llm, progress=progress, cancel=cancel
                    )
            return report

        created = sorted(current.keys() - previous.keys())
        deleted = sorted(previous.keys() - current.keys())
        modified = sorted(
            path for path in current.keys() & previous.keys() if current[path] != previous[path]
        )
        report.changes = [
            *(FileChange(path, "created") for path in created),
            *(FileChange(path, "modified") for path in modified),
            *(FileChange(path, "deleted") for path in deleted),
        ]
        self._snapshots[resolved] = current

        for path in deleted:
            file_id = self._files.find_by_path(path)
            if file_id is not None:
                self._files.mark_missing(file_id)

        if created or modified:
            report.scan = self._scanning.scan(resolved, progress=progress, cancel=cancel)
            if analyse:
                report.analysis = self._analysis.analyse_pending(
                    use_llm=use_llm, progress=progress, cancel=cancel
                )
        return report

    def watch(
        self,
        root: Path,
        *,
        interval_seconds: float = 2.0,
        analyse: bool = False,
        use_llm: bool = False,
        once: bool = False,
        progress: ProgressCallback | None = None,
        cancel: CancellationToken | None = None,
    ) -> Iterator[MonitorReport]:
        """Yield the initial poll and subsequent reports until cancelled."""

        if interval_seconds <= 0:
            raise ValueError("interval_seconds must be greater than zero")
        stop_event = cancel.event if cancel is not None else threading.Event()
        while True:
            if cancel is not None:
                cancel.raise_if_cancelled()
            yield self.poll_once(
                root,
                analyse=analyse,
                use_llm=use_llm,
                progress=progress,
                cancel=cancel,
            )
            if once:
                return
            stop_event.wait(interval_seconds)

    def _snapshot(
        self, root: Path, *, cancel: CancellationToken | None
    ) -> dict[Path, FileSignature]:
        options = self._scanning.scan_options(include_unsupported=False)
        scanner = FileScanner(options)
        snapshot: dict[Path, FileSignature] = {}
        for scanned in scanner.scan(root, cancel_event=cancel.event if cancel else None):
            snapshot[scanned.path] = self._signature(scanned)
        return snapshot

    @staticmethod
    def _signature(scanned: ScannedFile) -> FileSignature:
        """Return a cheap change detector from metadata the scanner already read.

        A second ``stat`` would race with deletion or rename between scanning
        and signature capture. The scanner rehashes before trust, so the
        microsecond-resolution timestamp is sufficient for change detection.
        """

        return scanned.size, scanned.modified_at


__all__ = ["FileChange", "MonitorReport", "MonitoringService"]

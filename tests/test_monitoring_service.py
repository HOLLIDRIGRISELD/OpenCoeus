"""Tests for incremental library monitoring."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from app.core.constants import STATUS_UNAVAILABLE
from app.domain.models import ScannedFile
from app.services.monitoring_service import MonitoringService


def test_first_poll_establishes_a_baseline(context, sample_library: Path) -> None:
    report = context.monitoring.poll_once(sample_library)

    assert report.initialised is True
    assert report.changed is False
    assert report.scan is not None
    assert report.scan.created == 4


def test_poll_detects_created_modified_and_deleted_files(
    context, sample_library: Path
) -> None:
    context.monitoring.poll_once(sample_library)

    modified = sample_library / "Downloads" / "invoice_acme_2024.txt"
    deleted = sample_library / "Documents" / "bank_statement_march.txt"
    created = sample_library / "Projects" / "new_note.txt"
    modified_id = context.files.find_by_path(modified)
    deleted_id = context.files.find_by_path(deleted)
    assert modified_id is not None
    assert deleted_id is not None

    modified.write_text("INVOICE\n\nRevised total: 1,750.00\n", encoding="utf-8")
    deleted.unlink()
    created.write_text("A newly added document.", encoding="utf-8")

    report = context.monitoring.poll_once(sample_library)

    assert (report.created, report.modified, report.deleted) == (1, 1, 1)
    assert report.scan is not None
    assert report.scan.created == 1
    deleted_summary = context.files.get_summary(deleted_id)
    assert deleted_summary is not None
    assert deleted_summary.status == STATUS_UNAVAILABLE


def test_monitor_uses_the_active_scan_options(
    config, context, sample_library: Path
) -> None:
    config.excluded_directories = (*config.excluded_directories, "Private")
    ignored = sample_library / "Private" / "secret.txt"
    ignored.parent.mkdir(parents=True, exist_ok=True)
    ignored.write_text("Private material.", encoding="utf-8")

    first = context.monitoring.poll_once(sample_library)

    assert first.scan is not None
    assert first.scan.discovered == 4
    assert context.files.find_by_path(ignored) is None

    ignored.write_text("Changed private material.", encoding="utf-8")
    second = context.monitoring.poll_once(sample_library)

    assert second.changed is False
    assert second.scan is None


def test_signature_uses_scanner_metadata_without_stating_the_file(tmp_path: Path) -> None:
    modified_at = datetime(2024, 1, 1, tzinfo=UTC)
    scanned = ScannedFile(
        path=tmp_path / "gone.txt",
        relative_path=Path("gone.txt"),
        filename="gone.txt",
        extension=".txt",
        size=12,
        modified_at=modified_at,
    )

    assert MonitoringService._signature(scanned) == (12, modified_at)

"""Scanning registers files once, ignores junk directories and records hashes."""

from __future__ import annotations

from pathlib import Path

from app.processing.scanner import FileScanner, ScanOptions
from app.services.context import AppContext
from tests.conftest import write_text


def test_scanner_skips_excluded_directories(tmp_path: Path) -> None:
    write_text(tmp_path / "a.txt", "a")
    write_text(tmp_path / "nested" / "b.md", "b")
    write_text(tmp_path / ".git" / "config", "junk")
    write_text(tmp_path / "node_modules" / "package.json", "junk")

    found = [
        item.relative_path.as_posix()
        for item in FileScanner(
            ScanOptions(supported_extensions={".txt", ".md"}, include_unsupported=False)
        ).scan(tmp_path)
    ]

    assert found == ["a.txt", "nested/b.md"]


def test_scan_registers_hashes_and_sets_root(
    context: AppContext, sample_library: Path
) -> None:
    report = context.scanning.scan(sample_library)

    assert report.created == 4
    assert report.failed == 0
    assert context.settings.organisation_root == sample_library.resolve()

    summaries = context.files.list_summaries()
    assert len(summaries) == 4
    records = [context.files.get_record(summary.id) for summary in summaries]
    assert all(record is not None and len(str(record["hash"])) == 64 for record in records)


def test_rescan_updates_without_duplicates(
    context: AppContext, sample_library: Path
) -> None:
    first = context.scanning.scan(sample_library)
    second = context.scanning.scan(sample_library)

    assert first.created == 4
    assert second.created == 0
    assert second.updated == 4
    assert len(context.files.list_summaries()) == 4

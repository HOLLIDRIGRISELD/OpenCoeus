"""Database bootstrap, FTS, and backup/restore safety."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import func, select, text

from app.core.exceptions import DatabaseError
from app.infrastructure.database import Database
from app.infrastructure.models import Category, File
from app.infrastructure.repositories.settings import SettingsRepository


def _db(tmp_path: Path, name: str = "test.db") -> Database:
    db = Database(f"sqlite:///{tmp_path / name}")
    db.create_schema()
    return db


def test_schema_seeds_categories_and_settings(tmp_path: Path) -> None:
    db = _db(tmp_path)

    assert db.integrity_check() is True
    repo = SettingsRepository(db)
    assert repo.get("app.theme") == "dark"
    assert repo.get_float("search.alpha", 0.0) == pytest.approx(0.4)
    with db.session() as session:
        categories = session.scalar(select(func.count(Category.id)))
    assert categories == 23
    db.dispose()


def test_fts_upsert_search_and_delete(tmp_path: Path) -> None:
    db = _db(tmp_path)
    with db.session() as session:
        record = File(
            original_name="invoice.txt",
            current_name="invoice.txt",
            original_path="/tmp/invoice.txt",
            current_path="/tmp/invoice.txt",
            extension=".txt",
            file_size=10,
            processing_status="analysed",
        )
        session.add(record)
        session.flush()
        file_id = record.id

    db.upsert_fts(file_id, "invoice.txt", "Amount due one thousand", "finance invoice")
    with db.engine.connect() as connection:
        rows = connection.execute(
            text("SELECT rowid FROM file_fts WHERE file_fts MATCH 'invoice'")
        ).all()
    assert [row[0] for row in rows] == [file_id]

    db.delete_fts(file_id)
    with db.engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM file_fts")).scalar_one() == 0
    db.dispose()


def test_backup_and_restore_round_trip(tmp_path: Path) -> None:
    db = _db(tmp_path)
    settings = SettingsRepository(db)
    settings.set("app.theme", "light")
    backup = db.backup(tmp_path / "copy.db")
    settings.set("app.theme", "dark")

    db.restore(backup)

    reopened = Database(f"sqlite:///{tmp_path / 'test.db'}")
    assert SettingsRepository(reopened).get("app.theme") == "light"
    reopened.dispose()
    db.dispose()


def test_backup_refuses_to_overwrite(tmp_path: Path) -> None:
    db = _db(tmp_path)
    existing = tmp_path / "backup.db"
    existing.write_bytes(b"keep this backup")

    with pytest.raises(DatabaseError, match="(?i)exists"):
        db.backup(existing)

    assert existing.read_bytes() == b"keep this backup"
    db.dispose()


def test_restore_rejects_invalid_file_without_touching_live_db(tmp_path: Path) -> None:
    db = _db(tmp_path)
    live = tmp_path / "test.db"
    before = live.read_bytes()
    bad = tmp_path / "not-a-backup.db"
    bad.write_text("this is not a database", encoding="utf-8")

    with pytest.raises(DatabaseError, match="(?i)backup"):
        db.restore(bad)

    assert live.read_bytes() == before
    db.dispose()

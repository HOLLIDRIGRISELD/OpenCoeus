"""Full-text index maintenance.

FTS is kept as an explicit projection of the relational data rather than using
SQLite triggers, because the indexed text combines the filename, extracted
content and AI tags, which live in different tables.
"""

from __future__ import annotations

from sqlalchemy import select

from app.core.logging_config import get_logger
from app.infrastructure.database import Database
from app.infrastructure.models import DocumentContent, File, FileTag, Tag

logger = get_logger(__name__)

REBUILD_BATCH_SIZE = 500


class SearchIndexer:
    """Writes and rebuilds the SQLite FTS5 index."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def index_file(self, file_id: int, *, text: str | None = None) -> None:
        with self._db.session() as session:
            record = session.get(File, file_id)
            if record is None:
                return
            if text is None:
                content = session.scalar(
                    select(DocumentContent).where(DocumentContent.file_id == file_id)
                )
                text = content.text if content else ""
            tags = session.execute(
                select(Tag.name).join(FileTag, FileTag.tag_id == Tag.id).where(FileTag.file_id == file_id)
            ).scalars().all()
            self._db.upsert_fts(
                file_id,
                record.current_name,
                text,
                " ".join(tags),
            )

    def rebuild(self) -> int:
        """Recreate the FTS index for every file. Returns the number indexed."""

        total = 0
        last_id = 0
        while True:
            # One short transaction per batch so a large rebuild never holds the
            # SQLite write lock (or a huge rollback journal) for its whole run.
            with self._db.batch(), self._db.session() as session:
                rows = list(
                    session.execute(
                        select(File.id, File.current_name, DocumentContent.text)
                        .outerjoin(DocumentContent, DocumentContent.file_id == File.id)
                        .where(File.id > last_id)
                        .order_by(File.id)
                        .limit(REBUILD_BATCH_SIZE)
                    ).all()
                )
                if not rows:
                    break
                total += self._write_batch(session, rows)
                last_id = rows[-1][0]
                if len(rows) < REBUILD_BATCH_SIZE:
                    break
        logger.info("Rebuilt FTS index for %d files", total)
        return total

    def _write_batch(self, session, rows: list[tuple[int, str, str | None]]) -> int:  # type: ignore[no-untyped-def]
        file_ids = [file_id for file_id, _, _ in rows]
        tags: dict[int, list[str]] = {}
        for file_id, name in session.execute(
            select(FileTag.file_id, Tag.name)
            .join(Tag, FileTag.tag_id == Tag.id)
            .where(FileTag.file_id.in_(file_ids))
        ):
            tags.setdefault(file_id, []).append(name)
        self._db.upsert_fts_many(
            [
                (file_id, filename, content or "", " ".join(tags.get(file_id, [])))
                for file_id, filename, content in rows
            ]
        )
        return len(rows)

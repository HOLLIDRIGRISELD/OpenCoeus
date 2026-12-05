"""Repository for discovered files and dashboard aggregates."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path

from sqlalchemy import and_, case, func, or_, select, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.core.constants import (
    STATUS_ANALYSED,
    STATUS_ANALYSING,
    STATUS_FAILED,
    STATUS_ORGANISED,
    STATUS_PENDING_REVIEW,
    STATUS_UNAVAILABLE,
)
from app.core.exceptions import DatabaseError
from app.domain.models import DashboardStats, FileSummary, ManifestRow, ScannedFile, utcnow
from app.infrastructure.database import Database
from app.infrastructure.models import (
    DocumentAnalysis,
    File,
    FileMeta,
    FileTag,
    Operation,
    PlanItem,
    Tag,
)
from app.infrastructure.repositories._helpers import category_path_map, iter_chunks

SQLITE_BIND_CHUNK = 500


class FileRepository:
    """CRUD and read queries for the ``files`` table."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def upsert(self, scanned: ScannedFile, *, status: str = "discovered") -> tuple[int, bool]:
        """Insert or refresh one file record discovered at ``scanned.path``."""

        return self.upsert_many([(scanned, status)])[0]

    def upsert_many(
        self, items: Sequence[tuple[ScannedFile, str]]
    ) -> list[tuple[int, bool]]:
        """Insert or refresh a batch of discovered files in one transaction."""

        if not items:
            return []
        now = utcnow()
        with self._db.session() as session:
            result: list[tuple[int, bool]] = []
            for start in range(0, len(items), SQLITE_BIND_CHUNK):
                chunk = items[start : start + SQLITE_BIND_CHUNK]
                paths = [str(scanned.path) for scanned, _ in chunk]
                payload = {
                    str(scanned.path): {
                        "original_name": scanned.filename,
                        "current_name": scanned.filename,
                        "original_path": str(scanned.path),
                        "current_path": str(scanned.path),
                        "extension": scanned.extension,
                        "mime_type": scanned.mime_type,
                        "detected_format": scanned.detected_format,
                        "file_size": scanned.size,
                        "sha256_hash": scanned.sha256,
                        "created_at": scanned.created_at,
                        "modified_at": scanned.modified_at,
                        "last_scanned_at": now,
                        "processing_status": status,
                        "is_available": True,
                    }
                    for scanned, status in chunk
                }
                existing_paths = set(
                    session.scalars(
                        select(File.current_path).where(File.current_path.in_(paths))
                    )
                )
                created = {path: path not in existing_paths for path in paths}
                statement = sqlite_insert(File).values(list(payload.values()))
                excluded = statement.excluded
                changed = or_(
                    File.file_size.is_distinct_from(excluded.file_size),
                    File.modified_at.is_distinct_from(excluded.modified_at),
                    and_(
                        excluded.sha256_hash.is_not(None),
                        File.sha256_hash.is_distinct_from(excluded.sha256_hash),
                    ),
                )
                written = session.execute(
                    statement.on_conflict_do_update(
                        index_elements=["current_path"],
                        set_={
                            "extension": excluded.extension,
                            "mime_type": func.coalesce(excluded.mime_type, File.mime_type),
                            "detected_format": func.coalesce(
                                excluded.detected_format, File.detected_format
                            ),
                            "file_size": excluded.file_size,
                            "sha256_hash": func.coalesce(excluded.sha256_hash, File.sha256_hash),
                            "modified_at": excluded.modified_at,
                            "last_scanned_at": now,
                            "updated_record_at": now,
                            "is_available": True,
                            "processing_status": case(
                                (changed, excluded.processing_status),
                                else_=File.processing_status,
                            ),
                            "last_analysed_at": case((changed, None), else_=File.last_analysed_at),
                        },
                    ).returning(File.id, File.current_path)
                ).all()
                ids = {path: file_id for file_id, path in written}
                result.extend((ids[path], created[path]) for path in paths)
            return result

    def get_summary(self, file_id: int) -> FileSummary | None:
        with self._db.session() as session:
            record = session.get(File, file_id)
            if record is None:
                return None
            analyses, paths, tags = self._summary_maps(session, [record])
            return self._to_summary(record, analyses, paths, tags)

    def list_summaries(
        self,
        *,
        limit: int = 500,
        status: str | None = None,
        extension: str | None = None,
        text_filter: str | None = None,
        order_by: str = "modified",
    ) -> list[FileSummary]:
        """Return summaries for the file table.

        ``text_filter`` is a simple case-insensitive substring match on the
        current filename; deeper content search goes through ``SearchService``.
        """

        with self._db.session() as session:
            stmt = select(File)
            if status:
                stmt = stmt.where(File.processing_status == status)
            if extension:
                stmt = stmt.where(File.extension == extension.lower())
            if text_filter:
                stmt = stmt.where(File.current_name.ilike(f"%{text_filter}%"))
            if order_by == "name":
                stmt = stmt.order_by(File.current_name.collate("NOCASE"))
            elif order_by == "size":
                stmt = stmt.order_by(File.file_size.desc())
            else:
                stmt = stmt.order_by(File.modified_at.desc().nullslast())
            stmt = stmt.limit(limit)
            records = session.scalars(stmt).all()
            analyses, paths, tags = self._summary_maps(session, records)
            return [self._to_summary(record, analyses, paths, tags) for record in records]

    def count_summaries(
        self,
        *,
        status: str | None = None,
        extension: str | None = None,
        text_filter: str | None = None,
    ) -> int:
        """Count file-table rows using the same filters as :meth:`list_summaries`."""

        with self._db.session() as session:
            stmt = select(func.count(File.id))
            if status:
                stmt = stmt.where(File.processing_status == status)
            if extension:
                stmt = stmt.where(File.extension == extension.lower())
            if text_filter:
                stmt = stmt.where(File.current_name.ilike(f"%{text_filter}%"))
            return int(session.scalar(stmt) or 0)

    def claim_ids(self, file_ids: Sequence[int], statuses: Sequence[str]) -> set[int]:
        """Atomically claim the ids still in ``statuses`` for analysis."""

        if not file_ids or not statuses:
            return set()
        claimed: set[int] = set()
        with self._db.session() as session:
            for start in range(0, len(file_ids), SQLITE_BIND_CHUNK):
                chunk = list(file_ids[start : start + SQLITE_BIND_CHUNK])
                rows = session.execute(
                    update(File)
                    .where(File.id.in_(chunk), File.processing_status.in_(statuses))
                    .values(processing_status=STATUS_ANALYSING)
                    .returning(File.id)
                ).all()
                claimed.update(row[0] for row in rows)
        return claimed

    def reset_status(self, current: str, target: str) -> int:
        """Move stale rows from ``current`` back to a retryable status."""

        with self._db.session() as session:
            result = session.execute(
                update(File)
                .where(File.processing_status == current)
                .values(processing_status=target)
            )
            return result.rowcount

    def statuses_for_ids(self, file_ids: Sequence[int]) -> dict[int, str]:
        """Snapshot statuses before a batch claim so cancellation can restore them."""

        statuses: dict[int, str] = {}
        with self._db.session() as session:
            for start in range(0, len(file_ids), SQLITE_BIND_CHUNK):
                chunk = list(file_ids[start : start + SQLITE_BIND_CHUNK])
                rows = session.execute(
                    select(File.id, File.processing_status).where(File.id.in_(chunk))
                ).all()
                statuses.update({file_id: status for file_id, status in rows})
        return statuses

    def restore_statuses(self, statuses: Mapping[int, str]) -> None:
        """Restore snapshots to files that were claimed but never started."""

        if not statuses:
            return
        by_status: dict[str, list[int]] = {}
        for file_id, status in statuses.items():
            by_status.setdefault(status, []).append(file_id)
        with self._db.session() as session:
            for status, ids in by_status.items():
                for start in range(0, len(ids), SQLITE_BIND_CHUNK):
                    chunk = ids[start : start + SQLITE_BIND_CHUNK]
                    session.execute(
                        update(File)
                        .where(
                            File.id.in_(chunk),
                            File.processing_status == STATUS_ANALYSING,
                        )
                        .values(processing_status=status)
                    )

    def _summary_maps(self, session, records: Sequence[File]) -> tuple[dict, dict, dict]:  # type: ignore[no-untyped-def]
        if not records:
            return {}, {}, {}
        file_ids = [record.id for record in records]
        latest_ids = (
            select(func.max(DocumentAnalysis.id).label("id"))
            .where(DocumentAnalysis.file_id.in_(file_ids))
            .group_by(DocumentAnalysis.file_id)
            .subquery()
        )
        analyses = {
            row.file_id: row
            for row in session.scalars(
                select(DocumentAnalysis).join(
                    latest_ids, DocumentAnalysis.id == latest_ids.c.id
                )
            ).all()
        }
        paths = category_path_map(session)
        tags: dict[int, list[str]] = {}
        rows = session.execute(
            select(FileTag.file_id, Tag.name)
            .join(Tag, FileTag.tag_id == Tag.id)
            .where(FileTag.file_id.in_(file_ids))
        )
        for file_id, name in rows:
            tags.setdefault(file_id, []).append(name)
        return analyses, paths, tags

    def _to_summary(
        self,
        record: File,
        analyses: dict,
        paths: dict,
        tags: dict,
    ) -> FileSummary:
        analysis = analyses.get(record.id)
        category = None
        confidence = None
        title = analysis.document_title if analysis else None
        if analysis and analysis.category_id:
            category = paths.get(analysis.category_id)
        if analysis:
            confidence = analysis.confidence_score
        return FileSummary(
            id=record.id,
            name=record.current_name,
            path=record.current_path,
            extension=record.extension or "",
            size=record.file_size,
            modified_at=record.modified_at,
            status=record.processing_status,
            category=category,
            confidence=confidence,
            title=title,
            tags=list(tags.get(record.id, [])),
            is_available=record.is_available,
        )

    def light_records(self, file_ids: Sequence[int]) -> dict[int, dict[str, object]]:
        latest_title = (
            select(DocumentAnalysis.document_title)
            .where(DocumentAnalysis.file_id == File.id)
            .order_by(DocumentAnalysis.id.desc())
            .limit(1)
            .scalar_subquery()
        )
        meta_title = (
            select(FileMeta.title).where(FileMeta.file_id == File.id).scalar_subquery()
        )
        with self._db.session() as session:
            rows = []
            for chunk in iter_chunks(file_ids):
                rows.extend(
                    session.execute(
                        select(
                            File.id,
                            File.current_name,
                            File.current_path,
                            File.extension,
                            File.sha256_hash,
                            File.file_size,
                            File.modified_at,
                            File.detected_format,
                            latest_title.label("analysis_title"),
                            meta_title.label("meta_title"),
                        ).where(File.id.in_(chunk))
                    ).all()
                )
            paths = category_path_map(session)
            categories: dict[int, int | None] = {}
            for chunk in iter_chunks(file_ids):
                for file_id, category_id in session.execute(
                    select(DocumentAnalysis.file_id, DocumentAnalysis.category_id)
                    .where(DocumentAnalysis.file_id.in_(chunk))
                    .order_by(DocumentAnalysis.id)
                ):
                    categories[file_id] = category_id
            return {
                row.id: {
                    "id": row.id,
                    "name": row.current_name,
                    "path": Path(row.current_path),
                    "extension": row.extension or "",
                    "hash": row.sha256_hash,
                    "size": row.file_size,
                    "modified_at": row.modified_at,
                    "detected_format": row.detected_format,
                    "category": paths.get(categories.get(row.id)),
                    "title": row.analysis_title or row.meta_title,
                }
                for row in rows
            }

    def manifest_rows(self) -> Iterator[ManifestRow]:
        """Yield one audit row per file with the newest plan and operation only."""

        def newest(model, column, order):  # type: ignore[no-untyped-def]
            ranked = (
                select(
                    model.file_id.label("file_id"),
                    column.label("value"),
                    func.row_number()
                    .over(partition_by=model.file_id, order_by=order)
                    .label("rank"),
                )
            ).subquery()
            return ranked

        latest_plan = newest(
            PlanItem, PlanItem.action, [PlanItem.plan_id.desc(), PlanItem.id.desc()]
        )
        latest_operation = newest(Operation, Operation.status, [Operation.id.desc()])
        latest_category = newest(
            DocumentAnalysis,
            DocumentAnalysis.category_id,
            [DocumentAnalysis.id.desc()],
        )
        with self._db.session() as session:
            categories = category_path_map(session)
            rows = session.execute(
                select(
                    File.current_path,
                    File.current_name,
                    File.file_size,
                    File.sha256_hash,
                    File.processing_status,
                    File.modified_at,
                    latest_plan.c.value,
                    latest_operation.c.value,
                    latest_category.c.value,
                )
                .outerjoin(
                    latest_plan,
                    and_(latest_plan.c.file_id == File.id, latest_plan.c.rank == 1),
                )
                .outerjoin(
                    latest_operation,
                    and_(
                        latest_operation.c.file_id == File.id,
                        latest_operation.c.rank == 1,
                    ),
                )
                .outerjoin(
                    latest_category,
                    and_(
                        latest_category.c.file_id == File.id,
                        latest_category.c.rank == 1,
                    ),
                )
                .order_by(File.current_path)
            )
            for (
                path,
                name,
                size,
                sha256,
                status,
                modified,
                planned_action,
                operation_status,
                category_id,
            ) in rows:
                yield ManifestRow(
                    path=path,
                    name=name,
                    size_bytes=size,
                    sha256=sha256 or "",
                    status=status,
                    category=categories.get(category_id) or "",
                    modified_at=modified.isoformat() if modified else "",
                    last_planned_action=planned_action or "",
                    last_operation_status=operation_status or "",
                )

    def get_record(self, file_id: int) -> dict[str, object] | None:
        """Return a denormalised record for planning without an open session."""

        with self._db.session() as session:
            record = session.get(File, file_id)
            if record is None:
                return None
            analysis = session.scalars(
                select(DocumentAnalysis)
                .where(DocumentAnalysis.file_id == record.id)
                .order_by(DocumentAnalysis.id.desc())
                .limit(1)
            ).first()
            meta = session.scalar(select(FileMeta).where(FileMeta.file_id == record.id))
            category = None
            category_id = None
            if analysis and analysis.category_id:
                category = category_path_map(session).get(analysis.category_id)
                category_id = analysis.category_id
            return {
                "id": record.id,
                "name": record.current_name,
                "path": Path(record.current_path),
                "extension": record.extension or "",
                "mime_type": record.mime_type,
                "detected_format": record.detected_format,
                "size": record.file_size,
                "status": record.processing_status,
                "hash": record.sha256_hash,
                "category": category,
                "category_id": category_id,
                "confidence": analysis.confidence_score if analysis else None,
                "title": (analysis.document_title if analysis else None) or (meta.title if meta else None),
                "document_type": analysis.document_type if analysis else None,
                "organisation": analysis.organisation if analysis else None,
                "document_date": analysis.document_date if analysis else None,
                "modified_at": record.modified_at,
            }

    def find_by_path(self, path: Path) -> int | None:
        with self._db.session() as session:
            return session.scalar(select(File.id).where(File.current_path == str(path)))

    def find_analysed_duplicate(self, file_id: int, sha256: str) -> int | None:
        """Return the newest analysed file with identical bytes, excluding ``file_id``."""

        if not sha256:
            return None
        with self._db.session() as session:
            return session.scalar(
                select(File.id)
                .join(DocumentAnalysis, DocumentAnalysis.file_id == File.id)
                .where(
                    File.sha256_hash == sha256,
                    File.id != file_id,
                    File.processing_status.in_(
                        [STATUS_ANALYSED, STATUS_ORGANISED, STATUS_PENDING_REVIEW]
                    ),
                )
                .order_by(DocumentAnalysis.id.desc())
                .limit(1)
            )

    def find_analysed_duplicates(
        self, file_ids: Sequence[int], hashes: Mapping[int, str]
    ) -> dict[int, int]:
        """Return one analysed source per distinct non-empty hash in one query."""

        candidates = {file_id: sha256 for file_id, sha256 in hashes.items() if sha256}
        if not candidates:
            return {}
        # Excluding the batch's own ids in SQL would need one bind per file and
        # overflow the parameter limit on large batches, so filter in Python.
        excluded = set(file_ids)
        sources: dict[str, int] = {}
        with self._db.session() as session:
            for chunk in iter_chunks(set(candidates.values())):
                rows = session.execute(
                    select(File.id, File.sha256_hash)
                    .join(DocumentAnalysis, DocumentAnalysis.file_id == File.id)
                    .where(
                        File.sha256_hash.in_(chunk),
                        File.processing_status.in_(
                            [STATUS_ANALYSED, STATUS_ORGANISED, STATUS_PENDING_REVIEW]
                        ),
                    )
                    .order_by(DocumentAnalysis.id.desc())
                ).all()
                for source_id, sha256 in rows:
                    if source_id in excluded:
                        continue
                    sources.setdefault(sha256, source_id)
        return {
            file_id: sources[sha256]
            for file_id, sha256 in candidates.items()
            if sha256 in sources
        }

    def set_hash(self, file_id: int, sha256: str) -> None:
        with self._db.session() as session:
            record = session.get(File, file_id)
            if record is None:
                raise DatabaseError(f"File {file_id} does not exist.")
            record.sha256_hash = sha256

    def update_status(self, file_id: int, status: str, *, analysed: bool = False) -> None:
        with self._db.session() as session:
            record = session.get(File, file_id)
            if record is None:
                raise DatabaseError(f"File {file_id} does not exist.")
            record.processing_status = status
            if analysed:
                record.last_analysed_at = utcnow()

    def update_location(self, file_id: int, path: Path) -> None:
        with self._db.session() as session:
            record = session.get(File, file_id)
            if record is None:
                raise DatabaseError(f"File {file_id} does not exist.")
            stale = session.scalar(
                select(File).where(File.current_path == str(path), File.id != file_id)
            )
            if stale is not None:
                base = f"{stale.current_path} [missing file #{stale.id}]"
                candidate = base
                suffix = 1
                while session.scalar(
                    select(File.id).where(File.current_path == candidate)
                ) is not None:
                    candidate = f"{base}-{suffix}"
                    suffix += 1
                stale.current_path = candidate
                stale.is_available = False
                stale.processing_status = STATUS_UNAVAILABLE
                session.flush()
            record.current_path = str(path)
            record.current_name = path.name

    def mark_missing(self, file_id: int) -> None:
        with self._db.session() as session:
            record = session.get(File, file_id)
            if record is None:
                raise DatabaseError(f"File {file_id} does not exist.")
            record.is_available = False
            record.processing_status = STATUS_UNAVAILABLE

    def ids_by_status(self, statuses: list[str], *, limit: int | None = None) -> list[int]:
        """Return file ids in any of ``statuses`` ordered by path.

        Used by batch pipelines that need a stable, resumable work queue.
        """

        if not statuses:
            return []
        with self._db.session() as session:
            stmt = (
                select(File.id)
                .where(File.processing_status.in_(statuses))
                .order_by(File.current_path)
            )
            if limit is not None:
                stmt = stmt.limit(limit)
            return list(session.scalars(stmt).all())

    def root_candidates(self) -> list[str]:
        """Return the parent directory of every known file (with duplicates).

        Keeping duplicates lets callers count how many files live under each
        parent and pick the most common one as the organisation root.
        """

        with self._db.session() as session:
            paths = session.scalars(select(File.current_path)).all()
        return [str(Path(path).parent) for path in paths]

    def counts(self) -> dict[str, int]:
        with self._db.session() as session:
            rows = session.execute(
                select(File.processing_status, func.count(File.id)).group_by(File.processing_status)
            ).all()
            return {status: count for status, count in rows}

    def stats(self, *, recent_limit: int = 8) -> DashboardStats:
        with self._db.session() as session:
            total = session.scalar(select(func.count(File.id))) or 0
            total_bytes = session.scalar(select(func.coalesce(func.sum(File.file_size), 0))) or 0
            counts = dict(
                session.execute(
                    select(File.processing_status, func.count(File.id)).group_by(File.processing_status)
                ).all()
            )
            duplicates = self._duplicate_count(session)
            categories = self._category_distribution(session)
            operations = self._recent_operations(session, recent_limit)
            return DashboardStats(
                total_files=total,
                total_bytes=int(total_bytes),
                analysed=counts.get(STATUS_ANALYSED, 0),
                pending_review=counts.get(STATUS_PENDING_REVIEW, 0),
                organised=counts.get(STATUS_ORGANISED, 0),
                failed=counts.get(STATUS_FAILED, 0),
                duplicates=duplicates,
                categories=categories,
                recent_operations=operations,
            )

    @staticmethod
    def _duplicate_count(session) -> int:  # type: ignore[no-untyped-def]
        subquery = (
            select(File.sha256_hash)
            .where(File.sha256_hash.is_not(None))
            .group_by(File.sha256_hash)
            .having(func.count(File.id) > 1)
            .subquery()
        )
        return session.scalar(select(func.count()).select_from(subquery)) or 0

    @staticmethod
    def _category_distribution(session) -> dict[str, int]:  # type: ignore[no-untyped-def]
        paths = category_path_map(session)
        rows = session.execute(
            select(DocumentAnalysis.category_id, func.count(DocumentAnalysis.file_id))
            .where(DocumentAnalysis.category_id.is_not(None))
            .group_by(DocumentAnalysis.category_id)
        ).all()
        distribution: dict[str, int] = {}
        for category_id, count in rows:
            label = paths.get(category_id, "Unclassified").split("/")[0]
            distribution[label] = distribution.get(label, 0) + count
        return distribution

    @staticmethod
    def _recent_operations(session, limit: int):  # type: ignore[no-untyped-def]
        from app.domain.models import OperationView

        rows = session.execute(
            select(Operation, File.current_name)
            .join(File, File.id == Operation.file_id)
            .order_by(Operation.id.desc())
            .limit(limit)
        ).all()
        return [
            OperationView(
                id=operation.id,
                file_id=operation.file_id,
                filename=filename,
                operation_type=operation.operation_type,
                source_path=operation.source_path,
                destination_path=operation.destination_path,
                status=operation.status,
                undoable=operation.undoable,
                created_at=operation.created_at,
                completed_at=operation.completed_at,
                error_message=operation.error_message,
            )
            for operation, filename in rows
        ]

    def duplicate_groups(self) -> list[dict[str, object]]:
        """Return groups of files sharing an identical SHA-256 hash.

        One join fetches every duplicate row, including its size, so callers do
        not need a second pass over the file table.
        """

        duplicated = (
            select(File.sha256_hash)
            .where(File.sha256_hash.is_not(None))
            .group_by(File.sha256_hash)
            .having(func.count(File.id) > 1)
        )
        with self._db.session() as session:
            rows = session.execute(
                select(
                    File.sha256_hash,
                    File.id,
                    File.current_name,
                    File.current_path,
                    File.file_size,
                )
                .where(File.sha256_hash.in_(duplicated))
                .order_by(File.sha256_hash, File.current_path)
            ).all()
        grouped: dict[str, list[dict[str, object]]] = {}
        for sha256, file_id, name, path, size in rows:
            grouped.setdefault(sha256, []).append(
                {"id": file_id, "name": name, "path": path, "size": size}
            )
        return [
            {"sha256": sha256, "count": len(files), "files": files}
            for sha256, files in grouped.items()
        ]

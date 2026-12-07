"""Filesystem primitives with a strict no-overwrite guarantee.

The public filesystem APIs cannot promise "move only if the destination does not
exist": ``os.replace`` overwrites, and a check-then-move sequence is racy. These
helpers reserve the destination name with ``O_CREAT | O_EXCL`` first, so a
collision is detected atomically even if another process is writing at the same
time. Cross-device moves fall back to copy → fsync → verify → delete.
"""

from __future__ import annotations

import contextlib
import errno
import os
import re
import shutil
import uuid
from pathlib import Path

from app.core.exceptions import OperationConflictError
from app.core.logging_config import get_logger
from app.processing.hashing import sha256_file

logger = get_logger(__name__)

_TEMPORARY_RE = re.compile(r"^\.opencoeus-[0-9a-f]{32}-(.+)$", re.IGNORECASE)


class HashMismatchError(OSError):
    """The copied file content does not match the source."""


def _fsync_directory(directory: Path) -> None:
    """Flush a directory entry so a new name survives a power loss.

    Windows cannot open a directory for fsync, so the call is a no-op there.
    """

    if os.name == "nt":
        return
    try:
        descriptor = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        os.close(descriptor)


def reserve_path(path: Path) -> None:
    """Atomically claim ``path``.

    Raises:
        OperationConflictError: If the path already exists.
    """

    try:
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise OperationConflictError(f"A file already exists at {path}.") from exc
    else:
        os.close(descriptor)


def release_path(path: Path) -> None:
    """Remove a reservation created by :func:`reserve_path` (best effort)."""

    with contextlib.suppress(OSError):
        path.unlink()


def _rename_case_only(source: Path, destination: Path, expected_hash: str | None) -> None:
    """Rename a file whose destination differs only by case or path spelling.

    On case-insensitive filesystems (Windows, macOS by default) ``beta.txt`` and
    ``Beta.txt`` are the same path, so the normal reserve-then-move sequence
    would report a collision. Moving through a unique temporary name in the same
    directory makes the case change real while preserving the no-overwrite rule.
    """

    temporary = source.with_name(f".opencoeus-{uuid.uuid4().hex}-{source.name}")
    reserve_path(temporary)
    try:
        os.replace(source, temporary)
    except BaseException:
        release_path(temporary)
        raise

    destination_reserved = False
    try:
        reserve_path(destination)
        destination_reserved = True
        os.replace(temporary, destination)
    except BaseException:
        if destination_reserved:
            release_path(destination)
        os.replace(temporary, source)
        raise

    if expected_hash:
        valid, reason = verify_destination(destination, expected_hash=expected_hash)
        if not valid:
            rollback = source.with_name(f".opencoeus-{uuid.uuid4().hex}-{source.name}")
            reserve_path(rollback)
            try:
                os.replace(destination, rollback)
            except BaseException:
                release_path(rollback)
                raise
            try:
                os.replace(rollback, source)
            except BaseException:
                with contextlib.suppress(OSError):
                    os.replace(rollback, destination)
                raise
            raise HashMismatchError(reason or "The renamed file failed verification.")


def recover_orphan_temporaries(directory: Path) -> int:
    """Restore files left behind by an interrupted case-only rename.

    The temporary name carries the original filename, so an orphan can be moved
    back without guessing. Files whose original name already exists are left
    alone: they are not ours to overwrite or delete.
    """

    try:
        entries = list(directory.iterdir())
    except OSError:
        return 0
    recovered = 0
    for candidate in entries:
        match = _TEMPORARY_RE.match(candidate.name)
        if match is None or not candidate.is_file():
            continue
        original = candidate.with_name(match.group(1))
        # Reserve the name atomically: another process may create it between a
        # check and the rename, and this helper must never overwrite.
        try:
            reserve_path(original)
        except OperationConflictError:
            continue
        try:
            os.replace(candidate, original)
        except OSError as exc:
            release_path(original)
            logger.warning("Could not recover interrupted rename %s: %s", candidate, exc)
            continue
        recovered += 1
        logger.warning("Recovered %s from an interrupted rename", original)
    return recovered


def move_no_overwrite(
    source: Path,
    destination: Path,
    *,
    expected_hash: str | None = None,
    verify_copy_hash: bool = True,
) -> None:
    """Move ``source`` to ``destination`` without ever overwriting a file.

    The destination is reserved first. On the same filesystem the move is an
    atomic ``os.replace`` of our own empty placeholder. Across filesystems the
    file is copied, flushed, optionally hash-verified and only then removed from
    the source.

    Raises:
        OperationConflictError: If the destination exists.
        OSError: For permission errors or failed verification.
    """

    source = Path(source)
    destination = Path(destination)
    if str(source) == str(destination):
        return
    if os.path.normcase(str(source)) == os.path.normcase(str(destination)):
        _rename_case_only(source, destination, expected_hash)
        return
    if not source.is_file():
        raise FileNotFoundError(f"Source file not found: {source}")

    reserve_path(destination)
    try:
        os.replace(source, destination)
        return
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            release_path(destination)
            raise

    try:
        # Copy contents with a writable destination handle first. shutil.copy2
        # would apply read-only permissions before we fsync, which then makes
        # opening the copied file for rb+ fail on cross-device moves.
        with source.open("rb") as src, destination.open("wb") as dst:
            shutil.copyfileobj(src, dst)
            dst.flush()
            os.fsync(dst.fileno())
        shutil.copystat(source, destination)
        if verify_copy_hash and expected_hash:
            copied = sha256_file(destination)
            if copied != expected_hash:
                raise HashMismatchError(
                    f"Copied content of {destination.name} does not match the source."
                )
        # The new name must be durable before the source is removed, otherwise a
        # crash between the two leaves neither name on disk.
        _fsync_directory(destination.parent)
        source.unlink()
    except BaseException:
        release_path(destination)
        raise


def verify_destination(
    destination: Path,
    *,
    expected_size: int | None = None,
    expected_hash: str | None = None,
) -> tuple[bool, str | None]:
    """Check size and, when available, the hash of a moved file."""

    if not destination.is_file():
        return False, "The destination file is missing after the move."
    if expected_size is not None and destination.stat().st_size != expected_size:
        return False, "The destination file size does not match the source."
    if expected_hash:
        actual = sha256_file(destination)
        if actual != expected_hash:
            return False, "The destination content hash does not match the source."
    return True, None

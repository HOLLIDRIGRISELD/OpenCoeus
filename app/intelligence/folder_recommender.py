"""Folder destination recommendation.

The engine never invents an arbitrary deep hierarchy. It maps the classification
to a bounded path, reuses existing folders where the case or naming differs, and
reports whether the destination is new.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from app.domain.models import ClassificationResult, FolderSuggestion

_INVALID_FOLDER_CHARS = re.compile(r'[<>:"\\|?*\x00-\x1f]')


class FolderRecommender:
    """Recommends a destination relative to the organisation root.

    Args:
        max_depth: Maximum number of path components beneath the root.
    """

    def __init__(self, max_depth: int = 4) -> None:
        self.max_depth = max(1, max_depth)

    def recommend(
        self,
        *,
        root: Path,
        classification: ClassificationResult,
        existing_folders: set[Path] | None = None,
    ) -> FolderSuggestion:
        parts: list[str] = []
        for part in classification.category_path.split("/"):
            cleaned = part.strip()
            if not cleaned or cleaned in {".", ".."} or _INVALID_FOLDER_CHARS.search(cleaned):
                continue
            parts.append(cleaned)
        parts = parts[: self.max_depth]
        relative = Path(*parts) if parts else Path("Unclassified")

        existing = existing_folders or set()
        reuse = self._match_existing(relative, existing)
        if reuse is not None and _is_safe_relative(reuse):
            relative = reuse
            reuse_note = "Reused an existing folder."
        else:
            reuse_note = "A new destination folder will be created if approved."

        destination = root / relative
        if not _is_contained(root, destination):
            relative = Path("Unclassified")
            destination = root / relative
            reuse_note = "A new destination folder will be created if approved."
        evidence = [
            f"Classification: {classification.category_path}",
            f"Classification confidence: {classification.confidence:.0%}",
            reuse_note,
        ]
        confidence = round(min(0.98, classification.confidence * 0.92), 3)
        explanation = (
            f"Grouped under '{relative.as_posix()}' because the document was classified as "
            f"{classification.category_path}. {reuse_note}"
        )
        return FolderSuggestion(
            relative_destination=relative,
            absolute_destination=destination,
            confidence=confidence,
            explanation=explanation,
            evidence=evidence,
            is_new=reuse is None and not destination.exists(),
        )

    @staticmethod
    def _match_existing(relative: Path, existing: set[Path]) -> Path | None:
        target = relative.as_posix().lower()
        for folder in existing:
            if folder.as_posix().lower() == target:
                return folder
        return None


def _is_safe_relative(relative: Path) -> bool:
    """Return whether ``relative`` stays beneath its base without escaping."""

    return (
        not relative.is_absolute()
        and "." not in relative.parts
        and ".." not in relative.parts
        and not any(part in {"", ".", ".."} for part in relative.parts)
    )


def _is_contained(root: Path, destination: Path) -> bool:
    """Return whether destination resolves beneath root."""

    root_resolved = root.expanduser().resolve(strict=False)
    destination_resolved = destination.expanduser().resolve(strict=False)
    try:
        destination_resolved.relative_to(root_resolved)
    except ValueError:
        return False
    return True


def existing_relative_folders(root: Path, *, limit: int = 5000) -> set[Path]:
    """List directories beneath ``root`` as relative paths.

    Errors (for example a directory deleted mid-scan) are ignored; folder
    recommendation must not fail because one directory is unreadable.
    """

    folders: set[Path] = set()
    try:
        for dirpath, dirnames, _filenames in os.walk(root):
            base = Path(dirpath)
            # Do not follow symlinked directories outside the root.
            dirnames[:] = [name for name in dirnames if not (base / name).is_symlink()]
            for name in dirnames:
                try:
                    folders.add((base / name).relative_to(root))
                except (OSError, ValueError):
                    continue
                if len(folders) >= limit:
                    return folders
    except OSError:
        pass
    return folders

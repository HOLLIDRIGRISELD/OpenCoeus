"""Model-supplied folder validation for :class:`FolderRecommender`."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.domain.models import ClassificationResult
from app.intelligence.folder_recommender import FolderRecommender


def _classification(
    category_path: str = "Finance/Invoices", confidence: float = 0.9
) -> ClassificationResult:
    primary, _, secondary = category_path.partition("/")
    return ClassificationResult(
        primary_category=primary,
        secondary_category=secondary or None,
        category_path=category_path,
        confidence=confidence,
        method="test",
    )


def _recommend(
    root: Path,
    folder: str | None,
    *,
    classification: ClassificationResult | None = None,
    existing: set[Path] | None = None,
    context_confidence: float | None = None,
    max_depth: int = 4,
):
    return FolderRecommender(max_depth=max_depth).recommend(
        root=root,
        classification=classification or _classification(),
        existing_folders=existing or set(),
        suggested_folder=folder,
        context_confidence=context_confidence,
    )


def test_valid_model_folder_is_used(tmp_path: Path) -> None:
    result = _recommend(tmp_path, "Business/Reports")

    assert result.relative_destination == Path("Business/Reports")
    assert any("language model proposed" in item for item in result.evidence)
    assert not result.relative_destination.is_absolute()


@pytest.mark.parametrize(
    "suggested",
    [
        "../Finance",
        "Finance/../../etc",
        "/etc",
        "~/Finance",
        "C:\\Windows",
        "//server/share",
        ".finance/Invoices",
        "Finance/In<valid",
        "Finance/\x01Invoices",
        "",
    ],
)
def test_unsafe_model_folders_fall_back_to_classification(
    tmp_path: Path, suggested: str
) -> None:
    result = _recommend(tmp_path, suggested)

    assert result.relative_destination == Path("Finance/Invoices")
    assert result.absolute_destination == tmp_path / "Finance" / "Invoices"


def test_model_folder_is_truncated_to_max_depth(tmp_path: Path) -> None:
    result = _recommend(tmp_path, "A/B/C/D/E", max_depth=3)

    assert result.relative_destination == Path("A/B/C")


def test_existing_folder_is_reused_case_insensitively(tmp_path: Path) -> None:
    existing = {Path("finance/invoices")}

    result = _recommend(tmp_path, "Finance/Invoices", existing=existing)

    assert result.relative_destination == existing.pop()
    assert result.is_new is False
    assert any("Reused an existing folder" in item for item in result.evidence)


def test_context_confidence_raises_the_folder_confidence(tmp_path: Path) -> None:
    result = _recommend(
        tmp_path,
        "Business/Reports",
        classification=_classification(confidence=0.5),
        context_confidence=0.95,
    )

    assert result.confidence == 0.95


def test_classification_components_cannot_escape_root(tmp_path: Path) -> None:
    classification = _classification("Finance/../Invoices")

    result = _recommend(tmp_path, None, classification=classification)

    assert result.relative_destination == Path("Finance/Invoices")
    assert result.absolute_destination == tmp_path / "Finance" / "Invoices"

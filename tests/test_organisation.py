"""Organisation planning, safe file moves, and undo."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.exceptions import InvalidRecommendationError, OperationConflictError, RecoveryError
from app.domain.enums import ActionType
from app.domain.models import PlannedAction
from app.organisation.fsops import move_no_overwrite
from app.organisation.planner import OrganisationPlanner, PlanEntry
from app.services.context import AppContext
from tests.conftest import file_id_for, write_text


def test_planner_disambiguates_duplicate_targets(tmp_path: Path) -> None:
    root = tmp_path / "library"
    first = write_text(root / "Downloads" / "a.txt", "alpha")
    second = write_text(root / "Downloads" / "b.txt", "beta")

    draft = OrganisationPlanner(low_confidence=0.6).plan(
        root,
        [
            PlanEntry(
                file_id=1,
                source_path=first,
                original_name="a.txt",
                new_name="Alpha.txt",
                relative_folder=Path("Finance"),
                confidence=0.9,
            ),
            PlanEntry(
                file_id=2,
                source_path=second,
                original_name="b.txt",
                new_name="Alpha.txt",
                relative_folder=Path("Finance"),
                confidence=0.4,
            ),
        ],
    )

    assert sorted(action.new_name for action in draft.actions) == ["Alpha 2.txt", "Alpha.txt"]
    assert draft.summary.conflicts == 0
    assert draft.summary.needs_review == 1


def test_planner_blocks_traversal_and_missing_sources(tmp_path: Path) -> None:
    root = tmp_path / "library"
    existing = write_text(root / "a.txt", "alpha")

    draft = OrganisationPlanner().plan(
        root,
        [
            PlanEntry(
                file_id=1,
                source_path=existing,
                original_name="a.txt",
                new_name="Alpha.txt",
                relative_folder=Path("../outside"),
            ),
            PlanEntry(
                file_id=2,
                source_path=root / "missing.txt",
                original_name="missing.txt",
                new_name="Missing.txt",
                relative_folder=Path("Finance"),
            ),
        ],
    )

    messages = " ".join(action.conflict or "" for action in draft.actions)
    assert "escape" in messages or "outside" in messages
    assert "no longer exists" in messages
    assert len(draft.blocked) == 2


def test_move_no_overwrite_never_replaces_existing_file(tmp_path: Path) -> None:
    source = write_text(tmp_path / "a.txt", "new content")
    destination = write_text(tmp_path / "Alpha.txt", "existing content")

    with pytest.raises(OperationConflictError):
        move_no_overwrite(source, destination)

    assert destination.read_text(encoding="utf-8") == "existing content"
    assert source.read_text(encoding="utf-8") == "new content"


def _rename_plan(context: AppContext, root: Path) -> tuple[int, dict[str, Path]]:
    paths = {
        "alpha": root / "Downloads" / "alpha.txt",
        "beta": root / "Downloads" / "beta.txt",
    }
    write_text(paths["alpha"], "alpha content")
    write_text(paths["beta"], "beta content")
    context.scanning.scan(root)
    actions = [
        PlannedAction(
            file_id=file_id_for(context, paths["alpha"]),
            action=ActionType.RENAME_AND_MOVE,
            source_path=paths["alpha"],
            destination_path=root / "Finance" / "Alpha.txt",
            original_name="alpha.txt",
            new_name="Alpha.txt",
            confidence=0.9,
        ),
        PlannedAction(
            file_id=file_id_for(context, paths["beta"]),
            action=ActionType.RENAME,
            source_path=paths["beta"],
            destination_path=root / "Downloads" / "Beta.txt",
            original_name="beta.txt",
            new_name="Beta.txt",
            confidence=0.9,
        ),
    ]
    return context.operations.create_plan(root, actions), paths


def test_execute_requires_approval_then_moves_and_undo_restores(
    context: AppContext, tmp_path: Path
) -> None:
    root = tmp_path / "library"
    plan_id, paths = _rename_plan(context, root)

    with pytest.raises(InvalidRecommendationError):
        context.organisation.execute(plan_id)

    context.organisation.approve(plan_id)
    report = context.organisation.execute(plan_id)

    assert report.failed == []
    assert len(report.completed) == 2
    assert (root / "Finance" / "Alpha.txt").read_text(encoding="utf-8") == "alpha content"
    assert not paths["alpha"].exists()
    assert (root / "Downloads" / "Beta.txt").exists()
    assert context.organisation.plan(plan_id)["status"] == "completed"

    operation = context.recovery.history()[0]
    restored = context.recovery.undo(operation.id)

    assert restored.success is True
    assert Path(operation.source_path).exists()
    assert not Path(operation.destination_path).exists()
    assert context.recovery.operation(operation.id)["status"] == "rolled_back"


def test_undo_refuses_when_original_location_is_occupied(
    context: AppContext, tmp_path: Path
) -> None:
    root = tmp_path / "library"
    plan_id, _ = _rename_plan(context, root)
    context.organisation.approve(plan_id)
    context.organisation.execute(plan_id)
    operation = context.recovery.history()[0]
    original = Path(operation.source_path)
    organised = Path(operation.destination_path)

    write_text(original, "a new file appeared here")

    with pytest.raises(RecoveryError):
        context.recovery.undo(operation.id)

    assert original.exists()
    assert organised.exists()
    assert context.recovery.operation(operation.id)["undoable"] is False

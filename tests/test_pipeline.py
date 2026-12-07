"""Whole pipeline smoke: scan → analyse → plan → approve → execute → search → undo."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.exceptions import InvalidRecommendationError
from app.demo import create_sample_library
from app.services.context import AppContext


@pytest.fixture()
def demo_library(tmp_path: Path) -> Path:
    root = tmp_path / "OpenCoeus-Demo"
    assert len(create_sample_library(root)) == 19
    return root


def test_demo_pipeline_end_to_end(context: AppContext, demo_library: Path) -> None:
    scan = context.scanning.scan(demo_library, include_unsupported=True)
    assert scan.created == 19
    assert scan.unsupported == 1
    assert scan.failed == 0

    analysis = context.analysis.analyse_pending(use_llm=False)
    assert analysis.analysed == 18
    assert analysis.failed == 0

    preview = context.organisation.build_preview()
    assert preview.draft.actions
    assert preview.summary.conflicts == 0

    plan_id = context.organisation.create_plan()
    with pytest.raises(InvalidRecommendationError):
        context.organisation.execute(plan_id)

    context.organisation.approve(plan_id)
    report = context.organisation.execute(plan_id)

    assert report.completed
    assert report.failed == []
    for operation in report.completed:
        assert operation.destination_path.exists()
        assert not operation.source_path.exists()
        assert operation.undoable is True
    assert context.organisation.plan(plan_id)["status"] == "completed"

    found = context.search.search("invoice", mode="hybrid", limit=10)
    assert found.hits
    assert any("Finance" in (hit.category or "") for hit in found.hits)

    operation = context.recovery.undoable()[0]
    restored = context.recovery.undo(operation.id)
    assert restored.success is True
    assert Path(operation.source_path).exists()
    assert not Path(operation.destination_path).exists()

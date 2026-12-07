"""Keyword, semantic and hybrid retrieval."""

from __future__ import annotations

from pathlib import Path

from app.services.context import AppContext
from tests.conftest import file_id_for


def test_keyword_search_finds_invoice(context: AppContext, analysed_library: Path) -> None:
    invoice_id = file_id_for(context, analysed_library / "Downloads" / "invoice_acme_2024.txt")

    response = context.search.search("invoice", mode="keyword", limit=10)

    assert response.hits
    hit = next(hit for hit in response.hits if hit.file_id == invoice_id)
    assert hit.category == "Finance/Invoices"
    assert hit.snippet


def test_semantic_search_finds_invoice(context: AppContext, analysed_library: Path) -> None:
    invoice_id = file_id_for(context, analysed_library / "Downloads" / "invoice_acme_2024.txt")

    response = context.search.search("amount due payment terms", mode="semantic", limit=10)

    assert response.hits
    assert invoice_id in [hit.file_id for hit in response.hits]


def test_hybrid_search_combines_retrievers(context: AppContext, analysed_library: Path) -> None:
    invoice_id = file_id_for(context, analysed_library / "Downloads" / "invoice_acme_2024.txt")

    response = context.search.search("invoice amount due", mode="hybrid", limit=10)

    assert response.hits
    assert invoice_id in [hit.file_id for hit in response.hits[:3]]
    assert any("Reciprocal Rank Fusion" in note for note in response.notes)


def test_search_handles_empty_and_unknown_queries(
    context: AppContext, analysed_library: Path
) -> None:
    assert context.search.search("   ", mode="hybrid").hits == []
    assert context.search.search("zzzznotpresent", mode="keyword").hits == []

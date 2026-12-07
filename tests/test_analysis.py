"""Analysis pipeline and hybrid classification."""

from __future__ import annotations

from pathlib import Path

from app.intelligence.classifier import HybridClassifier
from app.intelligence.llm import LocalLLMClient
from app.services.context import AppContext
from tests.conftest import file_id_for

INVOICE_TEXT = (
    "INVOICE\n\nInvoice number: INV-2024-0042\n"
    "Bill to: Northwind Systems Ltd\nPurchase order: PO-7781\n"
    "Subtotal: 1,250.00\nVAT: 250.00\nAmount due: 1,500.00\n"
    "Payment terms: 30 days. Please remit to the account below.\n"
)

ASSIGNMENT_TEXT = (
    "CS2018 Software Engineering Assignment\n\n"
    "Module code: CS2018. Student ID: 20481922.\n"
    "This coursework submission has a deadline and a marking rubric.\n"
    "Learning outcomes must be demonstrated. Hand in via the portal.\n"
)


def _classifier(context: AppContext) -> HybridClassifier:
    return HybridClassifier(
        context.analyses.category_descriptions(),
        context.embeddings,
        review_threshold=0.6,
    )


def test_analysis_processes_every_scanned_file(
    context: AppContext, sample_library: Path
) -> None:
    context.scanning.scan(sample_library)

    report = context.analysis.analyse_pending(use_llm=False)

    assert report.analysed == 4
    assert report.failed == 0
    invoice_id = file_id_for(context, sample_library / "Downloads" / "invoice_acme_2024.txt")
    assert context.files.get_summary(invoice_id).status == "analysed"


def test_invoice_is_classified_as_finance(context: AppContext) -> None:
    result = _classifier(context).classify(
        INVOICE_TEXT, filename="invoice_2024.txt", extension=".txt"
    )

    assert result.category_path == "Finance/Invoices"
    assert result.confidence > 0.5
    assert result.scores


def test_assignment_is_classified_as_education(context: AppContext) -> None:
    result = _classifier(context).classify(
        ASSIGNMENT_TEXT, filename="assignment_final.txt", extension=".txt"
    )

    assert result.category_path == "Education/Assignments"
    assert result.confidence > 0.5


def test_weak_evidence_routes_document_to_review(context: AppContext) -> None:
    result = _classifier(context).classify(
        "qwerty zxcvbn plmokn", filename="zzz.txt", extension=".txt"
    )

    assert result.needs_review is True
    assert result.confidence <= 0.5


def test_context_memory_round_trip(context: AppContext) -> None:
    context.analyses.record_context_memory(
        kind="folder", key="Finance", value="Finance/Invoices"
    )

    rows = context.analyses.context_memory(kind="folder")

    assert rows[0]["value"] == "Finance/Invoices"


def test_llm_label_pick_is_parsed_and_clamped() -> None:
    client = LocalLLMClient(enabled=True)
    client._request = lambda path, payload=None, **kwargs: {
        "response": '{"category": "Finance/Invoices", "confidence": 5, "reason": "invoice"}'
    }

    result = client.classify_label(
        text="invoice amount due", filename="invoice.txt", allowed=["Finance/Invoices"]
    )

    assert result == {"category": "Finance/Invoices", "confidence": 1.0, "reason": "invoice"}

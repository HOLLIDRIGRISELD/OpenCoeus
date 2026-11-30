"""Decision rule for the optional local language model.

The local model is an expensive, advisory tie-breaker rather than the primary
analysis path.  Deterministic extraction and hybrid classification must have
identified a genuinely uncertain result before document content is submitted
to it.  The availability probe is deliberately last because it opens a local
network connection.
"""

from __future__ import annotations

from collections.abc import Callable

from app.core.constants import LLM_UNCERTAIN_CONFIDENCE, UNCERTAIN_MARGIN
from app.domain.models import ClassificationResult

MIN_LLM_TEXT_LENGTH = 80


def should_use_llm(
    *,
    classification: ClassificationResult,
    title_supported: bool,
    text_length: int,
    available: bool | Callable[[], bool],
) -> bool:
    """Return whether the local model should be consulted.

    A verified title does not settle an uncertain category, so it does not
    prevent an LLM tie-break. ``available`` may be a value or a lazy probe;
    the probe is called only after every cheap deterministic gate has passed.
    """

    if text_length < MIN_LLM_TEXT_LENGTH:
        return False
    uncertain = (
        classification.needs_review
        or classification.confidence < LLM_UNCERTAIN_CONFIDENCE
        or classification.margin < UNCERTAIN_MARGIN
    )
    if not uncertain:
        return False
    if callable(available):
        return bool(available())
    return bool(available)

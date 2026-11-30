"""Decision rule for the local language model.

The model is consulted for every document that has enough text whenever a
runtime is available. Its output is still advisory: it can supply a title,
type, organisation or date, and it can only break a genuinely inconclusive
category tie. The availability probe is last so it is never reached for empty
or trivially short files.
"""

from __future__ import annotations

from collections.abc import Callable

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

    Every document with usable text is sent to the model when a runtime is
    available, including documents that already have a verified title. The
    category tie-break inside ``_apply_llm`` remains conservative, so a weak
    model answer cannot replace strong hybrid evidence. ``available`` may be a
    value or a lazy probe; the probe is called only after the length check.
    """

    if text_length < MIN_LLM_TEXT_LENGTH:
        return False
    if callable(available):
        return bool(available())
    return bool(available)

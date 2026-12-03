"""Decision rule for the required local language model.

The local model is now the context engine for every document with content: it
contributes titles, names, category choice and folder placement. The only cheap
gate is whether there is any context worth sending; availability is checked
lazily because it opens a local network connection.
"""

from __future__ import annotations

from collections.abc import Callable

MIN_LLM_TEXT_LENGTH = 1


def should_use_llm(
    *,
    classification: object,
    title_supported: bool,
    text_length: int,
    available: bool | Callable[[], bool],
) -> bool:
    """Return whether the local model should be consulted.

    ``classification`` and ``title_supported`` are accepted for callers that
    used the previous advisory-only policy; they no longer gate the decision.
    """

    if text_length < MIN_LLM_TEXT_LENGTH:
        return False
    if callable(available):
        return bool(available())
    return bool(available)


__all__ = ["MIN_LLM_TEXT_LENGTH", "should_use_llm"]

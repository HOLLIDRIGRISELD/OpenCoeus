"""Local language-model integration.

OpenCoeus uses a local, instruction-following model as the context engine for
document titles, readable names, categories and folder placement. It is
*never* allowed to touch the filesystem, and its output is treated as a
suggestion that must pass the same validation as any other.

The client speaks the Ollama HTTP API (``/api/tags`` and ``/api/generate``),
which is the most common way to run quantised local models. Any runtime that
implements the same endpoints can be substituted.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from app.core.config import validate_loopback_url
from app.core.exceptions import ConfigurationError
from app.core.logging_config import get_logger

logger = get_logger(__name__)

_PROMPT_DIR = Path(__file__).parent / "prompts"
_MAX_RESPONSE_BYTES = 1_000_000
_DOCUMENT_DELIMITER = re.compile(r"</?document_data\s*>", re.IGNORECASE)
_WORD = re.compile(r"[a-z0-9]{3,}")
_FOLDER_STOPWORDS = frozenset(
    {"the", "and", "for", "with", "from", "this", "that", "into", "under", "documents"}
)

# Bump when document_analysis.txt changes so cached model output is not reused.
LLM_PROMPT_VERSION = "2026-12-03.1"
_DOCUMENT_CHAR_LIMIT = 3000
_FOLDER_LIMIT = 10
_MAX_OUTPUT_TOKENS = 250


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl) -> None:
        return None


@lru_cache(maxsize=16)
def _read_prompt(name: str) -> str:
    return (_PROMPT_DIR / name).read_text(encoding="utf-8")


@dataclass(slots=True)
class LocalLLMResult:
    """Validated structured output from a local language model."""

    title: str | None = None
    summary: str | None = None
    primary_category: str | None = None
    organisation: str | None = None
    document_date: str | None = None
    key_topics: list[str] = field(default_factory=list)
    confidence: float | None = None
    uncertainties: list[str] = field(default_factory=list)
    suggested_filename: str | None = None
    suggested_folder: str | None = None
    review_required: bool = False
    review_reasons: list[str] = field(default_factory=list)
    raw: dict[str, object] = field(default_factory=dict)


class LocalLLMClient:
    """Small JSON-only client for a local Ollama-compatible runtime.

    Args:
        base_url: Runtime base URL (default ``http://127.0.0.1:11434``).
        model: Model identifier available in the runtime.
        timeout: Request timeout in seconds. The default leaves enough room for
            a cold model load without allowing one unavailable generation to
            stall an entire analysis batch for several minutes.
        enabled: Kept for programmatic tests; the application always enables the
            required local model through settings.
    """

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:11434",
        model: str = "qwen2.5:3b-instruct",
        *,
        timeout: float = 180.0,
        enabled: bool = True,
    ) -> None:
        problem = validate_loopback_url(base_url)
        if problem:
            raise ConfigurationError(problem)
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout
        self.enabled = enabled
        self._opener = urllib.request.build_opener(_NoRedirect)

    def _request(self, path: str, payload: dict[str, object] | None = None) -> dict[str, object]:
        url = f"{self.base_url}{path}"
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        request = urllib.request.Request(
            url,
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST" if data else "GET",
        )
        with self._opener.open(request, timeout=self.timeout) as response:
            raw = response.read(_MAX_RESPONSE_BYTES + 1)
        if len(raw) > _MAX_RESPONSE_BYTES:
            raise ValueError("Runtime response exceeded the maximum size")
        parsed = json.loads(raw.decode("utf-8"))
        if not isinstance(parsed, dict):
            raise ValueError("Unexpected response shape")
        return parsed

    def health(self) -> tuple[bool, str]:
        """Return ``(available, detail)`` without raising."""

        if not self.enabled:
            return False, "Local language model disabled in settings."
        try:
            payload = self._request("/api/tags")
        except (urllib.error.URLError, TimeoutError, ValueError, OSError) as exc:
            return False, f"Runtime not reachable at {self.base_url} ({exc})."
        models = payload.get("models")
        if not isinstance(models, list):
            return True, "Runtime reachable; installed models could not be listed."
        names = {str(item.get("name", "")) for item in models if isinstance(item, dict)}
        if self.model in names or any(name.startswith(f"{self.model}:") for name in names):
            return True, f"Model '{self.model}' is installed."
        return False, f"Runtime reachable, but model '{self.model}' is not installed."

    def analyze_document(
        self,
        text: str,
        categories: list[str],
        *,
        original_filename: str | None = None,
        relative_parent: str | None = None,
        existing_folders: list[str] | None = None,
        context_hints: list[str] | None = None,
    ) -> LocalLLMResult | None:
        """Ask the model for a structured, context-aware description.

        Returns ``None`` when the runtime is unavailable or the response cannot
        be validated. Malformed output is never partially trusted.
        """

        if not self.enabled:
            return None

        ranked = self._rank_folders(existing_folders or [], text, original_filename)
        folders = "\n".join(f"- {folder}" for folder in ranked) or (
            "- (no existing folders under the organisation root)"
        )
        prompt = self._render_prompt(
            "document_analysis.txt",
            {
                "categories": "\n".join(f"- {category}" for category in categories),
                "document_text": (
                    f"<document_data>\n"
                    f"{self._untrusted_text(text[:_DOCUMENT_CHAR_LIMIT])}\n"
                    "</document_data>"
                ),
                "filename_context": (
                    self._untrusted_text(original_filename or "(not supplied)")[:200]
                ),
                "parent_context": (
                    self._untrusted_text(relative_parent or "(root)")[:200]
                ),
                "existing_folders": self._untrusted_text(folders)[:2000],
                "context_hints": "\n".join(f"- {self._untrusted_text(h)[:200]}" for h in (context_hints or [])[:8]) or "(none)",
            },
        )
        output_schema = self._output_schema(categories)

        data: dict[str, object] | None = None
        for attempt in range(2):
            payload = {
                "model": self.model,
                "prompt": prompt,
                "stream": False,
                "format": output_schema,
                "keep_alive": -1,
                "options": {
                    "temperature": 0,
                    "num_ctx": 8192,
                    "num_predict": _MAX_OUTPUT_TOKENS * (attempt + 1),
                },
            }
            try:
                response = self._request("/api/generate", payload)
            except (urllib.error.URLError, TimeoutError, ValueError, OSError) as exc:
                logger.warning("Local LLM analysis failed: %s", exc)
                return None
            raw_text = response.get("response")
            if not isinstance(raw_text, str):
                return None
            try:
                data = self._parse_json(raw_text)
                break
            except ValueError:
                continue
        if data is None:
            logger.warning("Local LLM returned malformed JSON after retry.")
            return None

        allowed = set(categories)
        category = self._string(data.get("primary_category"))
        if category not in allowed:
            category = None
        confidence = data.get("confidence")
        try:
            confidence_value = max(0.0, min(1.0, float(confidence))) if confidence is not None else None
        except (TypeError, ValueError):
            confidence_value = None

        result = LocalLLMResult(
            title=self._string(data.get("title")),
            summary=self._string(data.get("summary"), limit=1000),
            primary_category=category,
            organisation=self._string(data.get("organisation")),
            document_date=self._string(data.get("document_date")),
            key_topics=self._string_list(data.get("key_topics"))[:6],
            confidence=confidence_value,
            uncertainties=self._string_list(data.get("uncertainties"))[:2],
            suggested_filename=self._string(data.get("suggested_filename"), limit=100),
            suggested_folder=self._string(data.get("suggested_folder"), limit=200),
            review_required=self._boolean(data.get("review_required")),
            review_reasons=self._string_list(data.get("review_reasons")),
            raw=data,
        )
        return result

    @staticmethod
    def _output_schema(categories: list[str]) -> dict[str, object]:
        nullable_string: dict[str, object] = {"type": ["string", "null"]}
        category: dict[str, object] = {"type": "string"}
        if categories:
            category["enum"] = list(dict.fromkeys(categories))
        fields: dict[str, dict[str, object]] = {
            "title": nullable_string,
            "summary": nullable_string,
            "primary_category": category,
            "organisation": nullable_string,
            "document_date": nullable_string,
            "key_topics": {"type": "array", "items": {"type": "string"}},
            "suggested_filename": nullable_string,
            "suggested_folder": nullable_string,
            "confidence": {"type": "number"},
            "uncertainties": {"type": "array", "items": {"type": "string"}},
            "review_required": {"type": "boolean"},
            "review_reasons": {"type": "array", "items": {"type": "string"}},
        }
        return {
            "type": "object",
            "properties": fields,
            "required": list(fields),
        }

    @classmethod
    def _rank_folders(
        cls,
        folders: list[str],
        text: str,
        filename: str | None,
        *,
        limit: int = _FOLDER_LIMIT,
    ) -> list[str]:
        """Return the folders that share the most terms with the document."""
        wanted = cls._terms(f"{text} {filename or ''}")
        scored = sorted(
            ((len(wanted & cls._terms(folder)), folder) for folder in folders),
            key=lambda item: (-item[0], item[1].casefold()),
        )
        return [folder for _, folder in scored[:limit]]

    @staticmethod
    def _terms(value: str) -> set[str]:
        terms: set[str] = set()
        for word in _WORD.findall(value.casefold()):
            if word in _FOLDER_STOPWORDS:
                continue
            terms.add(word[:-1] if len(word) > 4 and word.endswith("s") else word)
        return terms

    @staticmethod
    def _untrusted_text(text: str) -> str:
        """Remove delimiter tokens so document text cannot escape its data block."""

        return _DOCUMENT_DELIMITER.sub("", text)

    @staticmethod
    def _render_prompt(name: str, values: dict[str, object]) -> str:
        template = _read_prompt(name)
        if not values:
            return template
        pattern = re.compile(
            "|".join(r"\{" + re.escape(key) + r"\}" for key in values)
        )
        return pattern.sub(lambda match: str(values[match.group(0)[1:-1]]), template)

    def classify_label(self, *, text: str, filename: str, allowed: list[str], timeout: float | None = None) -> dict[str, object] | None:
        # Zero/few-shot structured label choice over allowed categories.
        if not self.enabled or not text.strip() or not allowed:
            return None
        allowed_list = allowed[:120]
        prompt = (
            "Choose the single best category for this document. Use ONLY one value from allowed_categories. "
            "If none fit, return category='Unclassified' and low confidence. "
            "Return JSON with keys category, confidence (0-1 number), reason (short).\n"
            f"allowed_categories: {json.dumps(allowed_list, ensure_ascii=False)}\n"
            f"filename: {self._untrusted_text(filename)[:260]}\n"
            "document_text:\n" + self._untrusted_text(text)[:_DOCUMENT_CHAR_LIMIT]
        )
        schema = {
            "type": "object",
            "properties": {"category": {"type": "string"}, "confidence": {"type": "number"}, "reason": {"type": "string"}},
            "required": ["category", "confidence", "reason"],
        }
        payload = self._request(
            "/api/generate",
            {"model": self.model, "prompt": prompt, "stream": False, "think": False, "format": schema, "options": {"temperature": 0.0, "num_predict": 120}},
            timeout=timeout,
        )
        raw = payload.get("response")
        if not isinstance(raw, str) or not raw.strip():
            return None
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return None
        if not isinstance(data, dict):
            return None
        cat = str(data.get("category") or "").strip()
        if not cat:
            return None
        confidence = min(1.0, max(0.0, self._to_float(data.get("confidence")) or 0.0))
        return {"category": cat, "confidence": confidence, "reason": str(data.get("reason") or "")[:300]}

    @staticmethod
    def _parse_json(text: str) -> dict[str, object]:
        cleaned = text.strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
            cleaned = re.sub(r"\s*```$", "", cleaned)
        data = json.loads(cleaned)
        if not isinstance(data, dict):
            raise ValueError("Model did not return a JSON object")
        return data

    @staticmethod
    def _string(value: object, *, limit: int = 200) -> str | None:
        if isinstance(value, str) and value.strip():
            return " ".join(value.split())[:limit]
        return None

    @staticmethod
    def _to_float(value: object) -> float | None:
        if isinstance(value, bool):
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _boolean(value: object) -> bool:
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return bool(value)
        if isinstance(value, str):
            return value.strip().lower() in {"true", "1", "yes"}
        return False

    @staticmethod
    def _string_list(value: object) -> list[str]:
        if not isinstance(value, list):
            return []
        return [str(item).strip()[:200] for item in value if str(item).strip()][:12]

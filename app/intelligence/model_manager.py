"""Capability discovery for local AI and supporting tools."""

from __future__ import annotations

from dataclasses import dataclass

from app.intelligence.embeddings import EmbeddingEngine
from app.intelligence.llm import LocalLLMClient
from app.processing.ocr import probe_tesseract


@dataclass(slots=True)
class CapabilityStatus:
    """Human-readable status of one local capability."""

    key: str
    label: str
    available: bool
    detail: str
    required: bool = False


class ModelManager:
    """Reports which local capabilities are usable on this machine.

    Embeddings, the local language model and OCR are required for the full
    context-aware pipeline. Document analysis still reports a usable result if
    one is temporarily unavailable, but the capability card shows the gap.
    """

    def __init__(
        self,
        embeddings: EmbeddingEngine,
        llm: LocalLLMClient,
        *,
        prefer_transformer: bool = True,
    ) -> None:
        self.embeddings = embeddings
        self.llm = llm
        self.prefer_transformer = prefer_transformer

    def statuses(self, *, probe: bool = True) -> list[CapabilityStatus]:
        """Return capability statuses.

        Args:
            probe: When False, skip operations that may load a model or make a
                network request (useful for a fast UI refresh).
        """

        statuses: list[CapabilityStatus] = []
        if probe:
            embedding_available = True
            try:
                backend = self.embeddings.backend
                embedding_available = backend.is_semantic
                kind = "semantic" if backend.is_semantic else "deterministic fallback"
                if not self.prefer_transformer:
                    kind += ", transformer disabled by settings"
                detail = f"{backend.name} ({kind})"
                if not backend.is_semantic:
                    detail += " Check the local runtime and the embedding model."
            except Exception as exc:
                embedding_available = False
                detail = f"Embedding backend failed to load: {exc}"
        else:
            embedding_available = True
            detail = self.embeddings.requested_model

        statuses.append(
            CapabilityStatus(
                "embeddings",
                "Embedding model",
                embedding_available,
                detail,
                required=True,
            )
        )

        if probe:
            llm_available, llm_detail = self.llm.health()
            if not llm_available:
                llm_detail += " Context-aware names and folders are unavailable."
        else:
            llm_available, llm_detail = self.llm.enabled, "Not probed"
        statuses.append(
            CapabilityStatus(
                "llm",
                "Local language model",
                llm_available,
                llm_detail,
                required=True,
            )
        )

        if probe:
            ocr = probe_tesseract()
            ocr_available = ocr.available
            ocr_detail = (
                ocr.detail
                if ocr.available
                else f"{ocr.detail} Scanned images are indexed by metadata only."
            )
        else:
            ocr_available, ocr_detail = True, "Not probed"
        statuses.append(
            CapabilityStatus(
                "ocr",
                "OCR engine",
                ocr_available,
                ocr_detail,
                required=True,
            )
        )
        return statuses

    @property
    def fallbacks(self) -> dict[str, str]:
        return {
            "embeddings": "Hashed n-gram vectors keep semantic search operational without a transformer.",
            "llm": "Deterministic naming templates remain available for a failed local-model request.",
            "ocr": "Vector images and unreadable scans still use filename, EXIF metadata and descriptions.",
        }

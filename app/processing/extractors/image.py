"""Image extraction with local OCR and EXIF metadata.

Raster images are passed through the local Tesseract engine when it is
available and no EXIF description already supplies text, so scanned documents
are indexed by their text, not just their filename and metadata. Vector images
have no raster content to OCR and remain metadata-only.
"""

from __future__ import annotations

from pathlib import Path

from PIL import ExifTags, Image

from app.core.exceptions import ExtractionError
from app.domain.models import ExtractionResult
from app.processing.extractors.base import BaseExtractor
from app.processing.file_signature import inspect_format
from app.processing.ocr import ocr_text

_DESCRIPTION_TAGS = frozenset({"ImageDescription", "XPTitle", "XPComment"})
_OCR_TIMEOUT_SECONDS = 30.0


def _exif_text(value: object, tag_name: str) -> str | None:
    """Decode an EXIF text value, including Windows XP UTF-16LE tags."""

    if isinstance(value, bytes):
        encoding = "utf-16-le" if tag_name.startswith("XP") else "utf-8"
        try:
            decoded = value.decode(encoding)
        except UnicodeDecodeError:
            decoded = value.decode("utf-8", "replace")
        return decoded.rstrip("\x00").strip() or None
    text = str(value).strip()
    return text or None


class ImageExtractor(BaseExtractor):
    name = "image"
    version = "1.3"
    formats = ("image", "vector-image")

    def __init__(self, *, enable_ocr: bool = True) -> None:
        self.enable_ocr = enable_ocr

    def extract(self, path: Path) -> ExtractionResult:
        if inspect_format(path) == "vector-image":
            return ExtractionResult(
                text="",
                method="vector-metadata",
                success=True,
                page_count=1,
                title=None,
                warnings=[
                    "Vector image: only file metadata is indexed; drawing content is not extracted."
                ],
                meta={"format": path.suffix[1:].upper() or "EPS", "vector": True},
            )

        warnings: list[str] = []
        try:
            with Image.open(path) as image:
                meta: dict[str, object] = {
                    "width": image.width,
                    "height": image.height,
                    "mode": image.mode,
                    "format": image.format,
                }
                description = None
                exif = None
                try:
                    exif = image.getexif()
                except Exception as exc:
                    warnings.append(f"Image metadata is incomplete: {exc}")
                if exif:
                    for tag_id, value in exif.items():
                        tag_name = ExifTags.TAGS.get(tag_id, str(tag_id))
                        if tag_name in {"ImageDescription", "XPTitle", "XPComment"}:
                            description = str(value) if value else None
                        if tag_name in {"Model", "Make", "DateTime"}:
                            meta[tag_name] = str(value)
        except Exception as exc:
            raise ExtractionError(f"Cannot open image {path.name}: {exc}") from exc

        text = description or ""
        method = "image-metadata"
        meta["ocr"] = False
        # EXIF descriptions already carry text; OCR would only add scan time.
        if self.enable_ocr and not text:
            try:
                recognised = ocr_text(str(path), timeout=_OCR_TIMEOUT_SECONDS)
            except Exception as exc:
                warnings.append(f"OCR is unavailable: {exc}")
            else:
                meta["ocr"] = True
                method = "ocr" if recognised else method
                if recognised:
                    text = "\n".join(part for part in (description, recognised) if part)
                else:
                    warnings.append("OCR returned no readable text.")

        return ExtractionResult(
            text=self._truncate(text, warnings),
            method=method,
            success=True,
            page_count=1,
            title=None,
            warnings=warnings,
            meta=meta,
        )

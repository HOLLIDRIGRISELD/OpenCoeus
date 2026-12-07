"""File-format identification.

Extensions are a claim, not proof. The inspector reads a small header and, for
ZIP-based Office formats, inspects the archive directory to distinguish DOCX,
PPTX and XLSX. Documents that disagree with their extension are still discovered
but are routed to the ``unknown`` extractor rather than trusted blindly.
"""

from __future__ import annotations

import codecs
import zipfile
from pathlib import Path

PDF_MAGIC = b"%PDF"
ZIP_MAGIC = b"PK\x03\x04"
JPEG_MAGIC = b"\xff\xd8\xff"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
EPS_MAGIC = b"%!PS"
GIF_MAGICS = (b"GIF87a", b"GIF89a")
BMP_MAGIC = b"BM"
TIFF_MAGICS = (b"II*\x00", b"MM\x00*")

TEXT_EXTENSIONS = {".txt", ".md", ".csv", ".log", ".json", ".xml", ".yaml", ".yml"}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".tif", ".tiff"}
VECTOR_IMAGE_EXTENSIONS = {".eps", ".svg"}
AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"}
VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".avi", ".webm"}


def inspect_format(path: Path, extension: str | None = None) -> str:
    """Return a normalised format name.

    Possible values: ``pdf``, ``docx``, ``pptx``, ``xlsx``, ``image``,
    ``vector-image`` (EPS/SVG), ``audio``, ``video``, ``text``, ``ole``
    (legacy Office), ``zip``, ``unknown``.
    """

    suffix = (extension or path.suffix).lower()
    try:
        with path.open("rb") as handle:
            header = handle.read(16)
    except OSError:
        return "unknown"

    if header.startswith(PDF_MAGIC):
        return "pdf"
    if _has_image_magic(header):
        return "image"
    if header.startswith(ZIP_MAGIC):
        return _inspect_zip(path, suffix)
    if header.startswith(OLE_MAGIC):
        return "ole"
    if header.startswith(EPS_MAGIC) or suffix in VECTOR_IMAGE_EXTENSIONS:
        return "vector-image"
    if suffix in AUDIO_EXTENSIONS:
        return "audio"
    if suffix in VIDEO_EXTENSIONS:
        return "video"
    if suffix in IMAGE_EXTENSIONS:
        return "unknown"
    if suffix in TEXT_EXTENSIONS:
        return "text" if _looks_like_text(path) else "unknown"
    if _looks_like_text(path):
        return "text"
    return "unknown"


def _has_image_magic(header: bytes) -> bool:
    if header.startswith(JPEG_MAGIC) or header.startswith(PNG_MAGIC):
        return True
    if header.startswith(GIF_MAGICS) or header.startswith(BMP_MAGIC):
        return True
    if header.startswith(TIFF_MAGICS):
        return True
    return header.startswith(b"RIFF") and header[8:12] == b"WEBP"


def _inspect_zip(path: Path, suffix: str) -> str:
    try:
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
    except (zipfile.BadZipFile, OSError):
        return "unknown"

    has_content_types = "[Content_Types].xml" in names
    if has_content_types and any(name.startswith("word/") for name in names):
        return "docx"
    if has_content_types and any(name.startswith("ppt/") for name in names):
        return "pptx"
    if has_content_types and any(name.startswith("xl/") for name in names):
        return "xlsx"

    if suffix in {".docx", ".pptx", ".xlsx"}:
        return "unknown"
    return "zip"


def _looks_like_text(path: Path, sample_size: int = 4096) -> bool:
    """Heuristic: decode a sample and require mostly printable characters."""

    try:
        with path.open("rb") as handle:
            sample = handle.read(sample_size)
    except OSError:
        return False
    if not sample:
        return True
    if sample.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        try:
            text = codecs.getincrementaldecoder("utf-16")().decode(sample, final=False)
        except UnicodeDecodeError:
            return False
    elif b"\x00" in sample:
        return False
    else:
        try:
            # ``final=False`` tolerates a multibyte sequence split by the sample boundary.
            text = codecs.getincrementaldecoder("utf-8")().decode(sample, final=False)
        except UnicodeDecodeError:
            try:
                text = sample.decode("cp1252")
            except UnicodeDecodeError:
                return False
    text = text.lstrip("\ufeff")
    printable = sum(1 for ch in text if ch.isprintable() or ch in "\n\r\t")
    return printable / max(len(text), 1) > 0.9

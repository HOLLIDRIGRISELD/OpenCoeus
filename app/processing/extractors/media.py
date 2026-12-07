"""Audio/video metadata extraction (safe, local, no heavy transcription)."""

from __future__ import annotations

from pathlib import Path

from app.domain.models import ExtractionResult
from app.processing.extractors.base import BaseExtractor


class AudioVideoExtractor(BaseExtractor):
    name = "media-metadata"
    version = "1.0"
    formats = ("audio", "video")

    def extract(self, path: Path) -> ExtractionResult:
        meta: dict[str, object] = {"name": path.name, "suffix": path.suffix.lower()}
        text_parts = [f"Media file: {path.stem.replace('_', ' ').replace('-', ' ')}"]
        warnings: list[str] = []
        try:
            size = path.stat().st_size
            meta["size_bytes"] = size
            text_parts.append(f"Size bytes: {size}")
        except OSError:
            pass

        # Optional rich metadata via mutagen (not required)
        try:
            from mutagen import File as MutagenFile  # type: ignore

            mf = MutagenFile(path)
            if mf is not None:
                info = getattr(mf, "info", None)
                if info is not None:
                    for attr in ("length", "bitrate", "sample_rate", "channels", "codec"):
                        val = getattr(info, attr, None)
                        if val is not None:
                            meta[attr] = val
                            text_parts.append(f"{attr}: {val}")
                tags = getattr(mf, "tags", None)
                if tags:
                    # include a few common tags only
                    for key in list(tags.keys())[:20]:
                        try:
                            val = tags.get(key)
                        except Exception:
                            continue
                        if val is None:
                            continue
                        sval = str(val).strip()
                        if sval:
                            text_parts.append(f"{key}: {sval[:200]}")
        except Exception:
            warnings.append("Optional media tag reader unavailable; used basic metadata only.")

        return ExtractionResult(
            text="\n".join(text_parts),
            method=self.name,
            success=True,
            warnings=warnings,
            meta=meta,
            title=path.stem.replace("_", " ").replace("-", " ").strip() or None,
        )

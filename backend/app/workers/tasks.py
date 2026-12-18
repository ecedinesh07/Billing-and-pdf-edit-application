"""Heavy processing steps that run in worker processes (see app.core.jobs).

Each function is module-level and takes and returns picklable values only.
"""

from __future__ import annotations

import os
from pathlib import Path

from app.services import ocr_service
from app.services.image_service import ImageMeta, ImageService
from app.services.ocr_service import OcrBlock, OcrService
from app.services.pdf_service import PdfAnalysis, PdfService
from app.services.render_service import AppliedEdit, GlyphSource, RenderService


def warm_up() -> int:
    """Run once per worker at startup: imports are done by now; load the OCR models too."""
    ocr_service.warm_up()
    return os.getpid()


def analyze_pdf(path: Path) -> PdfAnalysis:
    return PdfService().analyze(path)


def render_pdf_page_preview(pdf_path: Path, page_number: int, dest: Path) -> None:
    PdfService().render_page_preview(pdf_path, page_number, dest)


def ocr_extract(image_path: Path, page_number: int) -> list[OcrBlock]:
    return OcrService().extract(image_path, page_number)


def render_and_ocr_pdf_page(pdf_path: Path, page_number: int, preview_path: Path) -> list[OcrBlock]:
    """Scanned PDF page: render it to an image, then OCR that image (one job, one round trip)."""
    PdfService().render_page_preview(pdf_path, page_number, preview_path)
    return OcrService().extract(preview_path, page_number)


def render_pdf_page_with_edits(
    original: Path, page_number: int, edits: list[AppliedEdit], dest: Path
) -> None:
    RenderService().render_pdf_page_preview(
        original=original, page_number=page_number, edits=edits, dest=dest
    )


def inspect_image(path: Path) -> ImageMeta:
    return ImageService().inspect(path)


def create_image_working_copy(source: Path, dest: Path) -> None:
    ImageService().create_working_copy(source, dest)


def render_document(
    original: Path,
    dest: Path,
    mime_type: str,
    edits: list[AppliedEdit],
    glyph_sources: list[GlyphSource],
) -> None:
    RenderService().render(
        original=original,
        dest=dest,
        mime_type=mime_type,
        edits=edits,
        glyph_sources=glyph_sources,
    )

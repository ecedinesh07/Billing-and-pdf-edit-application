from pathlib import Path

import fitz
from PIL import Image, ImageChops

from app.services.render_service import AppliedEdit, RenderService


def _make_pdf(path: Path) -> list[AppliedEdit]:
    doc = fitz.open()
    edits = []
    for page_number in (1, 2):
        page = doc.new_page(width=420, height=300)
        for i, label in enumerate(["Invoice 1001", "Total 250.00", "Due 2026-12-31"]):
            y = 60 + i * 50
            page.insert_text((40, y), f"{label} p{page_number}", fontsize=14, fontname="helv")
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                span = line["spans"][0]
                x0, y0, x1, y1 = span["bbox"]
                edits.append(
                    AppliedEdit(
                        operation_type="replace_text",
                        page_number=page_number,
                        old_value=span["text"],
                        new_value=span["text"] + " edited",
                        bbox={"x0": x0, "y0": y0, "x1": x1, "y1": y1},
                        font_size=span["size"],
                        font_family=span["font"],
                        block_id=f"p{page_number}-{len(edits)}",
                    )
                )
    doc.save(path)
    return edits


def test_single_page_preview_is_pixel_identical_to_exported_page(tmp_path: Path):
    original = tmp_path / "doc.pdf"
    edits = _make_pdf(original)
    renderer = RenderService()

    exported = tmp_path / "export.pdf"
    renderer.render(original=original, dest=exported, mime_type="application/pdf", edits=edits)

    for page_number in (1, 2):
        preview = tmp_path / f"preview_{page_number}.png"
        renderer.render_pdf_page_preview(
            original=original, page_number=page_number, edits=edits, dest=preview
        )
        export_page = tmp_path / f"export_{page_number}.png"
        fitz.open(exported)[page_number - 1].get_pixmap(dpi=144).save(export_page.as_posix())

        with Image.open(preview) as a, Image.open(export_page) as b:
            assert ImageChops.difference(a.convert("RGB"), b.convert("RGB")).getbbox() is None
        with Image.open(preview) as a:
            unedited = tmp_path / "unedited.png"
            fitz.open(original)[page_number - 1].get_pixmap(dpi=144).save(unedited.as_posix())
            with Image.open(unedited) as b:
                assert ImageChops.difference(a.convert("RGB"), b.convert("RGB")).getbbox() is not None

"""Pluggable OCR service.

Engine: RapidOCR (ONNX Runtime) — Apache-2.0, pip-installable, no system Tesseract.
Used for PNG/JPG and scanned PDF page images so text can be selected/edited like text PDFs.

Low-confidence results are retained with `confidence` for UI confirmation (Rule 9).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


@dataclass
class OcrBlock:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    confidence: float
    language: str | None = None
    font_size: float | None = None


@lru_cache(maxsize=1)
def _get_engine():
    _use_fast_onnx_sessions()
    from rapidocr_onnxruntime import RapidOCR

    return RapidOCR()


def _use_fast_onnx_sessions() -> None:
    """Make OCR about 2x faster on new documents.

    RapidOCR turns off ONNX Runtime's CPU memory arena, so every new input shape
    (every new page size and text-line width) plans its memory from scratch. In
    tests that made a page take about 12 s instead of 5.5 s. We turn the arena on
    and shrink it after every run, so memory stays bounded: about 245 MB per worker
    process instead of 170 MB (about 900 MB without the shrink).

    Written for rapidocr-onnxruntime 1.4.x (pinned in requirements.txt). If its
    internals change, OCR keeps working with the library defaults.
    """
    try:
        import onnxruntime as ort
        from rapidocr_onnxruntime.utils import infer_engine
    except ImportError:
        return

    session_cls = getattr(infer_engine, "OrtInferSession", None)
    original_opts = getattr(session_cls, "_init_sess_opts", None)
    if session_cls is None or original_opts is None or getattr(session_cls, "_fast_sessions", False):
        return

    threads = _ocr_threads()
    run_options = ort.RunOptions()
    run_options.add_run_config_entry("memory.enable_memory_arena_shrinkage", "cpu:0")

    def init_sess_opts(config):
        opts = original_opts(config)
        opts.enable_cpu_mem_arena = True
        opts.intra_op_num_threads = threads
        opts.inter_op_num_threads = 1
        return opts

    def call(self, input_content):
        input_dict = dict(zip(self.get_input_names(), [input_content]))
        return self.session.run(self.get_output_names(), input_dict, run_options)

    session_cls._init_sess_opts = staticmethod(init_sess_opts)
    session_cls.__call__ = call
    session_cls._fast_sessions = True


def _ocr_threads() -> int:
    from app.core.config import get_settings

    settings = get_settings()
    if settings.ocr_threads > 0:
        return settings.ocr_threads
    # Capped at 4: in tests more threads made OCR slower, not faster (14 threads: 51 s
    # for a 5-page scan; 4 threads: 33 s).
    return max(1, min(4, (os.cpu_count() or 1) // max(1, settings.max_concurrent_jobs)))


def warm_up() -> None:
    """Load the OCR models now, so the first real page does not pay for it."""
    _get_engine()


class OcrService:
    """OCR adapter. Do not treat low confidence as guaranteed truth."""

    engine_name: str = "rapidocr"

    def extract(self, image_path: Path, page_number: int = 1) -> list[OcrBlock]:
        _ = page_number
        if not image_path.exists():
            return []

        try:
            engine = _get_engine()
            result, _elapsed = engine(str(image_path))
        except Exception:  # noqa: BLE001 — surface empty OCR rather than failing upload
            return []

        if not result:
            return []

        blocks: list[OcrBlock] = []
        for item in result:
            # RapidOCR item: [box_points, text, score]
            if not item or len(item) < 3:
                continue
            box, text, score = item[0], item[1], item[2]
            text = (text or "").strip()
            if not text:
                continue
            xs = [float(p[0]) for p in box]
            ys = [float(p[1]) for p in box]
            x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
            height = max(1.0, y1 - y0)
            conf = float(score)
            # Normalize if engine returns 0-100
            if conf > 1.0:
                conf = conf / 100.0
            blocks.append(
                OcrBlock(
                    text=text,
                    x0=x0,
                    y0=y0,
                    x1=x1,
                    y1=y1,
                    confidence=conf,
                    language=None,
                    font_size=height * 0.8,
                )
            )
        return blocks

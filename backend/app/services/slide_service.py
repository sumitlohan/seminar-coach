"""
Slide Service
-------------
Accepts a PDF file, renders each page to a PNG, extracts text content,
and returns structured SlideInfo objects.
"""
from __future__ import annotations

import logging
import uuid
from pathlib import Path

import fitz  # PyMuPDF

from app.config.settings import settings
from app.models.schemas import SlideInfo, SlideDeck

logger = logging.getLogger(__name__)

_SLIDES_DIR = Path(settings.app.data_dir) / "slides"


class SlideService:
    def process_pdf(self, file_bytes: bytes, filename: str, session_id: str) -> SlideDeck:
        deck_id = str(uuid.uuid4())
        out_dir = _SLIDES_DIR / deck_id
        out_dir.mkdir(parents=True, exist_ok=True)

        doc = fitz.open(stream=file_bytes, filetype="pdf")
        slides: list[SlideInfo] = []

        for i, page in enumerate(doc):
            # Render page to PNG at 1.5x zoom for clarity
            mat = fitz.Matrix(1.5, 1.5)
            pix = page.get_pixmap(matrix=mat)
            img_path = out_dir / f"slide_{i:03d}.png"
            pix.save(str(img_path))

            text = page.get_text("text").strip()

            slides.append(SlideInfo(
                slide_index=i,
                image_url=f"/slides/{deck_id}/slide_{i:03d}.png",
                text_content=text,
            ))

        doc.close()
        logger.info("SlideService: processed %d slides from '%s'", len(slides), filename)

        return SlideDeck(
            id=deck_id,
            session_id=session_id,
            filename=filename,
            total_slides=len(slides),
            slides=slides,
        )


slide_service = SlideService()

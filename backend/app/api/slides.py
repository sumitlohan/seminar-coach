from __future__ import annotations

import json
import logging

from fastapi import APIRouter, HTTPException, UploadFile, File

from app.db.database import get_db, now_iso
from app.models.schemas import SlideDeck, SessionStatus, new_id
from app.services.slide_service import slide_service

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post("/upload/{session_id}", response_model=SlideDeck)
async def upload_slides(session_id: str, file: UploadFile = File(...)):
    if not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are supported. Export your PPTX as PDF first.")

    async with get_db() as db:
        rows = await db.execute_fetchall("SELECT id FROM sessions WHERE id = ?", (session_id,))
        if not rows:
            raise HTTPException(status_code=404, detail="Session not found")

    file_bytes = await file.read()
    deck = slide_service.process_pdf(file_bytes, file.filename, session_id)

    async with get_db() as db:
        await db.execute(
            "INSERT INTO slide_decks (id, session_id, filename, total_slides, slides_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (
                deck.id,
                deck.session_id,
                deck.filename,
                deck.total_slides,
                json.dumps([s.model_dump() for s in deck.slides]),
                now_iso(),
            ),
        )
        await db.execute(
            "UPDATE sessions SET slide_deck_id = ?, status = ? WHERE id = ?",
            (deck.id, SessionStatus.ready.value, session_id),
        )
        await db.commit()

    logger.info("Uploaded %d slides for session %s", deck.total_slides, session_id)
    return deck

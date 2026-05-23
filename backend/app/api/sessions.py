from __future__ import annotations

import json
import logging
from datetime import datetime

from fastapi import APIRouter, HTTPException

from app.db.database import get_db, now_iso
from app.models.schemas import (
    CreateSessionRequest, Session, SessionResponse, SessionStatus,
    SlideDeck, SlideInfo, new_id,
)

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post("", response_model=SessionResponse)
async def create_session(req: CreateSessionRequest):
    session_id = new_id()
    async with get_db() as db:
        await db.execute(
            "INSERT INTO sessions (id, title, status, created_at) VALUES (?, ?, ?, ?)",
            (session_id, req.title, SessionStatus.idle.value, now_iso()),
        )
        await db.commit()
    logger.info("Created session %s", session_id)
    return SessionResponse(
        id=session_id,
        title=req.title,
        status=SessionStatus.idle,
        slide_deck_id=None,
        current_slide_index=0,
        created_at=datetime.utcnow(),
        started_at=None,
        ended_at=None,
    )


@router.get("/{session_id}", response_model=SessionResponse)
async def get_session(session_id: str):
    async with get_db() as db:
        row = await db.execute_fetchall(
            "SELECT * FROM sessions WHERE id = ?", (session_id,)
        )
        if not row:
            raise HTTPException(status_code=404, detail="Session not found")
        s = row[0]

        deck = None
        if s["slide_deck_id"]:
            deck_rows = await db.execute_fetchall(
                "SELECT * FROM slide_decks WHERE id = ?", (s["slide_deck_id"],)
            )
            if deck_rows:
                d = deck_rows[0]
                slides_data = json.loads(d["slides_json"])
                deck = SlideDeck(
                    id=d["id"],
                    session_id=d["session_id"],
                    filename=d["filename"],
                    total_slides=d["total_slides"],
                    slides=[SlideInfo(**sl) for sl in slides_data],
                )

        return SessionResponse(
            id=s["id"],
            title=s["title"],
            status=SessionStatus(s["status"]),
            slide_deck_id=s["slide_deck_id"],
            current_slide_index=s["current_slide_index"],
            created_at=datetime.fromisoformat(s["created_at"]),
            started_at=datetime.fromisoformat(s["started_at"]) if s["started_at"] else None,
            ended_at=datetime.fromisoformat(s["ended_at"]) if s["ended_at"] else None,
            slide_deck=deck,
        )


@router.get("", response_model=list[SessionResponse])
async def list_sessions():
    async with get_db() as db:
        rows = await db.execute_fetchall(
            "SELECT * FROM sessions ORDER BY created_at DESC LIMIT 20"
        )
        return [
            SessionResponse(
                id=r["id"],
                title=r["title"],
                status=SessionStatus(r["status"]),
                slide_deck_id=r["slide_deck_id"],
                current_slide_index=r["current_slide_index"],
                created_at=datetime.fromisoformat(r["created_at"]),
                started_at=datetime.fromisoformat(r["started_at"]) if r["started_at"] else None,
                ended_at=datetime.fromisoformat(r["ended_at"]) if r["ended_at"] else None,
            )
            for r in rows
        ]

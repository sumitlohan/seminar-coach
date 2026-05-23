from __future__ import annotations
import json
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import AsyncIterator

import aiosqlite

from app.config.settings import settings

DB_PATH = Path(settings.app.data_dir) / "sessions" / "seminar.db"


@asynccontextmanager
async def get_db() -> AsyncIterator[aiosqlite.Connection]:
    """Async context manager that opens a fresh DB connection per call."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(str(DB_PATH)) as db:
        db.row_factory = aiosqlite.Row
        yield db


async def init_db() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(str(DB_PATH)) as db:
        await db.executescript("""
            CREATE TABLE IF NOT EXISTS sessions (
                id          TEXT PRIMARY KEY,
                title       TEXT NOT NULL,
                status      TEXT NOT NULL DEFAULT 'idle',
                slide_deck_id TEXT,
                current_slide_index INTEGER NOT NULL DEFAULT 0,
                created_at  TEXT NOT NULL,
                started_at  TEXT,
                ended_at    TEXT
            );

            CREATE TABLE IF NOT EXISTS slide_decks (
                id          TEXT PRIMARY KEY,
                session_id  TEXT NOT NULL,
                filename    TEXT NOT NULL,
                total_slides INTEGER NOT NULL,
                slides_json TEXT NOT NULL,
                created_at  TEXT NOT NULL,
                FOREIGN KEY (session_id) REFERENCES sessions(id)
            );

            CREATE TABLE IF NOT EXISTS segment_analyses (
                id              TEXT PRIMARY KEY,
                session_id      TEXT NOT NULL,
                slide_index     INTEGER NOT NULL,
                transcript      TEXT NOT NULL DEFAULT '',
                pace_wpm        REAL NOT NULL DEFAULT 0,
                filler_count    INTEGER NOT NULL DEFAULT 0,
                filler_words    TEXT NOT NULL DEFAULT '[]',
                coverage_score  REAL NOT NULL DEFAULT 0,
                expression_json TEXT NOT NULL DEFAULT '{}',
                feedback_text   TEXT NOT NULL DEFAULT '',
                created_at      TEXT NOT NULL,
                FOREIGN KEY (session_id) REFERENCES sessions(id)
            );

            CREATE TABLE IF NOT EXISTS qa_sessions (
                id                  TEXT PRIMARY KEY,
                session_id          TEXT NOT NULL,
                trigger_slide_index INTEGER NOT NULL,
                status              TEXT NOT NULL DEFAULT 'active',
                created_at          TEXT NOT NULL,
                FOREIGN KEY (session_id) REFERENCES sessions(id)
            );

            CREATE TABLE IF NOT EXISTS qa_questions (
                id                  TEXT PRIMARY KEY,
                qa_session_id       TEXT NOT NULL,
                question_index      INTEGER NOT NULL,
                text                TEXT NOT NULL,
                question_type       TEXT NOT NULL,
                answer_transcript   TEXT,
                score               REAL,
                feedback            TEXT,
                follow_up_text      TEXT,
                follow_up_answered  INTEGER NOT NULL DEFAULT 0,
                FOREIGN KEY (qa_session_id) REFERENCES qa_sessions(id)
            );
        """)
        await db.commit()

        # ── Schema migrations (idempotent: ignore if column already exists) ──
        _migrations = [
            "ALTER TABLE sessions ADD COLUMN audience_profile TEXT",
            "ALTER TABLE qa_questions ADD COLUMN follow_up_count INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE qa_questions ADD COLUMN root_question_id TEXT",
        ]
        for stmt in _migrations:
            try:
                await db.execute(stmt)
                await db.commit()
            except Exception:
                pass  # column already exists — that's fine


def now_iso() -> str:
    return datetime.utcnow().isoformat()

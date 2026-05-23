from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.config.settings import settings
from app.db.database import init_db
from app.api import sessions, slides, ws

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Starting SeminarCoach backend...")
    await init_db()

    # Ensure data directories exist
    for sub in ("slides", "sessions", "audio", "models"):
        Path(settings.app.data_dir, sub).mkdir(parents=True, exist_ok=True)

    # Pre-load STT model at startup so first transcription is fast.
    # Non-fatal: if HuggingFace is unreachable on first run the model
    # will be downloaded lazily on the first audio_chunk instead.
    from app.services.stt_service import stt_service
    try:
        stt_service.load()
    except Exception as exc:
        logger.warning("STTService: startup pre-load failed (%s) — will retry on first use", exc)

    logger.info("SeminarCoach ready.")
    yield
    logger.info("Shutting down.")


app = FastAPI(title="SeminarCoach", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Static file mounts for slides (PNG images) and audio (TTS WAVs)
slides_dir = Path(settings.app.data_dir) / "slides"
audio_dir = Path(settings.app.data_dir) / "audio"
slides_dir.mkdir(parents=True, exist_ok=True)
audio_dir.mkdir(parents=True, exist_ok=True)

app.mount("/slides", StaticFiles(directory=str(slides_dir)), name="slides")
app.mount("/audio", StaticFiles(directory=str(audio_dir)), name="audio")

app.include_router(sessions.router, prefix="/api/sessions", tags=["sessions"])
app.include_router(slides.router, prefix="/api/slides", tags=["slides"])
app.include_router(ws.router, tags=["websocket"])


@app.get("/health")
async def health():
    return {"status": "ok"}

"""
STT Service
-----------
Transcribes audio using faster-whisper (local, CPU).
Model is loaded once at startup and reused across requests.
Accepts any audio format the browser's MediaRecorder produces
(WebM/Opus on Chrome/Firefox, MP4/AAC on Safari).
"""
from __future__ import annotations

import logging
import tempfile
from pathlib import Path

from app.config.settings import settings

logger = logging.getLogger(__name__)

_MODEL_DIR = Path(settings.app.data_dir) / "models"

# Map from MIME type prefix → file extension that ffmpeg recognises
_MIME_TO_EXT = {
    "audio/webm": ".webm",
    "audio/ogg":  ".ogg",
    "audio/mp4":  ".mp4",
    "audio/mpeg": ".mp3",
    "audio/wav":  ".wav",
    "audio/x-wav": ".wav",
}


def _ext_for_mime(mime_type: str) -> str:
    """Return a file extension for the given MIME type string."""
    if not mime_type:
        return ".webm"          # Chrome default
    mime_base = mime_type.split(";")[0].strip().lower()
    return _MIME_TO_EXT.get(mime_base, ".webm")


class STTService:
    def __init__(self) -> None:
        self._model = None

    def load(self) -> None:
        if self._model is not None:
            return
        from faster_whisper import WhisperModel
        logger.info("STTService: loading whisper 'small' model (first run downloads ~150 MB)...")
        _MODEL_DIR.mkdir(parents=True, exist_ok=True)
        self._model = WhisperModel(
            "small",
            device="cpu",
            compute_type="int8",
            download_root=str(_MODEL_DIR),
        )
        logger.info("STTService: model ready.")

    def transcribe(self, audio_bytes: bytes, language: str = "en", mime_type: str = "") -> str:
        """
        Transcribe raw audio bytes.  mime_type should match what the browser
        sent (e.g. 'audio/webm;codecs=opus') so we can write the temp file
        with the right extension for ffmpeg.

        VAD is disabled — it over-filters browser mic recordings, especially
        short WebM chunks, and silently returns empty strings.
        """
        if self._model is None:
            self.load()

        ext = _ext_for_mime(mime_type)
        logger.info("STTService: transcribing %d bytes (mime=%s ext=%s)", len(audio_bytes), mime_type or "unknown", ext)

        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as f:
                f.write(audio_bytes)
                tmp_path = f.name

            segments, info = self._model.transcribe(
                tmp_path,
                language=language,
                vad_filter=False,      # VAD silently drops browser mic audio — keep off
                beam_size=5,
            )
            text = " ".join(seg.text.strip() for seg in segments).strip()
            logger.info(
                "STTService: transcribed %d chars (detected lang=%s prob=%.2f)",
                len(text), info.language, info.language_probability,
            )
            return text
        except Exception as exc:
            logger.error("STTService: transcription failed — %s", exc, exc_info=True)
            return ""
        finally:
            if tmp_path:
                Path(tmp_path).unlink(missing_ok=True)


stt_service = STTService()

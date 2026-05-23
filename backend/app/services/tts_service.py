"""
TTS Service
-----------
Converts text to speech using Gemini TTS.
Follows the same pattern as the voice_assistant_poc TTSAgent.
Returns WAV bytes and saves to /app/data/audio/{session_id}/.
"""
from __future__ import annotations

import base64
import io
import logging
import time
import wave
from pathlib import Path

from google import genai
from google.genai import types
from google.genai.errors import ClientError, ServerError

from app.config.settings import settings
from app.services.gemini_client import get_gemini_client

logger = logging.getLogger(__name__)

_RETRY_DELAYS = (5, 15, 30)
_AUDIO_DIR = Path(settings.app.data_dir) / "audio"

_QA_STYLE = (
    "You are an audience member asking a question during a seminar Q&A. "
    "Ask the question in a clear, natural, inquisitive tone — like a curious student. "
    "Keep it conversational."
)


class TTSService:
    def __init__(self) -> None:
        self._client = get_gemini_client()
        self._models = settings.gemini.get_tts_models()
        self._voice = settings.gemini.tts_voice
        self._sample_rate = settings.audio.sample_rate
        self._channels = settings.audio.channels
        self._sample_width = settings.audio.sample_width

    def synthesize_question(self, session_id: str, qa_idx: int, question_text: str) -> str:
        """Synthesize a Q&A question. Returns the URL path to the WAV file."""
        out_dir = _AUDIO_DIR / session_id
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / f"q{qa_idx:02d}.wav"

        prompt = f"{_QA_STYLE}\n\nQuestion: {question_text}"
        wav_bytes = self._generate_wav(prompt)
        out_path.write_bytes(wav_bytes)

        url = f"/audio/{session_id}/q{qa_idx:02d}.wav"
        logger.info("TTSService: saved question audio → %s", url)
        return url

    def synthesize_text(self, session_id: str, label: str, text: str) -> str:
        """Generic synthesis (for feedback/report narration). Returns URL."""
        out_dir = _AUDIO_DIR / session_id
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / f"{label}.wav"

        wav_bytes = self._generate_wav(text)
        out_path.write_bytes(wav_bytes)
        return f"/audio/{session_id}/{label}.wav"

    # ── Internal ──────────────────────────────────────────────────────────────

    def _generate_wav(self, prompt: str) -> bytes:
        config = types.GenerateContentConfig(
            response_modalities=["AUDIO"],
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(
                        voice_name=self._voice,
                    )
                )
            ),
        )
        response = self._call_with_fallback(prompt, config)
        pcm = self._extract_pcm(response)
        return self._pcm_to_wav(pcm)

    def _call_with_fallback(self, prompt: str, config: types.GenerateContentConfig):
        last_exc: Exception | None = None
        for model in self._models:
            try:
                return self._try_with_retries(model, prompt, config)
            except ClientError as exc:
                s = str(exc)
                if "RESOURCE_EXHAUSTED" in s or "NOT_FOUND" in s or "PERMISSION_DENIED" in s:
                    logger.warning("TTSService: model %s unavailable (%s), trying fallback", model, s[:80])
                    last_exc = exc
                    continue
                raise
            except ServerError as exc:
                logger.warning("TTSService: %s server error after retries, trying fallback", model)
                last_exc = exc
                continue
        raise last_exc  # type: ignore[misc]

    def _try_with_retries(self, model: str, prompt: str, config: types.GenerateContentConfig):
        for attempt, delay in enumerate(_RETRY_DELAYS, start=1):
            try:
                return self._client.models.generate_content(
                    model=model, contents=prompt, config=config
                )
            except ServerError as exc:
                logger.warning("TTSService: attempt %d for %s failed, retry in %ds", attempt, model, delay)
                time.sleep(delay)
        return self._client.models.generate_content(model=model, contents=prompt, config=config)

    def _extract_pcm(self, response) -> bytes:
        part = response.candidates[0].content.parts[0]
        pcm = part.inline_data.data
        if isinstance(pcm, str):
            pcm = base64.b64decode(pcm)
        return pcm

    def _pcm_to_wav(self, pcm: bytes) -> bytes:
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(self._channels)
            wf.setsampwidth(self._sample_width)
            wf.setframerate(self._sample_rate)
            wf.writeframes(pcm)
        return buf.getvalue()


tts_service = TTSService()

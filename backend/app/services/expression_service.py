"""
Expression Service
------------------
Analyzes a JPEG video frame for facial expression and delivery cues
using Gemini Vision. Returns structured data — no local CV model needed.
"""
from __future__ import annotations

import base64
import json
import logging

from google import genai
from google.genai import types

from app.config.settings import settings
from app.models.schemas import ExpressionData
from app.services.gemini_client import get_gemini_client

logger = logging.getLogger(__name__)

_SYSTEM = """You are analyzing a video frame of someone presenting a seminar.
Look at their face and body language. Return ONLY a JSON object with these fields:
- dominant: one of "confident", "nervous", "engaged", "neutral", "confused", "happy", "bored"
- confidence: float 0.0–1.0 (how certain you are about your reading)
- eye_contact: true if they appear to be looking toward the camera/audience, false if looking away
- note: one short observation (max 10 words), e.g. "Appears relaxed, good eye contact" or "Looking at notes frequently"

Return raw JSON only, no markdown fences."""


class ExpressionService:
    def __init__(self) -> None:
        self._client = get_gemini_client()
        self._model = settings.gemini.llm_model

    def analyze_frame(self, image_b64: str) -> ExpressionData:
        try:
            image_bytes = base64.b64decode(image_b64)
            response = self._client.models.generate_content(
                model=self._model,
                contents=[
                    types.Part.from_bytes(data=image_bytes, mime_type="image/jpeg"),
                    _SYSTEM,
                ],
                config=types.GenerateContentConfig(
                    temperature=0.1,
                    max_output_tokens=128,
                ),
            )
            raw = response.text.strip()
            if raw.startswith("```"):
                raw = raw.split("```")[1]
                if raw.startswith("json"):
                    raw = raw[4:]
                raw = raw.strip()

            data = json.loads(raw)
            return ExpressionData(
                dominant=data.get("dominant", "neutral"),
                confidence=float(data.get("confidence", 0.5)),
                eye_contact=bool(data.get("eye_contact", True)),
                note=data.get("note", ""),
            )
        except Exception as exc:
            logger.warning("ExpressionService: analysis failed — %s", exc)
            return ExpressionData()


expression_service = ExpressionService()

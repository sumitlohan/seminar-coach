"""
Feedback Service
----------------
Uses Gemini to:
  1. generate_slide_feedback  — post-slide analysis (coverage, delivery notes)
  2. generate_session_report  — end-of-session overall report
"""
from __future__ import annotations

import json
import logging
import re
import time

from google import genai
from google.genai import types
from google.genai.errors import ClientError, ServerError

from app.config.settings import settings
from app.models.schemas import SegmentAnalysis, QASession, SessionReport, SlideScore, QAScore

logger = logging.getLogger(__name__)
_RETRY_DELAYS = (5, 15, 30)

_FILLER_WORDS = {"um", "uh", "like", "basically", "literally", "right", "you know", "so", "actually", "honestly"}

_SLIDE_FEEDBACK_SYSTEM = """You are coaching someone preparing to deliver a seminar.
Given: the slide text, what the presenter said, their pace (WPM), and filler word count.

Return ONLY a JSON object:
{
  "coverage_score": 0.0-1.0,
  "coverage_note": "one sentence on what key points were missed or well covered",
  "delivery_note": "one sentence on pace and clarity",
  "overall": "one short actionable suggestion for this slide"
}"""

_REPORT_SYSTEM = """You are generating an end-of-session coaching report for a seminar presenter.
Given per-slide metrics and Q&A performance, produce an overall assessment.

Return ONLY a JSON object:
{
  "overall_grade": "A|B|C|D|F",
  "delivery_score": 0.0-1.0,
  "content_score": 0.0-1.0,
  "qa_score": 0.0-1.0,
  "top_recommendations": ["recommendation 1", "recommendation 2", "recommendation 3"],
  "summary": "2-3 sentence overall summary of performance"
}"""


class FeedbackService:
    def __init__(self) -> None:
        self._client = genai.Client(api_key=settings.gemini.api_key)
        self._models = settings.gemini.get_llm_models()

    def analyze_transcript_metrics(self, transcript: str, duration_seconds: float) -> dict:
        """Compute pace WPM and filler word counts from transcript."""
        words = transcript.split()
        word_count = len(words)
        pace_wpm = (word_count / duration_seconds * 60) if duration_seconds > 0 else 0.0

        lower_words = [w.lower().strip(".,?!") for w in words]
        found_fillers = [w for w in lower_words if w in _FILLER_WORDS]
        filler_count = len(found_fillers)

        return {
            "pace_wpm": round(pace_wpm, 1),
            "filler_count": filler_count,
            "filler_words": list(set(found_fillers)),
        }

    def generate_slide_feedback(
        self,
        slide_text: str,
        transcript: str,
        pace_wpm: float,
        filler_count: int,
    ) -> dict:
        prompt = (
            f"Slide content:\n{slide_text}\n\n"
            f"What presenter said:\n{transcript}\n\n"
            f"Speaking pace: {pace_wpm:.0f} WPM (ideal: 120-160 WPM)\n"
            f"Filler words used: {filler_count}\n\n"
            "Generate feedback."
        )

        raw = self._call_gemini(prompt, _SLIDE_FEEDBACK_SYSTEM, temperature=0.3, max_tokens=512)
        raw = self._strip_fences(raw)

        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            logger.warning("FeedbackService: failed to parse slide feedback JSON")
            return {
                "coverage_score": 0.5,
                "coverage_note": "Unable to analyze coverage.",
                "delivery_note": f"Pace was {pace_wpm:.0f} WPM.",
                "overall": "Continue practicing this slide.",
            }

    def generate_session_report(
        self,
        session_id: str,
        segments: list[SegmentAnalysis],
        qa_sessions: list[QASession],
        total_duration_minutes: float,
    ) -> SessionReport:
        # Build summary for Gemini
        slide_summaries = [
            f"Slide {s.slide_index + 1}: pace={s.pace_wpm:.0f}wpm, fillers={s.filler_count}, coverage={s.coverage_score:.2f} — {s.feedback_text[:100]}"
            for s in segments
        ]

        qa_summaries = []
        for qa in qa_sessions:
            for q in qa.questions:
                if q.score is not None:
                    qa_summaries.append(
                        f"Q: {q.text[:80]} | score={q.score:.2f} | {q.feedback or ''}"
                    )

        prompt = (
            f"Session duration: {total_duration_minutes:.1f} minutes\n\n"
            f"Per-slide performance:\n" + "\n".join(slide_summaries) + "\n\n"
            f"Q&A performance:\n" + ("\n".join(qa_summaries) if qa_summaries else "No Q&A conducted") + "\n\n"
            "Generate the session report."
        )

        raw = self._call_gemini(prompt, _REPORT_SYSTEM, temperature=0.3, max_tokens=1024)
        raw = self._strip_fences(raw)

        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            data = {
                "overall_grade": "B",
                "delivery_score": 0.7,
                "content_score": 0.7,
                "qa_score": 0.7,
                "top_recommendations": ["Keep practicing your delivery.", "Review slide coverage.", "Prepare for tough questions."],
                "summary": "Session completed.",
            }

        slide_scores = [
            SlideScore(
                slide_index=s.slide_index,
                pace_wpm=s.pace_wpm,
                filler_count=s.filler_count,
                coverage_score=s.coverage_score,
                feedback=s.feedback_text,
            )
            for s in segments
        ]

        qa_scores = []
        for qa in qa_sessions:
            for q in qa.questions:
                if q.score is not None:
                    qa_scores.append(QAScore(
                        question=q.text,
                        question_type=q.question_type.value,
                        score=q.score,
                        feedback=q.feedback or "",
                    ))

        return SessionReport(
            session_id=session_id,
            overall_grade=data.get("overall_grade", "B"),
            delivery_score=data.get("delivery_score", 0.7),
            content_score=data.get("content_score", 0.7),
            qa_score=data.get("qa_score", 0.7) if qa_scores else 0.0,
            slide_scores=slide_scores,
            qa_scores=qa_scores,
            top_recommendations=data.get("top_recommendations", []),
            total_duration_minutes=total_duration_minutes,
        )

    # ── Internal ──────────────────────────────────────────────────────────────

    def _call_gemini(self, contents: str, system: str, temperature: float, max_tokens: int) -> str:
        last_exc: Exception | None = None
        for model in self._models:
            config = types.GenerateContentConfig(
                system_instruction=system,
                temperature=temperature,
                max_output_tokens=max_tokens,
                thinking_config=types.ThinkingConfig(thinking_budget=0) if "2.5" in model else None,
            )
            try:
                return self._try_with_retries(model, contents, config)
            except ClientError as exc:
                s = str(exc)
                if "RESOURCE_EXHAUSTED" in s or "NOT_FOUND" in s or "PERMISSION_DENIED" in s:
                    logger.warning("FeedbackService: model %s unavailable (%s), trying next", model, s[:80])
                    last_exc = exc
                    continue
                raise
            except ServerError as exc:
                last_exc = exc
                continue
        raise last_exc  # type: ignore[misc]

    def _try_with_retries(self, model: str, contents: str, config) -> str:
        for attempt, delay in enumerate(_RETRY_DELAYS, start=1):
            try:
                resp = self._client.models.generate_content(model=model, contents=contents, config=config)
                return resp.text.strip()
            except ServerError as exc:
                logger.warning("FeedbackService: attempt %d failed, retry in %ds", attempt, delay)
                time.sleep(delay)
        resp = self._client.models.generate_content(model=model, contents=contents, config=config)
        return resp.text.strip()

    @staticmethod
    def _strip_fences(raw: str) -> str:
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
        return raw.strip()


feedback_service = FeedbackService()

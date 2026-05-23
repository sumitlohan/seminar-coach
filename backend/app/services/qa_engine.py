"""
QA Engine (v2)
--------------
Slide-aware, audience-calibrated question generation with:
  - Slide phase detection (intro / core / deep / conclusion)
  - Audience profile calibration (vocabulary, depth, question-type weighting)
  - JSON parse retry (up to 3 attempts before falling back to a safe question)
  - Per-question follow-up tracking (root_question_id stored on QAQuestion)
"""
from __future__ import annotations

import json
import logging
import time
from typing import Optional

from google.genai import types
from google.genai.errors import ClientError, ServerError

from app.config.settings import settings
from app.models.schemas import (
    AudienceProfile, TechnicalLevel,
    QAQuestion, QuestionType, new_id,
)
from app.services.gemini_client import get_gemini_client

logger = logging.getLogger(__name__)
_RETRY_DELAYS = (5, 15, 30)
_MAX_PARSE_RETRIES = 2  # how many times to retry on JSON parse failure

_EVAL_SYSTEM = """You are evaluating a seminar presenter's answer to a question during practice.
Be constructive but honest — this is for their improvement.

Given:
- The question asked
- Key points the answer should cover
- The presenter's actual answer

Return ONLY a JSON object:
{
  "score": 0.0-1.0,
  "feedback": "one sentence of specific, constructive feedback",
  "follow_up": "a follow-up or cross-question if answer was vague/partial, else null",
  "model_answer_hint": "brief hint of what a good answer would include (shown if score < 0.5)"
}

Score guide: 1.0 = complete and clear, 0.7 = mostly good, 0.5 = partial, 0.3 = vague, 0.0 = wrong/no answer."""


# ── Phase & audience helpers ───────────────────────────────────────────────────

def _get_phase_info(fraction: float) -> dict:
    """
    Return question-generation guidance based on how far through the deck
    the presenter is (fraction = slides_covered / total_slides, 0–1).
    """
    if fraction <= 0.20:
        return {
            "phase": "intro",
            "q_count": "2-3",
            "type_emphasis": "factual and clarification",
            "depth_note": (
                "This is an introductory section. Keep questions simple and foundational — "
                "focus on recall and basic understanding. Avoid deep analysis."
            ),
        }
    elif fraction <= 0.70:
        return {
            "phase": "core",
            "q_count": "3-4",
            "type_emphasis": "conceptual, application, and factual",
            "depth_note": (
                "This is a core content section. Mix recall with deeper 'why/how' questions "
                "and practical application scenarios."
            ),
        }
    elif fraction <= 0.90:
        return {
            "phase": "deep",
            "q_count": "4-5",
            "type_emphasis": "critical, application, and conceptual",
            "depth_note": (
                "This is a deep/advanced section. Prioritize critical analysis, edge cases, "
                "and challenging application scenarios. Push the presenter to think rigorously."
            ),
        }
    else:
        return {
            "phase": "conclusion",
            "q_count": "2-3",
            "type_emphasis": "conceptual (synthesis) and application",
            "depth_note": (
                "This is the conclusion section. Focus on synthesis questions that connect ideas "
                "across the full presentation and explore broader implications."
            ),
        }


def _get_audience_note(audience_profile: Optional[AudienceProfile]) -> str:
    if not audience_profile:
        return "Assume a mixed intermediate audience."

    note = (
        f"Target audience: {audience_profile.audience_type.value}. "
        f"Technical level: {audience_profile.technical_level.value}. "
    )
    if audience_profile.context:
        note += f"Additional context: {audience_profile.context}. "

    if audience_profile.technical_level == TechnicalLevel.beginner:
        note += (
            "Use simple, jargon-free language. Focus on foundational understanding and avoid "
            "highly technical or nuanced questions."
        )
    elif audience_profile.technical_level == TechnicalLevel.intermediate:
        note += (
            "Use moderate technical depth. Assume some domain knowledge. "
            "Questions can involve standard terminology and expect reasoned explanations."
        )
    else:  # Advanced
        note += (
            "Use full technical depth. Assume strong domain knowledge. "
            "Challenge with edge cases, counter-arguments, and precise technical detail."
        )
    return note


def _build_gen_system(phase_info: dict, aud_note: str) -> str:
    return f"""You are a sharp, curious audience member at a seminar.
Given a transcript of what the presenter just covered and the slide text, generate {phase_info['q_count']} questions.

Slide phase context: {phase_info['depth_note']}
Emphasize these question types: {phase_info['type_emphasis']}.

Audience calibration: {aud_note}

Question type guide:
- factual: recall of specific points they stated
- conceptual: understanding of why or how something works
- application: how they would apply the concept in a real scenario
- critical: devil's advocate or counter-argument
- clarification: something mentioned unclearly or briefly

CRITICAL RULE: Only ask about content already covered in the transcript and slides shown above.
Do NOT ask about topics, slides, or concepts not yet presented.

Return ONLY a JSON array. Each element:
{{
  "text": "the question",
  "type": "factual|conceptual|application|critical|clarification",
  "expected_key_points": ["key point 1", "key point 2"]
}}

No markdown, no explanation outside the JSON array."""


# ── Engine class ───────────────────────────────────────────────────────────────

class QAEngine:
    def __init__(self) -> None:
        self._client = get_gemini_client()
        self._models = settings.gemini.get_llm_models()

    def generate_questions(
        self,
        qa_session_id: str,
        transcript: str,
        slide_texts: list[str],
        slide_index: int = 0,
        total_slides: int = 1,
        audience_profile: Optional[AudienceProfile] = None,
    ) -> list[QAQuestion]:
        """Generate slide-aware, audience-calibrated Q&A questions."""
        fraction = (slide_index + 1) / max(total_slides, 1)
        phase_info = _get_phase_info(fraction)
        aud_note = _get_audience_note(audience_profile)
        system = _build_gen_system(phase_info, aud_note)

        slide_content = "\n\n".join(
            f"[Slide {i + 1}]: {t}" for i, t in enumerate(slide_texts)
        )
        base_prompt = (
            f"Slide content covered:\n{slide_content}\n\n"
            f"What the presenter said:\n{transcript}\n\n"
            f"Generate {phase_info['q_count']} questions."
        )

        # Try up to _MAX_PARSE_RETRIES + 1 times on JSON parse failure
        items = None
        prompt = base_prompt
        for attempt in range(_MAX_PARSE_RETRIES + 1):
            raw = self._call_gemini(prompt, system, temperature=0.7, max_tokens=1024)
            raw = self._strip_fences(raw)
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, list) and len(parsed) > 0:
                    items = parsed
                    break
                else:
                    raise ValueError("Empty or non-list JSON")
            except (json.JSONDecodeError, ValueError) as exc:
                logger.warning("QAEngine: JSON parse failed (attempt %d/%d): %s",
                               attempt + 1, _MAX_PARSE_RETRIES + 1, exc)
                if attempt < _MAX_PARSE_RETRIES:
                    # Append a stricter instruction for the retry
                    prompt = base_prompt + (
                        "\n\nIMPORTANT: Your previous response was not valid JSON. "
                        "Return ONLY a valid JSON array — no markdown fences, no prose."
                    )

        if not items:
            logger.warning("QAEngine: all parse attempts failed — using fallback question")
            items = [{
                "text": "Can you summarize the main points you just covered?",
                "type": "conceptual",
                "expected_key_points": [],
            }]

        questions: list[QAQuestion] = []
        for i, item in enumerate(items):
            raw_type = item.get("type", "conceptual")
            try:
                q_type = QuestionType(raw_type)
            except ValueError:
                q_type = QuestionType.conceptual

            q = QAQuestion(
                id=new_id(),
                qa_session_id=qa_session_id,
                question_index=i,
                text=item.get("text", ""),
                question_type=q_type,
            )
            # Temporarily store expected_key_points for evaluation use
            q.follow_up_text = json.dumps(item.get("expected_key_points", []))
            questions.append(q)

        logger.info(
            "QAEngine: generated %d questions (phase=%s, audience=%s)",
            len(questions), phase_info["phase"],
            audience_profile.technical_level.value if audience_profile else "mixed",
        )
        return questions

    def evaluate_answer(
        self,
        question_text: str,
        expected_key_points: list[str],
        answer_transcript: str,
    ) -> dict:
        prompt = (
            f"Question: {question_text}\n\n"
            f"Key points expected: {json.dumps(expected_key_points)}\n\n"
            f"Presenter's answer: {answer_transcript}\n\n"
            "Evaluate the answer."
        )

        # Retry on parse failure
        result = None
        for attempt in range(_MAX_PARSE_RETRIES + 1):
            raw = self._call_gemini(prompt, _EVAL_SYSTEM, temperature=0.2, max_tokens=512)
            raw = self._strip_fences(raw)
            try:
                result = json.loads(raw)
                if isinstance(result, dict) and "score" in result:
                    break
                raise ValueError("Missing 'score' key")
            except (json.JSONDecodeError, ValueError) as exc:
                logger.warning("QAEngine: eval JSON parse failed (attempt %d): %s", attempt + 1, exc)

        if not result:
            logger.warning("QAEngine: evaluation parse failed — using fallback")
            result = {
                "score": 0.5,
                "feedback": "Could not evaluate automatically.",
                "follow_up": None,
                "model_answer_hint": "",
            }

        logger.info("QAEngine: answer score=%.2f", result.get("score", 0))
        return result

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
                    logger.warning("QAEngine: model %s unavailable (%s), trying next", model, s[:80])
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
                logger.warning("QAEngine: attempt %d on %s failed, retry in %ds", attempt, model, delay)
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


qa_engine = QAEngine()

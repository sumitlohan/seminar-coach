"""
QA Engine
---------
Uses Gemini to:
  1. generate_questions — produce 4-5 questions from covered transcript + slide text
  2. evaluate_answer    — score an answer and optionally produce a follow-up question
"""
from __future__ import annotations

import json
import logging
import time

from google import genai
from google.genai import types
from google.genai.errors import ClientError, ServerError

from app.config.settings import settings
from app.models.schemas import QAQuestion, QuestionType, new_id

logger = logging.getLogger(__name__)
_RETRY_DELAYS = (5, 15, 30)

_GEN_SYSTEM = """You are a sharp, curious audience member at a seminar.
Given a transcript of what the presenter just covered and the slide text, generate 4-5 questions to test their understanding.

Include a mix of:
- factual: recall of specific points they stated
- conceptual: understanding of why or how something works
- application: how they would apply the concept in a scenario
- critical: a devil's advocate or counter-argument question
- clarification: something they mentioned unclearly or briefly

Return ONLY a JSON array. Each element:
{
  "text": "the question",
  "type": "factual|conceptual|application|critical|clarification",
  "expected_key_points": ["key point 1", "key point 2"]
}

No markdown, no explanation outside the JSON array."""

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


class QAEngine:
    def __init__(self) -> None:
        self._client = genai.Client(api_key=settings.gemini.api_key)
        self._models = settings.gemini.get_llm_models()

    def generate_questions(
        self,
        qa_session_id: str,
        transcript: str,
        slide_texts: list[str],
    ) -> list[QAQuestion]:
        slide_content = "\n\n".join(
            f"[Slide {i+1}]: {t}" for i, t in enumerate(slide_texts)
        )
        prompt = (
            f"Slide content covered:\n{slide_content}\n\n"
            f"What the presenter said:\n{transcript}\n\n"
            "Generate 4-5 questions for Q&A."
        )

        raw = self._call_gemini(prompt, _GEN_SYSTEM, temperature=0.7, max_tokens=1024)
        raw = self._strip_fences(raw)

        try:
            items = json.loads(raw)
        except json.JSONDecodeError:
            logger.warning("QAEngine: failed to parse question JSON, using fallback")
            items = [{"text": "Can you summarize the main points you just covered?", "type": "conceptual", "expected_key_points": []}]

        questions: list[QAQuestion] = []
        for i, item in enumerate(items):
            q_type = item.get("type", "conceptual")
            try:
                q_type = QuestionType(q_type)
            except ValueError:
                q_type = QuestionType.conceptual

            questions.append(QAQuestion(
                id=new_id(),
                qa_session_id=qa_session_id,
                question_index=i,
                text=item.get("text", ""),
                question_type=q_type,
            ))
            # Store expected key points in question for evaluation context
            questions[-1].follow_up_text = json.dumps(item.get("expected_key_points", []))

        logger.info("QAEngine: generated %d questions", len(questions))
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

        raw = self._call_gemini(prompt, _EVAL_SYSTEM, temperature=0.2, max_tokens=512)
        raw = self._strip_fences(raw)

        try:
            result = json.loads(raw)
        except json.JSONDecodeError:
            logger.warning("QAEngine: failed to parse evaluation JSON")
            result = {"score": 0.5, "feedback": "Could not evaluate automatically.", "follow_up": None, "model_answer_hint": ""}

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

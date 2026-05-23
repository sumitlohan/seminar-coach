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
from app.models.schemas import (
    AudienceProfile, DimensionScores, FollowUpStats,
    SegmentAnalysis, QASession, SessionReport, SlideScore, QAScore,
)
from app.services.gemini_client import get_gemini_client

logger = logging.getLogger(__name__)
_RETRY_DELAYS = (5, 15, 30)

_FILLER_WORDS = {"um", "uh", "like", "basically", "literally", "right", "you know", "so", "actually", "honestly"}

_SLIDE_FEEDBACK_SYSTEM = """You are a strict seminar coach evaluating one slide of a presentation.
Given: slide text (source material), presenter transcript, pace (WPM), filler count, time spent.

────────────────────────────────────────────────────────────────────────
COVERAGE SCORE — measures DEPTH of explanation, NOT breadth of topics mentioned.

A presenter who simply reads or paraphrases bullet points scores ≤ 0.30,
even if they mentioned every bullet point on the slide.

Coverage score is HIGH (≥ 0.75) ONLY when ALL of:
  • The presenter explained WHY each concept matters, not just WHAT it is
  • They went beyond the slide text with elaboration, analogy, or example
  • They spent adequate time — a complex multi-point slide covered in under 60 seconds
    is always shallow (score ≤ 0.40 regardless of transcript content)
  • Their explanation is something a student who missed the slide could still learn from

Coverage score is LOW (≤ 0.40) when ANY of:
  • Time on slide was very short (≤ 45 seconds) for a non-trivial topic
  • Transcript is a near-literal reading of the slide text with no added explanation
  • Key concepts were named but not explained (what + why + how)
  • No concrete example, analogy, or real-world connection was given

IMPORTANT: Do NOT reward breadth. Mentioning 5 concepts in 30 seconds is worse than
explaining 2 concepts deeply in 90 seconds.
────────────────────────────────────────────────────────────────────────

Also evaluate:

PACE & DELIVERY: Ideal 120-160 WPM with strategic pauses. Too fast = rushing, too slow = monotone.
"SO WHAT?" FACTOR: Did they connect the concept to job interviews or real-world value?
  e.g. "This matters because in an interview you'll be asked..." or "In production, this causes..."
VERBAL CONNECTOR: Did they bridge INTO this slide from the previous one?
  e.g. "Now that we understand X, let's look at how Y builds on it..."
AUDIENCE ENGAGEMENT: Did they use a rhetorical/anticipatory question?
  e.g. "You might be wondering why..." or "What do you think happens when..."
SIMPLICITY: Was language accessible? Jargon explained for the audience?
STORYTELLING: Did they use a personal example or relatable narrative (not "imagine Alice...")?

Return ONLY a JSON object:
{
  "coverage_score": 0.0-1.0,
  "coverage_note": "specific sentence: what depth was missing OR what made it strong",
  "delivery_note": "one sentence on pace, pauses, and clarity of speech",
  "overall": "the single most impactful improvement for this specific slide",
  "guidelines_check": {
    "so_what_present": true/false,
    "verbal_connector_present": true/false,
    "audience_engagement_present": true/false,
    "storytelling_present": true/false,
    "simplicity_score": 0.0-1.0
  }
}"""

_REPORT_SYSTEM = """You are a strict seminar coaching expert generating an end-of-session report.
Evaluate the presenter against professional delivery guidelines. Be honest — do NOT inflate scores.

TECHNICAL (score each 0.0-1.0):
- clarity: Clear speech, logical structure, easy-to-follow explanations
- pace_flow: 120-160 WPM with strategic pauses; verbal connectors between slides (e.g. "Now that we understand X, let's look at Y...")
- vocabulary: Appropriate word choice; technical terms used precisely for the audience level
- simplicity: Complex ideas made accessible; jargon always explained; matches stated audience level

PRESENCE (score each 0.0-1.0):
- energy: Enthusiasm and vitality; avoids flat monotone; vocal variety in pitch and pacing
- confidence: Authoritative, well-prepared delivery; low filler-word use; sounds ready and rehearsed
- body_language: Eye contact with camera; natural gestures; open posture (use expression analysis data)
- professionalism: On-topic, structured, educational tone; no company branding or career advice

ENGAGEMENT (score each 0.0-1.0):
- interaction_ability: "So What?" framing used — explicitly connects concepts to real-world value, jobs, or interviews; rhetorical/anticipatory questions used to simulate interaction
- use_of_pauses: Strategic micro-pauses inserted after key concepts; not rushing; gives students time to absorb
- qa_handling: Complete, accurate answers; graceful deflection of off-topic questions; no career advice given

SCORING RULES:
- A score below 0.5 means the presenter clearly failed this dimension — use it freely when warranted.
- If no verbal connectors were used, pace_flow cannot exceed 0.5.
- If no "So What?" framing was used on any slide, interaction_ability cannot exceed 0.4.
- If filler words exceeded 10 total, confidence is penalized (cap at 0.6).
- If incomplete deck coverage was noted in the data, delivery_score and content_score must reflect that.

RECOMMENDATIONS RULE — this is critical:
- Write ONE specific, actionable recommendation for EVERY dimension that scored below 0.60.
- Sort recommendations by score ascending (most critical weak spot first).
- Do NOT cap at 3. If 7 dimensions are weak, write 7 recommendations.
- Every recommendation MUST:
  a) Name the dimension it addresses (e.g. "Q&A Handling — ")
  b) Describe the specific problem observed (e.g. "answers were incomplete and vague")
  c) Give a concrete technique from the delivery guidelines to fix it
     (e.g. "Prepare 5 anticipated questions before each session. When you don't know an answer, say
      'Great question — let me follow up on that' rather than guessing.")
- Do NOT write generic advice like "practice more", "keep up the good work", or "improve your delivery".
- Dimensions ≥ 0.60 do NOT need a recommendation.

SUMMARY RULE:
- Be specific and honest. Name the strongest and weakest dimensions by name.
- Identify the key pattern (e.g. "rushes through content without elaborating", "no So What? framing").
- 3-4 sentences.

Return ONLY a JSON object:
{
  "delivery_score": 0.0-1.0,
  "content_score": 0.0-1.0,
  "qa_score": 0.0-1.0,
  "dimension_scores": {
    "clarity": 0.0-1.0,
    "pace_flow": 0.0-1.0,
    "vocabulary": 0.0-1.0,
    "simplicity": 0.0-1.0,
    "energy": 0.0-1.0,
    "confidence": 0.0-1.0,
    "body_language": 0.0-1.0,
    "professionalism": 0.0-1.0,
    "interaction_ability": 0.0-1.0,
    "use_of_pauses": 0.0-1.0,
    "qa_handling": 0.0-1.0
  },
  "top_recommendations": ["Dimension — problem observed. Specific technique to fix it.", "..."],
  "summary": "3-4 specific, honest sentences naming strengths and key weaknesses"
}"""


class FeedbackService:
    def __init__(self) -> None:
        self._client = get_gemini_client()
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
        duration_seconds: float = 0.0,
    ) -> dict:
        word_count = len(transcript.split()) if transcript else 0
        time_note = ""
        if duration_seconds > 0:
            m, s = divmod(int(duration_seconds), 60)
            time_note = f"Time spent on this slide: {m}m {s}s ({duration_seconds:.0f} seconds total)\n"
            if duration_seconds < 45 and word_count > 0:
                time_note += "⚠ Very short — depth evaluation should reflect the brevity.\n"
            elif duration_seconds < 90 and word_count > 20:
                time_note += "⚠ Brief — check whether concepts were truly explained or just mentioned.\n"

        prompt = (
            f"Slide content:\n{slide_text}\n\n"
            f"What presenter said:\n{transcript}\n\n"
            f"Speaking pace: {pace_wpm:.0f} WPM (ideal: 120-160 WPM)\n"
            f"Filler words used: {filler_count}\n"
            + time_note
            + "\nEvaluate depth and quality of this slide's presentation against the guidelines."
        )

        raw = self._call_gemini(prompt, _SLIDE_FEEDBACK_SYSTEM, temperature=0.3, max_tokens=600)
        raw = self._strip_fences(raw)

        try:
            result = json.loads(raw)
        except json.JSONDecodeError:
            logger.warning("FeedbackService: failed to parse slide feedback JSON")
            result = {
                "coverage_score": 0.5,
                "coverage_note": "Unable to analyze coverage.",
                "delivery_note": f"Pace was {pace_wpm:.0f} WPM.",
                "overall": "Continue practising this slide.",
            }

        # Promote guidelines_check fields to the top level so ws.py can include them
        # in the slide_feedback WebSocket event (frontend uses them for indicators)
        gc = result.pop("guidelines_check", {})
        if gc:
            result["so_what_present"] = gc.get("so_what_present", False)
            result["verbal_connector_present"] = gc.get("verbal_connector_present", False)
            result["audience_engagement_present"] = gc.get("audience_engagement_present", False)
            result["storytelling_present"] = gc.get("storytelling_present", False)
            result["simplicity_score"] = float(gc.get("simplicity_score", 0.5))

        return result

    def generate_session_report(
        self,
        session_id: str,
        segments: list[SegmentAnalysis],
        qa_sessions: list[QASession],
        total_duration_minutes: float,
        audience_profile: "AudienceProfile | None" = None,
        follow_up_stats: "FollowUpStats | None" = None,
        total_slides: int = 0,
    ) -> SessionReport:
        from collections import Counter as _Counter

        slides_presented = len(segments)
        # Slide coverage ratio: how much of the deck was actually presented
        # If total_slides unknown, treat as fully covered (no penalty)
        if total_slides > 0 and slides_presented < total_slides:
            slide_coverage_ratio = slides_presented / total_slides
        else:
            slide_coverage_ratio = 1.0

        # Aggregate filler words across all slides
        all_filler_words: list[str] = []
        for s in segments:
            all_filler_words.extend(s.filler_words)
        filler_counter = _Counter(all_filler_words)
        total_fillers = sum(filler_counter.values())

        filler_note = ""
        if filler_counter:
            top_fillers = ", ".join(
                f'"{w}" ×{c}' for w, c in filler_counter.most_common(5)
            )
            filler_note = (
                f"\nFiller word usage: {total_fillers} total — most used: {top_fillers}.\n"
            )

        # Build summary for Gemini
        slide_summaries = []
        for s in segments:
            line = (
                f"Slide {s.slide_index + 1}: pace={s.pace_wpm:.0f}wpm, fillers={s.filler_count}, "
                f"coverage={s.coverage_score:.2f}"
            )
            if s.filler_words:
                line += f" [filler words: {', '.join(s.filler_words[:4])}]"
            if s.feedback_text:
                line += f" — {s.feedback_text[:100]}"
            slide_summaries.append(line)

        coverage_note = ""
        if total_slides > 0:
            coverage_note = (
                f"\nDECK COVERAGE: Only {slides_presented} of {total_slides} slides were presented "
                f"({slide_coverage_ratio:.0%} coverage). This is a significant penalty for content "
                f"and delivery scores — an incomplete presentation cannot score above 0.5 on content.\n"
            )

        # Aggregate expression analysis across all slides for presence/body-language scoring
        expr_note = ""
        expr_summaries = [s.expression_summary for s in segments if s.expression_summary]
        if expr_summaries:
            from collections import Counter
            expr_counts: Counter = Counter()
            eye_pcts: list[float] = []
            for es in expr_summaries:
                for k, v in es.get("distribution", {}).items():
                    expr_counts[k] += v
                if "eye_contact_pct" in es:
                    eye_pcts.append(es["eye_contact_pct"])
            total_expr = sum(expr_counts.values()) or 1
            positive = (
                expr_counts.get("confident", 0)
                + expr_counts.get("engaged", 0)
                + expr_counts.get("happy", 0)
            )
            nervous = expr_counts.get("nervous", 0)
            dominant = expr_counts.most_common(1)[0][0] if expr_counts else "neutral"
            avg_eye = round(sum(eye_pcts) / len(eye_pcts)) if eye_pcts else 100
            expr_note = (
                f"\nExpression analysis: dominant={dominant}, "
                f"positive={round(positive / total_expr * 100)}%, "
                f"nervous={round(nervous / total_expr * 100)}%, "
                f"avg eye contact={avg_eye}%.\n"
            )

        # Aggregate per-slide guidelines compliance data from expression_summary
        guidelines_hits: dict[str, list[bool]] = {
            k: [] for k in ("so_what_present", "verbal_connector_present",
                            "audience_engagement_present", "storytelling_present")
        }
        simplicity_scores_list: list[float] = []
        for s in segments:
            gf = (s.expression_summary or {}).get("guidelines", {})
            for key in guidelines_hits:
                v = gf.get(key)
                if v is not None:
                    guidelines_hits[key].append(bool(v))
            simp = gf.get("simplicity_score")
            if simp is not None:
                simplicity_scores_list.append(float(simp))

        guidelines_note = ""
        any_guidelines = any(guidelines_hits.values())
        if any_guidelines:
            def _pct(lst: list[bool]) -> int:
                return round(sum(lst) / len(lst) * 100) if lst else 0

            guidelines_note = (
                "\nPer-slide guidelines compliance:"
                f"\n  'So What?' framing used: {_pct(guidelines_hits['so_what_present'])}% of slides"
                f"\n  Verbal connectors used: {_pct(guidelines_hits['verbal_connector_present'])}% of slides"
                f"\n  Audience engagement questions: {_pct(guidelines_hits['audience_engagement_present'])}% of slides"
                f"\n  Storytelling / personal examples: {_pct(guidelines_hits['storytelling_present'])}% of slides"
            )
            if simplicity_scores_list:
                avg_simp = round(sum(simplicity_scores_list) / len(simplicity_scores_list) * 100)
                guidelines_note += f"\n  Avg simplicity score: {avg_simp}%"
            guidelines_note += "\n"

        qa_summaries = []
        for qa in qa_sessions:
            for q in qa.questions:
                if q.score is not None and q.root_question_id is None:
                    fu_note = f", needed {q.follow_up_count} follow-up(s)" if q.follow_up_count else ""
                    qa_summaries.append(
                        f"Q: {q.text[:80]} | score={q.score:.2f}{fu_note} | {q.feedback or ''}"
                    )

        audience_note = ""
        if audience_profile:
            audience_note = (
                f"\nTarget audience: {audience_profile.audience_type.value}, "
                f"technical level: {audience_profile.technical_level.value}"
                + (f", context: {audience_profile.context}" if audience_profile.context else "")
                + ". Calibrate vocabulary and simplicity scores accordingly.\n"
            )

        prompt = (
            f"Session duration: {total_duration_minutes:.1f} minutes\n"
            + audience_note
            + coverage_note
            + expr_note
            + guidelines_note
            + filler_note
            + f"\nPer-slide performance ({slides_presented} slide(s) presented):\n"
            + "\n".join(slide_summaries) + "\n\n"
            + f"Q&A performance:\n"
            + ("\n".join(qa_summaries) if qa_summaries else "No Q&A conducted")
            + "\n\nGenerate the strict coaching report. Requirements:\n"
            "1. ALL 11 dimension_scores must be present.\n"
            "2. Use expression analysis + guidelines compliance data to score body_language, "
            "energy, confidence, interaction_ability, use_of_pauses accurately.\n"
            "3. top_recommendations MUST address the 3 lowest-scoring dimensions with specific, "
            "actionable advice referencing the delivery guidelines (verbal connectors, So What? "
            "framing, strategic pauses, etc.). No generic advice.\n"
            "4. Apply deck coverage penalty to delivery_score and content_score.\n"
        )

        raw = self._call_gemini(prompt, _REPORT_SYSTEM, temperature=0.3, max_tokens=1200)
        raw = self._strip_fences(raw)

        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            logger.warning("FeedbackService: failed to parse session report JSON — using stub")
            data = {
                "delivery_score": 0.5,
                "content_score": 0.5,
                "qa_score": 0.0,
                "dimension_scores": {},
                "top_recommendations": [
                    "Add verbal connectors between every slide to bridge concepts clearly.",
                    "Use 'So What?' framing — explicitly connect each concept to job interviews or real-world use.",
                    "Insert strategic pauses after key points so students have time to absorb the material.",
                ],
                "summary": "Session data was collected but the AI report could not be generated.",
            }

        slide_scores = [
            SlideScore(
                slide_index=s.slide_index,
                pace_wpm=s.pace_wpm,
                filler_count=s.filler_count,
                filler_words=s.filler_words,
                coverage_score=s.coverage_score,
                feedback=s.feedback_text,
            )
            for s in segments
        ]

        # Only include root questions in qa_scores; follow-ups are detail noise
        qa_scores = []
        for qa in qa_sessions:
            for q in qa.questions:
                if q.score is not None and q.root_question_id is None:
                    qa_scores.append(QAScore(
                        question=q.text,
                        question_type=q.question_type.value,
                        score=q.score,
                        feedback=q.feedback or "",
                        follow_up_count=q.follow_up_count,
                    ))

        # ── Dimension scores ──────────────────────────────────────────────────
        # Always return a DimensionScores object (never None) so the frontend
        # always has a panel to render — all-zero scores show "Needs focus".
        dim_data = data.get("dimension_scores") or {}
        dimension_scores = DimensionScores(
            clarity=float(dim_data.get("clarity", 0.0)),
            pace_flow=float(dim_data.get("pace_flow", 0.0)),
            vocabulary=float(dim_data.get("vocabulary", 0.0)),
            simplicity=float(dim_data.get("simplicity", 0.0)),
            energy=float(dim_data.get("energy", 0.0)),
            confidence=float(dim_data.get("confidence", 0.0)),
            body_language=float(dim_data.get("body_language", 0.0)),
            professionalism=float(dim_data.get("professionalism", 0.0)),
            interaction_ability=float(dim_data.get("interaction_ability", 0.0)),
            use_of_pauses=float(dim_data.get("use_of_pauses", 0.0)),
            qa_handling=float(dim_data.get("qa_handling", 0.0)),
        )

        # ── Apply slide-coverage penalty to delivery & content scores ─────────
        # Content: you cannot score well on slides you never presented.
        # Delivery: partially penalized — how you presented matters, but not finishing is a miss.
        raw_delivery = float(data.get("delivery_score", 0.5))
        raw_content  = float(data.get("content_score",  0.5))
        delivery_score = round(raw_delivery * (0.5 + 0.5 * slide_coverage_ratio), 2)
        content_score  = round(raw_content  * slide_coverage_ratio, 2)
        qa_score_val   = float(data.get("qa_score", 0.0)) if qa_scores else 0.0

        # ── Overall score: weighted composite, strictly derived in code ────────
        # Weights: delivery 40%, content 40%, Q&A 20% (or 50/50 with no Q&A)
        if qa_scores:
            overall_score = round(
                0.40 * delivery_score + 0.40 * content_score + 0.20 * qa_score_val, 2
            )
        else:
            overall_score = round(0.50 * delivery_score + 0.50 * content_score, 2)

        # ── Final grade: derived strictly from overall_score, not from Gemini ──
        if overall_score >= 0.85:
            overall_grade = "A"
        elif overall_score >= 0.70:
            overall_grade = "B"
        elif overall_score >= 0.55:
            overall_grade = "C"
        elif overall_score >= 0.40:
            overall_grade = "D"
        else:
            overall_grade = "F"

        return SessionReport(
            session_id=session_id,
            overall_grade=overall_grade,
            overall_score=overall_score,
            delivery_score=delivery_score,
            content_score=content_score,
            qa_score=round(qa_score_val, 2),
            slides_presented=slides_presented,
            total_slides=total_slides,
            slide_scores=slide_scores,
            qa_scores=qa_scores,
            top_recommendations=data.get("top_recommendations", []),
            total_duration_minutes=total_duration_minutes,
            follow_up_stats=follow_up_stats,
            audience_profile=audience_profile,
            dimension_scores=dimension_scores,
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

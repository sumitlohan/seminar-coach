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

# Human-readable labels for the 11 evaluation dimensions (used when building recommendations)
_DIM_LABELS: dict[str, str] = {
    "clarity":            "Clarity",
    "pace_flow":          "Pace & Flow",
    "vocabulary":         "Vocabulary",
    "simplicity":         "Simplicity",
    "energy":             "Energy",
    "confidence":         "Confidence",
    "body_language":      "Body Language",
    "professionalism":    "Professionalism",
    "interaction_ability": "Interaction Ability",
    "use_of_pauses":      "Use of Pauses",
    "qa_handling":        "Q&A Handling",
}

# Guaranteed fallback recommendations (used when Gemini returns null for a weak dimension)
# All are specific, actionable, and rooted in the delivery guidelines.
_DIM_FALLBACK: dict[str, str] = {
    "clarity": (
        "Structure every explanation as: What → Why → How. Before presenting, "
        "distil each slide's main idea into 1-2 sentences and rehearse them out loud."
    ),
    "pace_flow": (
        "Target 120-160 WPM and bridge every slide transition with a verbal connector — "
        "e.g. 'Now that we understand X, let's see how Y builds on it…'"
    ),
    "vocabulary": (
        "Define technical terms immediately on first use. List all jargon before your session "
        "and prepare a plain-language definition for each one."
    ),
    "simplicity": (
        "Use an analogy for every complex concept. Ask yourself: could a complete beginner follow this? "
        "If not, add a real-world comparison before diving into the technical detail."
    ),
    "energy": (
        "Actively vary your pitch and volume — raise your voice on key insights, slow down on critical "
        "points. Avoid reading notes in a flat monotone; modulate like you're telling a story."
    ),
    "confidence": (
        "Rehearse the session out loud at least twice. Replace every filler word (um, uh, like) with "
        "a deliberate 1-second pause — silence sounds authoritative, fillers sound unprepared."
    ),
    "body_language": (
        "Look directly into the webcam, not at the screen. Position your speaker notes as close to "
        "the camera as possible and use natural hand gestures to emphasise key points."
    ),
    "professionalism": (
        "Keep every answer strictly within the educational topic. For off-topic or career questions, "
        "say 'That's outside today's scope — let's refocus on…' and pivot back immediately."
    ),
    "interaction_ability": (
        "After every key concept, explicitly connect it to real-world value: 'So what does this mean "
        "for you in a job interview? In production systems?' Make this a habit on every single slide."
    ),
    "use_of_pauses": (
        "Insert a deliberate 2-second pause after each key concept before moving on. "
        "This gives the audience time to absorb the idea and prevents the session feeling rushed."
    ),
    "qa_handling": (
        "Prepare at least 5 anticipated questions before the session. When you don't know an answer, "
        "say 'Great question — I'll follow up on that' rather than guessing or admitting ignorance."
    ),
}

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

DIMENSION RECOMMENDATIONS — fill ALL 11 keys in dimension_recommendations:
- For each dimension scoring < 0.60: write the specific problem you observed AND a concrete fix.
  Do NOT name the dimension in the text (the key already names it).
  Do NOT say "practice more" or give generic advice. Be specific to what happened in this session.
- For each dimension scoring >= 0.60: set its value to null.
- You MUST provide all 11 keys — do not skip any.

SUMMARY RULE:
- Name the strongest dimension and the weakest dimension explicitly.
- Identify the key recurring pattern (e.g. "rushed through content without elaborating the concepts").
- 3-4 specific, honest sentences. No generic praise.

Return ONLY a JSON object (no markdown fences):
{
  "delivery_score": 0.0-1.0,
  "qa_score": 0.0-1.0,
  "dimension_scores": {
    "clarity": 0.0-1.0, "pace_flow": 0.0-1.0, "vocabulary": 0.0-1.0, "simplicity": 0.0-1.0,
    "energy": 0.0-1.0, "confidence": 0.0-1.0, "body_language": 0.0-1.0, "professionalism": 0.0-1.0,
    "interaction_ability": 0.0-1.0, "use_of_pauses": 0.0-1.0, "qa_handling": 0.0-1.0
  },
  "dimension_recommendations": {
    "clarity": "problem + fix OR null",
    "pace_flow": "problem + fix OR null",
    "vocabulary": "problem + fix OR null",
    "simplicity": "problem + fix OR null",
    "energy": "problem + fix OR null",
    "confidence": "problem + fix OR null",
    "body_language": "problem + fix OR null",
    "professionalism": "problem + fix OR null",
    "interaction_ability": "problem + fix OR null",
    "use_of_pauses": "problem + fix OR null",
    "qa_handling": "problem + fix OR null"
  },
  "summary": "3-4 specific sentences naming strongest dimension, weakest dimension, and key pattern"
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

        audience_note = ""
        if audience_profile:
            audience_note = (
                f"\nTarget audience: {audience_profile.audience_type.value}, "
                f"technical level: {audience_profile.technical_level.value}"
                + (f", context: {audience_profile.context}" if audience_profile.context else "")
                + ". Calibrate vocabulary and simplicity scores accordingly.\n"
            )

        # Build Q&A summary for Gemini: include ALL answered questions (root + follow-ups)
        qa_summaries: list[str] = []
        for qa in qa_sessions:
            for q in qa.questions:
                if q.score is not None:
                    fu_note = f", needed {q.follow_up_count} follow-up(s)" if q.follow_up_count else ""
                    fu_label = "(follow-up) " if q.root_question_id is not None else ""
                    qa_summaries.append(
                        f"{fu_label}Q: {q.text[:80]} | score={q.score:.2f}{fu_note} | {q.feedback or ''}"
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
            + "Q&A performance:\n"
            + ("\n".join(qa_summaries) if qa_summaries else "No Q&A conducted")
            + "\n\nGenerate the strict coaching report following all rules in the system prompt exactly."
        )

        raw = self._call_gemini(prompt, _REPORT_SYSTEM, temperature=0.3, max_tokens=1500)
        raw = self._strip_fences(raw)

        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            logger.warning("FeedbackService: failed to parse session report JSON — using stub")
            data = {
                "delivery_score": 0.5,
                "qa_score": 0.0,
                "dimension_scores": {},
                "dimension_recommendations": {},
                "summary": "Session data was collected but the AI report could not be generated.",
            }

        # ── Slide scores ──────────────────────────────────────────────────────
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

        # ── Q&A scores: include ALL answered questions (root + follow-ups) ────
        # This gives the presenter the full picture of every exchange, not just root questions.
        qa_scores = []
        for qa in qa_sessions:
            for q in qa.questions:
                if q.score is not None:
                    qa_scores.append(QAScore(
                        question=q.text,
                        question_type=q.question_type.value,
                        score=q.score,
                        feedback=q.feedback or "",
                        follow_up_count=q.follow_up_count,
                        is_follow_up=q.root_question_id is not None,
                    ))

        # ── Dimension scores ──────────────────────────────────────────────────
        # Always return a DimensionScores object (never None).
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

        # ── Recommendations: enforce in Python — one per weak dimension ────────
        # We build from Gemini's dimension_recommendations dict, using hardcoded
        # fallbacks for any dimension where Gemini returned null/missing.
        # Sorted by score ascending so the most critical issues appear first.
        dim_score_map: dict[str, float] = {
            "clarity":            dimension_scores.clarity,
            "pace_flow":          dimension_scores.pace_flow,
            "vocabulary":         dimension_scores.vocabulary,
            "simplicity":         dimension_scores.simplicity,
            "energy":             dimension_scores.energy,
            "confidence":         dimension_scores.confidence,
            "body_language":      dimension_scores.body_language,
            "professionalism":    dimension_scores.professionalism,
            "interaction_ability": dimension_scores.interaction_ability,
            "use_of_pauses":      dimension_scores.use_of_pauses,
            "qa_handling":        dimension_scores.qa_handling,
        }
        gemini_recs = data.get("dimension_recommendations") or {}
        rec_entries: list[tuple[float, str]] = []  # (score, text)
        for key, label in _DIM_LABELS.items():
            score_val = dim_score_map.get(key, 0.0)
            if score_val < 0.60:
                raw_rec = gemini_recs.get(key)
                # Accept Gemini's recommendation only when non-empty and non-null
                if raw_rec and str(raw_rec).lower() not in ("null", "none", ""):
                    rec_text = f"{label} — {raw_rec}"
                else:
                    rec_text = f"{label} — {_DIM_FALLBACK[key]}"
                rec_entries.append((score_val, rec_text))
        # Sort by score ascending (most critical first)
        rec_entries.sort(key=lambda x: x[0])
        top_recommendations = [r[1] for r in rec_entries]

        # ── Delivery score: from Gemini, penalized by slide coverage ──────────
        raw_delivery = float(data.get("delivery_score", 0.5))
        delivery_score = round(raw_delivery * (0.5 + 0.5 * slide_coverage_ratio), 2)

        # ── Content score: deterministic from per-slide coverage depth ────────
        # avg_coverage reflects HOW DEEPLY slides were explained (per _SLIDE_FEEDBACK_SYSTEM).
        # slide_coverage_ratio penalizes for not completing the deck.
        if segments:
            avg_coverage = sum(s.coverage_score for s in segments) / len(segments)
            content_score = round(avg_coverage * slide_coverage_ratio, 2)
        else:
            content_score = 0.0

        # ── Q&A score: only root questions count toward the overall Q&A score ──
        root_qa_scores = [q.score for q in qa_scores if not q.is_follow_up]
        qa_score_val = (
            float(data.get("qa_score", 0.0))
            if root_qa_scores
            else 0.0
        )

        # ── Overall score: weighted composite ────────────────────────────────
        if root_qa_scores:
            overall_score = round(
                0.40 * delivery_score + 0.40 * content_score + 0.20 * qa_score_val, 2
            )
        else:
            overall_score = round(0.50 * delivery_score + 0.50 * content_score, 2)

        # ── Final grade: derived from overall_score, not from Gemini ─────────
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
            top_recommendations=top_recommendations,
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

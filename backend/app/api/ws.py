"""
WebSocket Hub
-------------
Single WebSocket connection per session. Handles all real-time events:
  - audio_chunk   → buffer for STT
  - video_frame   → expression analysis (every Nth frame)
  - slide_advance → trigger post-slide feedback
  - qa_trigger    → start Q&A mode
  - answer_done   → transcribe + evaluate answer
  - session_end   → generate full report

State is kept in a per-connection SessionState object.
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.db.database import get_db, now_iso
from app.models.schemas import (
    AudienceProfile, FollowUpStats,
    QASession, QAQuestion, QASessionStatus, SegmentAnalysis, SessionStatus,
    new_id, QuestionType,
)
from app.services.expression_service import expression_service
from app.services.feedback_service import feedback_service
from app.services.qa_engine import qa_engine
from app.services.stt_service import stt_service
from app.services.tts_service import tts_service

logger = logging.getLogger(__name__)
router = APIRouter()

# Expression analysis every N video frames (reduces API calls)
_EXPRESSION_EVERY_N_FRAMES = 3

# ── WebM / MP4 fragmentation helpers ─────────────────────────────────────────
# MediaRecorder timeslice mode emits the container initialization segment ONLY in
# the very first ondataavailable chunk.  All subsequent chunks are headerless
# clusters (WebM) or movie-fragments (MP4).  Without the init segment, ffmpeg /
# PyAV cannot decode them and raises av.error.InvalidDataError.
#
# Strategy:
#   1. On the first audio chunk, extract the pure init segment (no audio frames).
#   2. Store it in SessionState.audio_init_segment.
#   3. Before every STT flush, prepend the init segment if the buffer lacks it.

_WEBM_EBML_ID    = b'\x1a\x45\xdf\xa3'  # start of every valid WebM file
_WEBM_CLUSTER_ID = b'\x1f\x43\xb6\x75'  # start of every audio cluster
_MP4_MOOF        = b'moof'               # start of every MP4 movie fragment


def _is_webm_data(data: bytes, mime_type: str) -> bool:
    """Return True when *data* is (or looks like) WebM/Ogg."""
    mime_base = mime_type.split(";")[0].strip().lower()
    if mime_base in ("audio/webm", "audio/ogg"):
        return True
    # Byte-sniff fallback: WebM always starts with EBML magic bytes
    return len(data) >= 4 and data[:4] == _WEBM_EBML_ID


def _extract_audio_init_segment(data: bytes, mime_type: str) -> bytes:
    """
    Extract the initialization-only portion of the first MediaRecorder chunk.
    Returns only the container metadata (no audio frames) so it can be prepended
    to future flushes without duplicating any audio.

    WebM: everything before the first Cluster element.
    MP4: everything before the first moof box.
    Returns b"" if extraction fails (caller falls back to raw data).
    """
    if _is_webm_data(data, mime_type):
        idx = data.find(_WEBM_CLUSTER_ID)
        if idx > 0:
            return data[:idx]
    else:
        # Fragmented MP4: walk boxes until we hit moof
        offset = 0
        while offset + 8 <= len(data):
            box_size = int.from_bytes(data[offset:offset + 4], "big")
            box_type = data[offset + 4:offset + 8]
            if box_type == _MP4_MOOF and offset > 0:
                return data[:offset]
            if box_size < 8:
                break
            offset += box_size
    return b""


def _needs_init_prepend(data: bytes, mime_type: str) -> bool:
    """Return True if *data* is missing the container initialization segment."""
    if not data:
        return False
    if _is_webm_data(data, mime_type):
        # A valid WebM starts with EBML magic; a bare cluster starts differently
        return data[:4] != _WEBM_EBML_ID
    else:
        # A valid MP4 init starts with ftyp/moov; a bare fragment does not
        box_type = data[4:8] if len(data) >= 8 else b""
        return box_type not in (b"ftyp", b"moov", b"styp", b"free")
# ─────────────────────────────────────────────────────────────────────────────


@dataclass
class SessionState:
    session_id: str
    slide_deck_slides: list = field(default_factory=list)  # list of SlideInfo

    status: str = "presenting"
    current_slide_index: int = 0
    slide_start_time: float = field(default_factory=time.time)

    # Accumulated transcript segments per slide
    slide_transcripts: dict[int, list[str]] = field(default_factory=dict)
    # Expression readings per slide
    slide_expressions: dict[int, list[dict]] = field(default_factory=dict)

    # Audio buffer for STT (bytes accumulated)
    audio_buffer: bytes = b""
    audio_mime_type: str = ""          # set from first audio_chunk message
    audio_init_segment: bytes = b""    # WebM/MP4 container header (no audio frames)
    last_stt_flush: float = field(default_factory=time.time)

    # Audience profile (set from session_start message)
    audience_profile: Optional[AudienceProfile] = None

    # Q&A state
    active_qa: Optional[QASession] = None
    qa_question_idx: int = 0
    qa_answer_audio: bytes = b""
    qa_transcript_start_slide: int = 0  # slide index when last Q&A started
    qa_tts_urls: dict = field(default_factory=dict)  # {question_idx: audio_url | None}
    frame_count: int = 0

    # All completed segments and QA sessions (for final report)
    completed_segments: list[SegmentAnalysis] = field(default_factory=list)
    completed_qa_sessions: list[QASession] = field(default_factory=list)

    session_start_time: float = field(default_factory=time.time)


@router.websocket("/ws/{session_id}")
async def websocket_endpoint(websocket: WebSocket, session_id: str):
    await websocket.accept()
    logger.info("WS connected: session %s", session_id)

    # Load session + slide deck from DB
    state = await _init_state(session_id)
    if state is None:
        await websocket.send_json({"type": "error", "payload": {"message": "Session not found"}})
        await websocket.close()
        return

    try:
        async for raw in websocket.iter_text():
            msg = json.loads(raw)
            event_type = msg.get("type")

            if event_type == "session_start":
                await _handle_session_start(websocket, state, msg)

            elif event_type == "audio_chunk":
                await _handle_audio_chunk(websocket, state, msg)

            elif event_type == "video_frame":
                await _handle_video_frame(websocket, state, msg)

            elif event_type == "slide_advance":
                await _handle_slide_advance(websocket, state, msg)

            elif event_type == "qa_trigger":
                await _handle_qa_trigger(websocket, state)

            elif event_type == "answer_done":
                await _handle_answer_done(websocket, state, msg)

            elif event_type == "session_end":
                await _handle_session_end(websocket, state)
                break

    except WebSocketDisconnect:
        logger.info("WS disconnected: session %s", session_id)
    except Exception as exc:
        logger.exception("WS error on session %s: %s", session_id, exc)
        try:
            await websocket.send_json({"type": "error", "payload": {"message": str(exc)}})
        except Exception:
            pass


# ── Event handlers ────────────────────────────────────────────────────────────

async def _handle_session_start(ws: WebSocket, state: SessionState, msg: dict):
    state.session_start_time = time.time()
    state.slide_start_time = time.time()

    # Capture audience profile from payload if provided
    ap_raw = msg.get("payload", {}) or {}
    ap_data = ap_raw.get("audience_profile")
    if ap_data and isinstance(ap_data, dict):
        try:
            state.audience_profile = AudienceProfile(**ap_data)
            profile_json = json.dumps(ap_data)
            await _update_session_audience_profile(state.session_id, profile_json)
            logger.info(
                "Session %s: audience profile set — %s / %s",
                state.session_id,
                state.audience_profile.audience_type.value,
                state.audience_profile.technical_level.value,
            )
        except Exception as exc:
            logger.warning("Session %s: could not parse audience_profile: %s", state.session_id, exc)

    await _update_session_status(state.session_id, SessionStatus.presenting)
    await ws.send_json({"type": "status_update", "payload": {"status": "presenting"}})
    logger.info("Session %s started", state.session_id)


async def _handle_audio_chunk(ws: WebSocket, state: SessionState, msg: dict):
    data = msg.get("data")
    if not data:
        return

    # Remember MIME type from the first chunk so STT can pick the right decoder
    if msg.get("mime_type") and not state.audio_mime_type:
        state.audio_mime_type = msg["mime_type"]
        logger.info("Session %s: audio MIME type = %s", state.session_id, state.audio_mime_type)

    raw = base64.b64decode(data)

    # On the very first chunk, extract and store the pure container init segment
    # (EBML header + Tracks for WebM, ftyp + moov for MP4 — no audio clusters).
    # This lets us prepend it to every subsequent flush that would otherwise be
    # missing the header, fixing av.error.InvalidDataError on later chunks.
    if not state.audio_init_segment and raw:
        init = _extract_audio_init_segment(raw, state.audio_mime_type)
        if init:
            state.audio_init_segment = init
            logger.info(
                "Session %s: captured audio init segment (%d bytes from %d-byte chunk)",
                state.session_id, len(init), len(raw),
            )
        else:
            logger.debug(
                "Session %s: first chunk (%d bytes) — init segment not extractable, "
                "storing full chunk as fallback header",
                state.session_id, len(raw),
            )
            # Fallback: store the entire first chunk; transcription of later
            # flushes will re-include the first cluster's audio but that's
            # acceptable for a POC (Whisper handles the minor overlap).
            state.audio_init_segment = raw

    if state.status == "qa_active":
        # Only accumulate chunks that are explicitly flagged as answer audio.
        # The presentation recorder (recorderRef) keeps running during Q&A and
        # also sends audio_chunk events — we must discard those, otherwise we'd
        # concatenate chunks from two different MediaRecorder instances (invalid
        # WebM that Whisper cannot decode).
        if msg.get("source") == "answer":
            state.qa_answer_audio += raw
            logger.debug("Session %s: qa answer buffer %d bytes", state.session_id, len(state.qa_answer_audio))
        return

    # Accumulate presentation audio
    state.audio_buffer += raw
    logger.debug("Session %s: audio buffer %d bytes", state.session_id, len(state.audio_buffer))

    # Flush to STT every ~5 seconds (was 10 — shorter window = faster transcript feedback)
    now = time.time()
    if now - state.last_stt_flush >= 5.0 and len(state.audio_buffer) > 0:
        await _flush_audio_to_transcript(ws, state)


async def _handle_video_frame(ws: WebSocket, state: SessionState, msg: dict):
    state.frame_count += 1
    if state.frame_count % _EXPRESSION_EVERY_N_FRAMES != 0:
        return
    if not msg.get("data"):
        return

    loop = asyncio.get_event_loop()
    expr = await loop.run_in_executor(
        None, expression_service.analyze_frame, msg["data"]
    )

    idx = state.current_slide_index
    if idx not in state.slide_expressions:
        state.slide_expressions[idx] = []
    state.slide_expressions[idx].append(expr.model_dump())

    await ws.send_json({
        "type": "expression_update",
        "payload": {
            "dominant": expr.dominant,
            "confidence": expr.confidence,
            "eye_contact": expr.eye_contact,
            "note": expr.note,
        },
    })


async def _handle_slide_advance(ws: WebSocket, state: SessionState, msg: dict):
    prev_idx = state.current_slide_index
    new_idx = msg.get("slide_index", prev_idx + 1)

    # Flush remaining audio for the completed slide
    if len(state.audio_buffer) > 0:
        await _flush_audio_to_transcript(ws, state)

    # Compute metrics and request Gemini feedback — errors must not crash the session
    try:
        await _generate_slide_feedback(ws, state, prev_idx)
    except Exception as exc:
        logger.warning("Session %s: slide feedback failed (%s) — sending stub", state.session_id, exc)
        # Compute metrics locally so the card still shows pace/fillers even without Gemini
        transcript = " ".join(state.slide_transcripts.get(prev_idx, []))
        duration = time.time() - state.slide_start_time
        metrics = feedback_service.analyze_transcript_metrics(transcript, duration)
        # Still record a stub segment so the session report has per-slide data
        segment = SegmentAnalysis(
            session_id=state.session_id,
            slide_index=prev_idx,
            transcript=transcript,
            pace_wpm=metrics["pace_wpm"],
            filler_count=metrics["filler_count"],
            filler_words=metrics["filler_words"],
            coverage_score=0.0,
            feedback_text="AI feedback unavailable — Gemini API access issue.",
        )
        state.completed_segments.append(segment)
        await _save_segment(segment)
        await ws.send_json({
            "type": "slide_feedback",
            "payload": {
                "slide_index": prev_idx,
                "pace_wpm": metrics["pace_wpm"],
                "filler_count": metrics["filler_count"],
                "filler_words": metrics["filler_words"],
                "coverage_score": 0.0,
                "coverage_note": "AI feedback unavailable — Gemini API access issue.",
                "delivery_note": f"Pace: {metrics['pace_wpm']:.0f} WPM (ideal 120–160). Fillers: {metrics['filler_count']}.",
                "overall": "Check your GEMINI_API_KEY — all models returned 403 PERMISSION_DENIED.",
                "expression_summary": {},
            },
        })

    state.current_slide_index = new_idx
    state.slide_start_time = time.time()
    await _update_session_slide(state.session_id, new_idx)
    logger.info("Session %s advanced to slide %d", state.session_id, new_idx)


async def _handle_qa_trigger(ws: WebSocket, state: SessionState):
    state.status = "qa_active"
    await _update_session_status(state.session_id, SessionStatus.qa_active)

    # Flush any remaining audio first
    if len(state.audio_buffer) > 0:
        await _flush_audio_to_transcript(ws, state)

    # Collect transcript since last Q&A
    start = state.qa_transcript_start_slide
    end = state.current_slide_index + 1
    transcript_parts = []
    slide_texts = []
    for i in range(start, end):
        parts = state.slide_transcripts.get(i, [])
        if parts:
            transcript_parts.append(" ".join(parts))
        if i < len(state.slide_deck_slides):
            slide_texts.append(state.slide_deck_slides[i].text_content)

    combined_transcript = " ".join(transcript_parts).strip()
    if not combined_transcript:
        combined_transcript = "The presenter covered the recent slides."

    await ws.send_json({"type": "status_update", "payload": {"status": "qa_active", "message": "Generating questions..."}})

    # Generate questions — Gemini errors must not crash the WebSocket
    loop = asyncio.get_event_loop()
    qa_id = new_id()
    total_slides = max(len(state.slide_deck_slides), 1)
    try:
        questions = await loop.run_in_executor(
            None,
            qa_engine.generate_questions,
            qa_id,
            combined_transcript,
            slide_texts,
            state.current_slide_index,
            total_slides,
            state.audience_profile,
        )
    except Exception as exc:
        logger.warning("Session %s: Q&A question generation failed (%s) — aborting Q&A", state.session_id, exc)
        state.status = "presenting"
        await _update_session_status(state.session_id, SessionStatus.presenting)
        await ws.send_json({
            "type": "qa_complete",
            "payload": {
                "avg_score": 0.0,
                "questions_count": 0,
                "error": "Q&A unavailable — Gemini API access issue (403). Check your API credentials.",
            },
        })
        return

    state.active_qa = QASession(
        id=qa_id,
        session_id=state.session_id,
        trigger_slide_index=state.current_slide_index,
        questions=questions,
    )
    state.qa_question_idx = 0
    state.qa_answer_audio = b""
    state.qa_tts_urls = {}

    # Save Q&A session to DB
    await _save_qa_session(state.active_qa)

    # Pre-generate TTS for all questions in parallel (faster perceived latency)
    tts_tasks = [
        loop.run_in_executor(
            None,
            tts_service.synthesize_question,
            state.session_id, i, q.text,
        )
        for i, q in enumerate(questions)
    ]
    tts_results = await asyncio.gather(*tts_tasks, return_exceptions=True)
    for i, result in enumerate(tts_results):
        if isinstance(result, Exception):
            logger.warning("TTS pre-gen failed for q%d: %s", i, result)
            state.qa_tts_urls[i] = None
        else:
            state.qa_tts_urls[i] = result

    logger.info("Session %s: pre-generated TTS for %d questions", state.session_id, len(questions))

    # Ask first question
    await _ask_next_question(ws, state)


async def _handle_answer_done(ws: WebSocket, state: SessionState, msg: dict):
    if state.active_qa is None or state.qa_question_idx >= len(state.active_qa.questions):
        return

    question = state.active_qa.questions[state.qa_question_idx]

    # Transcribe answer
    answer_text = ""
    if len(state.qa_answer_audio) > 0:
        logger.info("Session %s: transcribing Q&A answer (%d bytes)", state.session_id, len(state.qa_answer_audio))
        loop = asyncio.get_event_loop()
        answer_text = await loop.run_in_executor(
            None, stt_service.transcribe, state.qa_answer_audio, "en", state.audio_mime_type
        )
        state.qa_answer_audio = b""
        logger.info("Session %s: Q&A answer transcript = %r", state.session_id, answer_text[:120] if answer_text else "(empty)")

    if not answer_text.strip():
        answer_text = "(no answer provided)"

    await ws.send_json({
        "type": "transcript_update",
        "payload": {"text": answer_text, "is_final": True, "source": "answer"},
    })

    # Evaluate answer
    expected_points: list[str] = []
    if question.follow_up_text:
        try:
            expected_points = json.loads(question.follow_up_text)
        except Exception:
            pass

    loop = asyncio.get_event_loop()
    try:
        evaluation = await loop.run_in_executor(
            None,
            qa_engine.evaluate_answer,
            question.text, expected_points, answer_text,
        )
    except Exception as exc:
        logger.warning("Session %s: answer evaluation failed (%s) — using stub", state.session_id, exc)
        evaluation = {
            "score": 0.5,
            "feedback": "Answer evaluation unavailable — Gemini API access issue.",
            "follow_up": None,
            "model_answer_hint": "",
        }

    score = float(evaluation.get("score", 0.5))
    feedback_text = evaluation.get("feedback", "")
    follow_up = evaluation.get("follow_up")
    hint = evaluation.get("model_answer_hint", "")

    # Update question record
    question.answer_transcript = answer_text
    question.score = score
    question.feedback = feedback_text
    # Overwrite follow_up_text (was temp storing expected_points) with actual follow-up
    question.follow_up_text = follow_up

    await _save_qa_question(question)

    await ws.send_json({
        "type": "qa_evaluation",
        "payload": {
            "score": score,
            "feedback": feedback_text,
            "follow_up": follow_up,
            "hint": hint if score < 0.5 else "",
        },
    })

    # ── Follow-up logic ────────────────────────────────────────────────────────
    # Rules:
    #   1. Only root questions (not follow-ups) can spawn follow-ups.
    #   2. Each root question may spawn at most _MAX_FOLLOW_UPS_PER_ROOT follow-ups.
    #   3. When the 2nd follow-up is queued we emit qa_followup_feedback immediately.
    # ─────────────────────────────────────────────────────────────────────────
    _MAX_FOLLOW_UPS_PER_ROOT = 2
    _SAFETY_TOTAL_CAP = 20  # extreme safety net

    # Find the root question for this answer
    root_q = question
    if question.root_question_id is not None:
        root_q = next(
            (q for q in state.active_qa.questions if q.id == question.root_question_id),
            question,  # fallback — shouldn't happen
        )

    can_follow_up = (
        follow_up
        and score < 0.8
        and question.question_type != QuestionType.clarification   # only root questions spawn follow-ups
        and root_q.follow_up_count < _MAX_FOLLOW_UPS_PER_ROOT
        and len(state.active_qa.questions) < _SAFETY_TOTAL_CAP
    )

    if can_follow_up:
        root_q.follow_up_count += 1
        follow_q = QAQuestion(
            id=new_id(),
            qa_session_id=state.active_qa.id,
            question_index=len(state.active_qa.questions),
            text=follow_up,
            question_type=QuestionType.clarification,
            root_question_id=root_q.id,
        )
        state.active_qa.questions.append(follow_q)
        question.follow_up_answered = True

        # When the 2nd (max) follow-up is queued, warn the presenter now
        if root_q.follow_up_count >= _MAX_FOLLOW_UPS_PER_ROOT:
            ordinal = "2nd" if _MAX_FOLLOW_UPS_PER_ROOT == 2 else f"{_MAX_FOLLOW_UPS_PER_ROOT}th"
            await ws.send_json({
                "type": "qa_followup_feedback",
                "payload": {
                    "root_question": root_q.text[:120],
                    "follow_up_count": root_q.follow_up_count,
                    "message": (
                        f"This is the {ordinal} follow-up on this question. "
                        "Try to give more complete answers upfront to reduce follow-ups."
                    ),
                },
            })

    # Move to next question
    state.qa_question_idx += 1
    if state.qa_question_idx < len(state.active_qa.questions):
        await asyncio.sleep(1.5)
        await _ask_next_question(ws, state)
    else:
        # Q&A done
        await _finish_qa(ws, state)


async def _handle_session_end(ws: WebSocket, state: SessionState):
    # Flush remaining audio
    if len(state.audio_buffer) > 0:
        await _flush_audio_to_transcript(ws, state)

    # If a Q&A was in-progress when the session ended (e.g. user ended mid-QA),
    # include whatever was completed so the report isn't missing all Q&A data.
    if state.active_qa is not None:
        state.active_qa.status = QASessionStatus.completed
        state.completed_qa_sessions.append(state.active_qa)
        await _update_qa_session_status(state.active_qa.id, "completed")
        state.active_qa = None
        logger.info("Session %s: included in-progress QA in final report", state.session_id)

    # Generate final slide feedback — errors must not prevent the report from sending
    try:
        await asyncio.wait_for(
            _generate_slide_feedback(ws, state, state.current_slide_index),
            timeout=60.0,
        )
    except Exception as exc:
        logger.warning("Session %s: final slide feedback failed (%s) — saving stub segment", state.session_id, exc)
        # Record stub segment so session report still has data for the last slide
        slide_idx = state.current_slide_index
        transcript = " ".join(state.slide_transcripts.get(slide_idx, []))
        duration = time.time() - state.slide_start_time
        metrics = feedback_service.analyze_transcript_metrics(transcript, duration)
        segment = SegmentAnalysis(
            session_id=state.session_id,
            slide_index=slide_idx,
            transcript=transcript,
            pace_wpm=metrics["pace_wpm"],
            filler_count=metrics["filler_count"],
            filler_words=metrics["filler_words"],
            coverage_score=0.0,
            feedback_text="AI feedback unavailable — Gemini API access issue.",
        )
        state.completed_segments.append(segment)
        await _save_segment(segment)

    duration_minutes = (time.time() - state.session_start_time) / 60.0

    # Aggregate follow-up stats across all completed Q&A sessions
    aggregate_follow_up_stats = _compute_follow_up_stats(state.completed_qa_sessions)

    # Generate session report — fall back to a stub if Gemini is unavailable or times out
    loop = asyncio.get_event_loop()
    total_slides = len(state.slide_deck_slides)
    try:
        report = await asyncio.wait_for(
            loop.run_in_executor(
                None,
                feedback_service.generate_session_report,
                state.session_id,
                state.completed_segments,
                state.completed_qa_sessions,
                duration_minutes,
                state.audience_profile,
                aggregate_follow_up_stats,
                total_slides,
            ),
            timeout=90.0,
        )
    except Exception as exc:
        if isinstance(exc, asyncio.TimeoutError):
            logger.warning("Session %s: session report timed out after 90 s — sending stub report", state.session_id)
        else:
            logger.warning("Session %s: session report generation failed (%s) — sending stub report", state.session_id, exc)
        from app.models.schemas import SessionReport, SlideScore, QAScore

        def _pace_score(wpm: float) -> float:
            if wpm <= 0:
                return 0.0
            if 120 <= wpm <= 160:
                return 1.0
            if 80 <= wpm < 120 or 160 < wpm <= 200:
                return 0.7
            return 0.4

        segs = state.completed_segments
        slides_presented = len(segs)
        coverage_ratio = slides_presented / total_slides if total_slides > 0 else 1.0
        raw_delivery = sum(_pace_score(s.pace_wpm) for s in segs) / slides_presented if segs else 0.0
        delivery_score = round(raw_delivery * (0.5 + 0.5 * coverage_ratio), 2)
        content_score  = round(raw_delivery * coverage_ratio, 2)
        overall_score  = round(0.5 * delivery_score + 0.5 * content_score, 2)
        if overall_score >= 0.85: overall_grade = "A"
        elif overall_score >= 0.70: overall_grade = "B"
        elif overall_score >= 0.55: overall_grade = "C"
        elif overall_score >= 0.40: overall_grade = "D"
        else: overall_grade = "F"
        report = SessionReport(
            session_id=state.session_id,
            overall_grade=overall_grade,
            overall_score=overall_score,
            delivery_score=delivery_score,
            content_score=content_score,
            qa_score=0.0,
            slides_presented=slides_presented,
            total_slides=total_slides,
            slide_scores=[
                SlideScore(
                    slide_index=s.slide_index,
                    pace_wpm=s.pace_wpm,
                    filler_count=s.filler_count,
                    filler_words=s.filler_words,
                    coverage_score=s.coverage_score,
                    feedback=s.feedback_text,
                )
                for s in segs
            ],
            qa_scores=[],
            top_recommendations=["Gemini API unavailable — check your API credentials."],
            total_duration_minutes=duration_minutes,
            follow_up_stats=aggregate_follow_up_stats,
            audience_profile=state.audience_profile,
        )

    await _update_session_status(state.session_id, SessionStatus.ended)

    await ws.send_json({
        "type": "session_report",
        "payload": report.model_dump(),
    })
    logger.info("Session %s ended, report sent", state.session_id)


# ── Helpers ───────────────────────────────────────────────────────────────────

async def _flush_audio_to_transcript(ws: WebSocket, state: SessionState):
    if not state.audio_buffer:
        return

    audio = state.audio_buffer
    state.audio_buffer = b""
    state.last_stt_flush = time.time()

    # Subsequent flushes (after the buffer has been cleared at least once) contain
    # only raw audio clusters — the container initialization segment was in the
    # very first chunk and is now gone.  Prepend it so ffmpeg/PyAV can decode.
    if state.audio_init_segment and _needs_init_prepend(audio, state.audio_mime_type):
        logger.debug(
            "Session %s: prepending %d-byte init segment to %d-byte flush buffer",
            state.session_id, len(state.audio_init_segment), len(audio),
        )
        audio = state.audio_init_segment + audio

    logger.info(
        "Session %s: flushing %d bytes of audio to STT (mime=%s)",
        state.session_id, len(audio), state.audio_mime_type or "unknown",
    )

    loop = asyncio.get_event_loop()
    try:
        text = await loop.run_in_executor(
            None, stt_service.transcribe, audio, "en", state.audio_mime_type
        )
    except Exception as exc:
        logger.warning("STT error: %s", exc)
        return

    logger.info("Session %s: STT result = %r", state.session_id, text[:120] if text else "(empty)")

    if text:
        idx = state.current_slide_index
        if idx not in state.slide_transcripts:
            state.slide_transcripts[idx] = []
        state.slide_transcripts[idx].append(text)

        await ws.send_json({
            "type": "transcript_update",
            "payload": {"text": text, "is_final": True, "source": "presentation"},
        })


async def _generate_slide_feedback(ws: WebSocket, state: SessionState, slide_idx: int):
    transcript_parts = state.slide_transcripts.get(slide_idx, [])
    transcript = " ".join(transcript_parts).strip()

    duration = time.time() - state.slide_start_time
    metrics = feedback_service.analyze_transcript_metrics(transcript, duration)

    slide_text = ""
    if slide_idx < len(state.slide_deck_slides):
        slide_text = state.slide_deck_slides[slide_idx].text_content

    expression_list = state.slide_expressions.get(slide_idx, [])
    expression_summary = _summarize_expressions(expression_list)

    loop = asyncio.get_event_loop()
    fb = await loop.run_in_executor(
        None,
        feedback_service.generate_slide_feedback,
        slide_text, transcript,
        metrics["pace_wpm"], metrics["filler_count"],
        duration,
    )

    # Merge per-slide guidelines check results into expression_summary so they
    # are persisted to the DB and available when building the session report.
    guidelines_flags = {
        k: fb.get(k)
        for k in ("so_what_present", "verbal_connector_present",
                  "audience_engagement_present", "storytelling_present", "simplicity_score")
        if fb.get(k) is not None
    }
    merged_summary = {**expression_summary, "guidelines": guidelines_flags} if guidelines_flags else expression_summary

    segment = SegmentAnalysis(
        session_id=state.session_id,
        slide_index=slide_idx,
        transcript=transcript,
        pace_wpm=metrics["pace_wpm"],
        filler_count=metrics["filler_count"],
        filler_words=metrics["filler_words"],
        coverage_score=fb.get("coverage_score", 0.5),
        expression_summary=merged_summary,
        feedback_text=fb.get("overall", ""),
    )
    state.completed_segments.append(segment)
    await _save_segment(segment)

    await ws.send_json({
        "type": "slide_feedback",
        "payload": {
            "slide_index": slide_idx,
            "pace_wpm": metrics["pace_wpm"],
            "filler_count": metrics["filler_count"],
            "filler_words": metrics["filler_words"],
            "coverage_score": fb.get("coverage_score", 0.5),
            "coverage_note": fb.get("coverage_note", ""),
            "delivery_note": fb.get("delivery_note", ""),
            "overall": fb.get("overall", ""),
            "expression_summary": expression_summary,
            # Guidelines check indicators (all optional — falsy if Gemini didn't return them)
            "so_what_present": fb.get("so_what_present", None),
            "verbal_connector_present": fb.get("verbal_connector_present", None),
            "audience_engagement_present": fb.get("audience_engagement_present", None),
            "storytelling_present": fb.get("storytelling_present", None),
            "simplicity_score": fb.get("simplicity_score", None),
        },
    })


async def _ask_next_question(ws: WebSocket, state: SessionState):
    if state.active_qa is None:
        return

    q_idx = state.qa_question_idx
    q = state.active_qa.questions[q_idx]
    total = len(state.active_qa.questions)

    # Use pre-generated TTS if available; generate on-demand for dynamic follow-up questions
    audio_url = state.qa_tts_urls.get(q_idx)
    if audio_url is None:
        loop = asyncio.get_event_loop()
        try:
            audio_url = await loop.run_in_executor(
                None,
                tts_service.synthesize_question,
                state.session_id, q_idx, q.text,
            )
            state.qa_tts_urls[q_idx] = audio_url
        except Exception as exc:
            logger.warning("TTS on-demand failed for question %d: %s", q_idx, exc)
            audio_url = None

    await ws.send_json({
        "type": "qa_question",
        "payload": {
            "index": q_idx,
            "total": total,
            "text": q.text,
            "type": q.question_type.value,
            "audio_url": audio_url,
        },
    })


async def _finish_qa(ws: WebSocket, state: SessionState):
    if state.active_qa is None:
        return

    qa = state.active_qa

    # Only score root questions — follow-up scores would double-count the same topic
    root_questions = [q for q in qa.questions if q.root_question_id is None]
    scores = [q.score for q in root_questions if q.score is not None]
    avg_score = sum(scores) / len(scores) if scores else 0.0

    # Compute follow-up stats
    total_follow_ups = sum(q.follow_up_count for q in root_questions)
    questions_needing_follow_up = sum(1 for q in root_questions if q.follow_up_count > 0)
    questions_needing_max = sum(1 for q in root_questions if q.follow_up_count >= 2)
    follow_up_stats = FollowUpStats(
        total_follow_ups=total_follow_ups,
        questions_needing_follow_up=questions_needing_follow_up,
        questions_needing_max_follow_up=questions_needing_max,
    )

    qa.status = QASessionStatus.completed
    state.completed_qa_sessions.append(qa)
    state.active_qa = None
    state.qa_tts_urls = {}
    state.qa_transcript_start_slide = state.current_slide_index

    await _update_qa_session_status(qa.id, "completed")
    await _update_session_status(state.session_id, SessionStatus.presenting)
    state.status = "presenting"

    await ws.send_json({
        "type": "qa_complete",
        "payload": {
            "avg_score": round(avg_score, 2),
            "questions_count": len(scores),
            "follow_up_stats": follow_up_stats.model_dump(),
        },
    })


def _summarize_expressions(expressions: list[dict]) -> dict:
    if not expressions:
        return {}
    counts: dict[str, int] = {}
    eye_contact_true = 0
    for e in expressions:
        d = e.get("dominant", "neutral")
        counts[d] = counts.get(d, 0) + 1
        if e.get("eye_contact"):
            eye_contact_true += 1

    dominant = max(counts, key=lambda k: counts[k]) if counts else "neutral"
    eye_contact_pct = round(eye_contact_true / len(expressions) * 100) if expressions else 100

    return {
        "dominant": dominant,
        "distribution": counts,
        "eye_contact_pct": eye_contact_pct,
    }


# ── DB helpers ────────────────────────────────────────────────────────────────

async def _init_state(session_id: str) -> Optional[SessionState]:
    import json as _json
    from app.models.schemas import SlideInfo
    async with get_db() as db:
        rows = await db.execute_fetchall("SELECT * FROM sessions WHERE id = ?", (session_id,))
        if not rows:
            return None
        s = rows[0]
        state = SessionState(session_id=session_id)
        state.current_slide_index = s["current_slide_index"] or 0

        # Load audience profile (column may be NULL for old sessions)
        try:
            profile_str = s["audience_profile"]
            if profile_str:
                state.audience_profile = AudienceProfile(**_json.loads(profile_str))
        except Exception:
            pass

        if s["slide_deck_id"]:
            deck_rows = await db.execute_fetchall(
                "SELECT slides_json FROM slide_decks WHERE id = ?", (s["slide_deck_id"],)
            )
            if deck_rows:
                slides_data = _json.loads(deck_rows[0]["slides_json"])
                state.slide_deck_slides = [SlideInfo(**sl) for sl in slides_data]

    return state


async def _update_session_status(session_id: str, status: SessionStatus):
    async with get_db() as db:
        if status == SessionStatus.presenting:
            await db.execute(
                "UPDATE sessions SET status = ?, started_at = COALESCE(started_at, ?) WHERE id = ?",
                (status.value, now_iso(), session_id),
            )
        elif status == SessionStatus.ended:
            await db.execute(
                "UPDATE sessions SET status = ?, ended_at = ? WHERE id = ?",
                (status.value, now_iso(), session_id),
            )
        else:
            await db.execute("UPDATE sessions SET status = ? WHERE id = ?", (status.value, session_id))
        await db.commit()


async def _update_session_slide(session_id: str, slide_index: int):
    async with get_db() as db:
        await db.execute(
            "UPDATE sessions SET current_slide_index = ? WHERE id = ?",
            (slide_index, session_id),
        )
        await db.commit()


async def _save_segment(segment: SegmentAnalysis):
    import json as _json
    async with get_db() as db:
        await db.execute(
            """INSERT OR REPLACE INTO segment_analyses
               (id, session_id, slide_index, transcript, pace_wpm, filler_count,
                filler_words, coverage_score, expression_json, feedback_text, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                segment.id, segment.session_id, segment.slide_index,
                segment.transcript, segment.pace_wpm, segment.filler_count,
                _json.dumps(segment.filler_words), segment.coverage_score,
                _json.dumps(segment.expression_summary), segment.feedback_text,
                now_iso(),
            ),
        )
        await db.commit()


async def _save_qa_session(qa: QASession):
    async with get_db() as db:
        await db.execute(
            "INSERT INTO qa_sessions (id, session_id, trigger_slide_index, status, created_at) VALUES (?, ?, ?, ?, ?)",
            (qa.id, qa.session_id, qa.trigger_slide_index, qa.status.value, now_iso()),
        )
        await db.commit()


async def _save_qa_question(q: QAQuestion):
    async with get_db() as db:
        await db.execute(
            """INSERT OR REPLACE INTO qa_questions
               (id, qa_session_id, question_index, text, question_type,
                answer_transcript, score, feedback, follow_up_text, follow_up_answered,
                follow_up_count, root_question_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                q.id, q.qa_session_id, q.question_index, q.text, q.question_type.value,
                q.answer_transcript, q.score, q.feedback,
                q.follow_up_text, int(q.follow_up_answered),
                q.follow_up_count, q.root_question_id,
            ),
        )
        await db.commit()


async def _update_qa_session_status(qa_id: str, status: str):
    async with get_db() as db:
        await db.execute("UPDATE qa_sessions SET status = ? WHERE id = ?", (status, qa_id))
        await db.commit()


async def _update_session_audience_profile(session_id: str, profile_json: str):
    async with get_db() as db:
        await db.execute(
            "UPDATE sessions SET audience_profile = ? WHERE id = ?",
            (profile_json, session_id),
        )
        await db.commit()


def _compute_follow_up_stats(qa_sessions: list) -> FollowUpStats:
    """Aggregate follow-up statistics across all completed Q&A sessions."""
    total = 0
    needing = 0
    needing_max = 0
    for qa in qa_sessions:
        root_questions = [q for q in qa.questions if q.root_question_id is None]
        for rq in root_questions:
            if rq.follow_up_count > 0:
                needing += 1
                total += rq.follow_up_count
            if rq.follow_up_count >= 2:
                needing_max += 1
    return FollowUpStats(
        total_follow_ups=total,
        questions_needing_follow_up=needing,
        questions_needing_max_follow_up=needing_max,
    )

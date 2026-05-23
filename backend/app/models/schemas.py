from __future__ import annotations
from datetime import datetime
from enum import Enum
from typing import Optional
from pydantic import BaseModel, Field
import uuid


def new_id() -> str:
    return str(uuid.uuid4())


# ── Enums ────────────────────────────────────────────────────────────────────

class SessionStatus(str, Enum):
    idle = "idle"
    ready = "ready"
    presenting = "presenting"
    qa_active = "qa_active"
    ended = "ended"


class QASessionStatus(str, Enum):
    active = "active"
    completed = "completed"


class QuestionType(str, Enum):
    factual = "factual"
    conceptual = "conceptual"
    application = "application"
    critical = "critical"
    clarification = "clarification"


# ── Audience profile ──────────────────────────────────────────────────────────

class AudienceType(str, Enum):
    ug_early    = "1st-2nd yr UG"        # beginners
    ug_late     = "3rd-4th yr UG"        # intermediate
    postgrad    = "Postgrad / Research"   # advanced
    professional = "Industry Professional" # applied / advanced
    mixed       = "Mixed"                 # default safe choice


class TechnicalLevel(str, Enum):
    beginner     = "Beginner"
    intermediate = "Intermediate"
    advanced     = "Advanced"


class AudienceProfile(BaseModel):
    audience_type:   AudienceType   = AudienceType.mixed
    technical_level: TechnicalLevel = TechnicalLevel.intermediate
    context: str = ""   # free-text, max ~200 chars; e.g. "Know Python, new to ML"


# ── Slide models ──────────────────────────────────────────────────────────────

class SlideInfo(BaseModel):
    slide_index: int
    image_url: str
    text_content: str


class SlideDeck(BaseModel):
    id: str = Field(default_factory=new_id)
    session_id: str
    filename: str
    total_slides: int
    slides: list[SlideInfo]


# ── Session models ────────────────────────────────────────────────────────────

class Session(BaseModel):
    id: str = Field(default_factory=new_id)
    title: str
    status: SessionStatus = SessionStatus.idle
    slide_deck_id: Optional[str] = None
    current_slide_index: int = 0
    audience_profile: Optional[AudienceProfile] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)
    started_at: Optional[datetime] = None
    ended_at: Optional[datetime] = None


class CreateSessionRequest(BaseModel):
    title: str


class SessionResponse(BaseModel):
    id: str
    title: str
    status: SessionStatus
    slide_deck_id: Optional[str]
    current_slide_index: int
    created_at: datetime
    started_at: Optional[datetime]
    ended_at: Optional[datetime]
    slide_deck: Optional[SlideDeck] = None


# ── Analysis models ───────────────────────────────────────────────────────────

class ExpressionData(BaseModel):
    dominant: str = "neutral"
    confidence: float = 0.0
    eye_contact: bool = True
    note: str = ""


class SegmentAnalysis(BaseModel):
    id: str = Field(default_factory=new_id)
    session_id: str
    slide_index: int
    transcript: str = ""
    pace_wpm: float = 0.0
    filler_count: int = 0
    filler_words: list[str] = Field(default_factory=list)
    coverage_score: float = 0.0
    expression_summary: dict = Field(default_factory=dict)
    feedback_text: str = ""
    created_at: datetime = Field(default_factory=datetime.utcnow)


# ── Q&A models ────────────────────────────────────────────────────────────────

class QAQuestion(BaseModel):
    id: str = Field(default_factory=new_id)
    qa_session_id: str
    question_index: int
    text: str
    question_type: QuestionType
    answer_transcript: Optional[str] = None
    score: Optional[float] = None
    feedback: Optional[str] = None
    follow_up_text: Optional[str] = None   # repurposed: stores expected_key_points as JSON during eval
    follow_up_answered: bool = False
    # Follow-up tracking (in-memory; the root question owns the counter)
    follow_up_count: int = 0               # # follow-ups spawned FROM this question (root only)
    root_question_id: Optional[str] = None # None → this IS a root question


class QASession(BaseModel):
    id: str = Field(default_factory=new_id)
    session_id: str
    trigger_slide_index: int
    status: QASessionStatus = QASessionStatus.active
    questions: list[QAQuestion] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=datetime.utcnow)


# ── WebSocket message schemas ─────────────────────────────────────────────────

class WSEventType(str, Enum):
    # client → server
    audio_chunk = "audio_chunk"
    video_frame = "video_frame"
    slide_advance = "slide_advance"
    qa_trigger = "qa_trigger"
    answer_done = "answer_done"
    session_start = "session_start"
    session_end = "session_end"

    # server → client
    transcript_update = "transcript_update"
    expression_update = "expression_update"
    slide_feedback = "slide_feedback"
    qa_question = "qa_question"
    qa_evaluation = "qa_evaluation"
    qa_complete = "qa_complete"
    qa_followup_feedback = "qa_followup_feedback"  # emitted when 2nd follow-up is reached
    session_report = "session_report"
    error = "error"
    status_update = "status_update"


class WSMessage(BaseModel):
    type: str
    session_id: Optional[str] = None
    data: Optional[str] = None          # base64 audio/video
    slide_index: Optional[int] = None
    payload: Optional[dict] = None


# ── Follow-up statistics ──────────────────────────────────────────────────────

class FollowUpStats(BaseModel):
    total_follow_ups: int = 0
    questions_needing_follow_up: int = 0     # root questions that had ≥1 follow-up
    questions_needing_max_follow_up: int = 0  # root questions that hit the 2-follow-up cap


# ── Dimension scores (guidelines-based evaluation) ───────────────────────────

class DimensionScores(BaseModel):
    """
    11-dimension evaluation map aligned to the SeminarCoach delivery guidelines.

    Technical:  clarity, pace_flow, vocabulary, simplicity
    Presence:   energy, confidence, body_language, professionalism
    Engagement: interaction_ability, use_of_pauses, qa_handling
    """
    # Technical
    clarity: float = 0.0
    pace_flow: float = 0.0
    vocabulary: float = 0.0
    simplicity: float = 0.0
    # Presence
    energy: float = 0.0
    confidence: float = 0.0
    body_language: float = 0.0
    professionalism: float = 0.0
    # Engagement
    interaction_ability: float = 0.0
    use_of_pauses: float = 0.0
    qa_handling: float = 0.0


# ── Session report ────────────────────────────────────────────────────────────

class SlideScore(BaseModel):
    slide_index: int
    pace_wpm: float
    filler_count: int
    filler_words: list[str] = Field(default_factory=list)
    coverage_score: float
    feedback: str


class QAScore(BaseModel):
    question: str
    question_type: str
    score: float
    feedback: str
    follow_up_count: int = 0
    is_follow_up: bool = False       # True → this is a follow-up question (indented in report)


class SessionReport(BaseModel):
    session_id: str
    overall_grade: str
    overall_score: float = 0.0          # 0.0–1.0 composite; derived strictly in backend
    delivery_score: float
    content_score: float
    qa_score: float
    slides_presented: int = 0           # how many slides the presenter actually covered
    total_slides: int = 0               # full deck size (for coverage context)
    slide_scores: list[SlideScore]
    qa_scores: list[QAScore]
    top_recommendations: list[str]
    total_duration_minutes: float
    follow_up_stats: Optional[FollowUpStats] = None
    audience_profile: Optional[AudienceProfile] = None
    dimension_scores: Optional[DimensionScores] = None

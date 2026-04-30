"""
HTTP API request/response models.

These define the wire format between the React frontend and the FastAPI
backend. Spec reference: §9.2 of castellano-spec-v0.4.

CONVENTIONS:
- All endpoints prefixed `/api/v1/...` (versioned for future-proofing).
- Request body models end in `Request`. Response body models end in
  `Response`.
- Failures return a standard ErrorResponse with a stable `code` enum the
  frontend can branch on.
- Audio uploads use multipart/form-data; everything else is JSON.
- All responses include a `request_id` echo for log correlation.

NOTE: These models cover the V1 surface only. As V2 features land, add new
models here; do not modify existing ones in backwards-incompatible ways.
"""

from datetime import datetime
from typing import Any, Optional
from uuid import UUID

from pydantic import BaseModel, Field

from .enums import (
    ConversationComprehension,
    ExerciseFormat,
    ExerciseOutcome,
    PacerLeverName,
    PronunciationOutcome,
    PronunciationTargetType,
    SemanticState,
    SessionMode,
    TriggerMethod,
)


# --------------------------------------------------------------------------- #
# Generic                                                                     #
# --------------------------------------------------------------------------- #


class ErrorResponse(BaseModel):
    """Standard error envelope. Returned with non-2xx status."""

    code: str  # e.g., "session_not_found", "scorer_unavailable", "claude_rate_limited"
    message: str  # Human-readable
    request_id: str
    detail: Optional[dict[str, Any]] = None


# --------------------------------------------------------------------------- #
# Sessions                                                                    #
# --------------------------------------------------------------------------- #


class StartSessionRequest(BaseModel):
    """POST /api/v1/session/start"""

    mode: SessionMode


class StartSessionResponse(BaseModel):
    """Response from session start.

    For modes with eager exercise generation (Vocabulary, Sentences),
    `first_item` contains the first exercise. For Speaking and Conversation
    modes, `first_item` is null and the client requests items via
    follow-up endpoints.
    """

    session_id: UUID
    mode: SessionMode
    started_at: datetime
    first_item: Optional["ExercisePayload"] = None


class EndSessionRequest(BaseModel):
    """POST /api/v1/session/end"""

    session_id: UUID


class SessionSummary(BaseModel):
    """Returned at the end of every session."""

    session_id: UUID
    mode: SessionMode
    started_at: datetime
    ended_at: datetime
    items_attempted: int
    items_correct: int
    state_changes: list["StateChangeNotification"]
    onramp_additions: list["OnRampNotification"]  # Conversation mode only
    pronunciation_coverage_changes: list["PronunciationCoverageNotification"]  # Speaking mode only
    pacer_decisions: list["PacerDecisionSummary"]
    cost_usd_estimate: float


class StateChangeNotification(BaseModel):
    """Surfaced in session summary when a sense changed semantic state."""

    sense_id: UUID
    sense_identifier: str  # e.g., "quedar:to_remain"
    from_state: Optional[SemanticState]
    to_state: SemanticState
    reason: str


class OnRampNotification(BaseModel):
    """Surfaced in session summary for on-ramp additions."""

    word_id: UUID
    word_surface_form: str
    comprehension_evaluation: ConversationComprehension
    resulting_action: str


class PronunciationCoverageNotification(BaseModel):
    """Surfaced in session summary when a phoneme or word transitioned."""

    target_type: PronunciationTargetType
    target_value: str
    transitioned_to: str  # "covered" | "uncovered"


class PacerDecisionSummary(BaseModel):
    """Summary of a Pacer decision for the session-end notification."""

    lever: PacerLeverName
    decision_type: str  # "advance" | "hold" | "suggest_ease_back"
    from_state: str
    to_state: str
    headline: str  # One-sentence summary for UI


# --------------------------------------------------------------------------- #
# Exercises                                                                   #
# --------------------------------------------------------------------------- #


class ExercisePayload(BaseModel):
    """An exercise as delivered to the frontend."""

    exercise_id: UUID
    format: ExerciseFormat
    prompt_text: str
    expected_response_shape: dict[str, Any]
    target_sense_identifier: Optional[str]  # for UI hints
    grammar_hint: Optional[str] = None  # e.g., "use the preterite"


class RespondToExerciseRequest(BaseModel):
    """POST /api/v1/exercise/respond.

    For audio responses, send via multipart/form-data with this model
    serialized in a `metadata` field and the audio in a `audio` field.
    """

    exercise_id: UUID
    response_text: str
    response_audio_path: Optional[str] = None  # Server-side path after upload


class RespondToExerciseResponse(BaseModel):
    """Result of evaluating a user response."""

    exercise_id: UUID
    outcome: ExerciseOutcome
    score: float
    reasoning: str  # Claude's explanation; rendered for the user
    state_change: Optional[StateChangeNotification] = None
    next_item: Optional[ExercisePayload] = None  # If session continues


# --------------------------------------------------------------------------- #
# Conversation                                                                #
# --------------------------------------------------------------------------- #


class ConversationTurnRequest(BaseModel):
    """POST /api/v1/conversation/turn (user turn).

    Same multipart pattern for audio.
    """

    session_id: UUID
    user_text: str  # transcribed via speech engine if user spoke
    user_audio_path: Optional[str] = None


class ConversationTurnResponse(BaseModel):
    """Tutor's reply."""

    user_turn_id: UUID
    tutor_turn_id: UUID
    tutor_text: str
    tutor_audio_path: Optional[str] = None  # If voice mode active
    onramp_evaluations: list[OnRampNotification]  # for stretch words from PRIOR tutor turn
    stretch_budget_remaining: int


# --------------------------------------------------------------------------- #
# Pronunciation (Speaking mode)                                               #
# --------------------------------------------------------------------------- #


class ScorePronunciationRequest(BaseModel):
    """POST /api/v1/pronunciation/score.

    Sent during Speaking mode after the user reads/repeats a prompt.
    Audio sent via multipart.
    """

    session_id: UUID
    target_type: PronunciationTargetType
    target_value: str
    word_id: Optional[UUID] = None
    audio_path: str  # Server-side path after upload


class ScorePronunciationResponse(BaseModel):
    outcome: PronunciationOutcome
    confidence: float
    coverage_change: Optional[PronunciationCoverageNotification] = None
    next_prompt: Optional["SpeakingPrompt"] = None


class SpeakingPrompt(BaseModel):
    """A speaking-mode prompt for the user to read/repeat."""

    target_type: PronunciationTargetType
    target_value: str
    reference_audio_path: Optional[str] = None  # Native-speaker audio for "repeat after"
    word_id: Optional[UUID] = None


class PronunciationCoverageResponse(BaseModel):
    """GET /api/v1/pronunciation/coverage."""

    phoneme_coverage_pct: float
    phoneme_breakdown: dict[str, str]  # phoneme_symbol -> state
    word_coverage_pct: float
    word_coverage_total: int
    word_coverage_covered: int


# --------------------------------------------------------------------------- #
# Vocabulary                                                                  #
# --------------------------------------------------------------------------- #


class VocabularyListResponse(BaseModel):
    """GET /api/v1/vocab."""

    confirmed_count: int
    candidate_count: int
    learning_count: int
    untested_count: int
    senses: list["VocabularyListItem"]


class VocabularyListItem(BaseModel):
    sense_id: UUID
    word_surface_form: str
    sense_identifier: str
    gloss_en: str
    semantic_state: SemanticState
    pronunciation_state: str  # "covered" | "uncovered" | "n/a"
    next_due: Optional[datetime] = None


class WordDetailResponse(BaseModel):
    """GET /api/v1/vocab/{wordId}."""

    word_id: UUID
    surface_form: str
    senses: list["SenseDetail"]
    pronunciation_state: str
    pronunciation_attempt_count: int


class SenseDetail(BaseModel):
    sense_id: UUID
    sense_identifier: str
    gloss_en: str
    example_sentences: list[str]
    semantic_state: SemanticState
    review_count: int
    next_due: Optional[datetime]
    state_history_summary: list[str]  # Human-readable transition log


class AddWordRequest(BaseModel):
    """POST /api/v1/vocab/word."""

    surface_form: str
    candidate_senses: list["CandidateSense"]


class CandidateSense(BaseModel):
    sense_identifier: str
    gloss_en: str


# --------------------------------------------------------------------------- #
# Explain in English                                                          #
# --------------------------------------------------------------------------- #


class ExplainRequest(BaseModel):
    """POST /api/v1/explain.

    Streamed response. Does not advance or end the session.
    """

    session_id: UUID
    triggering_exercise_id: Optional[UUID] = None
    triggering_turn_id: Optional[UUID] = None
    trigger_method: TriggerMethod


# Response is streamed text; no formal Response model.


# --------------------------------------------------------------------------- #
# Pacer                                                                       #
# --------------------------------------------------------------------------- #


class PacerStatusResponse(BaseModel):
    """GET /api/v1/pacer."""

    levers: list["PacerLeverStatus"]
    active_suggestions: list["PacerSuggestion"]


class PacerLeverStatus(BaseModel):
    lever: PacerLeverName
    current_state: str
    last_advancement_at: Optional[datetime]
    cooldown_expires_at: Optional[datetime]
    next_signal_progress: list["PacerSignalProgress"]


class PacerSignalProgress(BaseModel):
    """How close a signal is to its threshold for the next advancement."""

    signal_name: str
    current_value: float
    threshold: float
    direction: str  # "above" | "below" — which way passes the threshold
    headline: str  # e.g., "Translation accuracy 81% (need 85%)"


class PacerSuggestion(BaseModel):
    decision_id: UUID
    lever: PacerLeverName
    headline: str  # e.g., "Production at production_heavy for 8 days, accuracy 54%"
    suggested_target_state: str


class PacerDecisionsResponse(BaseModel):
    """GET /api/v1/pacer/decisions."""

    decisions: list["PacerDecisionListItem"]


class PacerDecisionListItem(BaseModel):
    decision_id: UUID
    timestamp: datetime
    lever: PacerLeverName
    decision_type: str
    from_state: str
    to_state: str
    reasoning_text: str


class PacerRegressionRequest(BaseModel):
    """POST /api/v1/pacer/regress."""

    lever: PacerLeverName
    target_state: str
    user_reason: str  # Why; written to the decision log


class DismissSuggestionRequest(BaseModel):
    """POST /api/v1/pacer/dismiss-suggestion."""

    lever: PacerLeverName


# --------------------------------------------------------------------------- #
# Progress / CEFR                                                             #
# --------------------------------------------------------------------------- #


class ProgressResponse(BaseModel):
    """GET /api/v1/progress."""

    cefr_level_estimate: str
    cefr_reasoning: str
    confirmed_vocabulary_count: int
    pronunciation_phoneme_pct: float
    pronunciation_word_pct: float
    thematic_domain_coverage: dict[str, float]  # domain_name -> coverage_pct
    weekly_review_due_at: datetime
    weekly_review_overdue: bool


# --------------------------------------------------------------------------- #
# Weekly review                                                               #
# --------------------------------------------------------------------------- #


class WeeklyReviewStartResponse(BaseModel):
    """POST /api/v1/review/weekly."""

    session_id: UUID
    candidate_senses_count: int  # Number to be tested
    confirmed_maintenance_count: int
    pronunciation_sample_count: int
    estimated_duration_minutes: int


# Forward references resolution
StartSessionResponse.model_rebuild()
SessionSummary.model_rebuild()
RespondToExerciseResponse.model_rebuild()
ScorePronunciationResponse.model_rebuild()
VocabularyListResponse.model_rebuild()
WordDetailResponse.model_rebuild()
AddWordRequest.model_rebuild()
PacerStatusResponse.model_rebuild()
PacerLeverStatus.model_rebuild()
PacerDecisionsResponse.model_rebuild()

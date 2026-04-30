"""
Pydantic models for every persisted entity in the system.

DESIGN NOTES:
- These are CONTRACT models, not ORM models. They define field types and
  validation invariants. The ORM layer (SQLAlchemy) will mirror these but
  may add additional fields for relationship management.

- Every entity has a UUID primary key. We use UUIDs (not autoincrementing
  integers) to make merges/imports/syncs trivially possible later.

- Timestamps are timezone-aware UTC datetimes. The frontend converts to local
  time for display.

- Append-only entities (StateTransition, PacerDecision, ExerciseResult, etc.)
  do NOT have an `updated_at` field — they are immutable once written.
  Mutable entities (PacerLever, FsrsState) DO have `updated_at`.

- Validation is enforced at model-construction time. If the Pacer constructs a
  PacerDecision with from_state == to_state but decision_type == ADVANCE,
  that's a bug we want surfaced immediately, not silently logged.

Spec reference: §6 (Data Model) of castellano-spec-v0.4.
"""

from datetime import datetime
from typing import Any, Optional
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .enums import (
    BreadthState,
    CefrLevel,
    ClaudeModel,
    ConversationComprehension,
    DepthState,
    ExerciseFormat,
    ExerciseOutcome,
    Gender,
    GrammarState,
    GrammaticalConstruction,
    PacerDecisionType,
    PacerLeverName,
    PartOfSpeech,
    ProductionState,
    PronunciationCoverageState,
    PronunciationOutcome,
    PronunciationTargetType,
    ScorerName,
    SemanticState,
    SessionMode,
    Speaker,
    TriggerMethod,
)


# --------------------------------------------------------------------------- #
# Lexicon: Word and Sense                                                     #
# --------------------------------------------------------------------------- #


class Word(BaseModel):
    """
    A surface form / lemma in the Castilian lexicon.

    A Word can have multiple Senses (e.g. `quedar` has senses for "to remain",
    "to agree to meet", "to fit (clothing)"). The vocabulary engine tracks
    state at the Sense level, not the Word level.

    Spec reference: §6.2.
    """

    id: UUID = Field(default_factory=uuid4)
    surface_form: str  # e.g., "quedar", "casa", "el"
    lemma: str         # canonical form; same as surface_form for non-inflected
    part_of_speech: PartOfSpeech
    gender: Gender
    cefr_level_introduced: CefrLevel  # Lowest CEFR level this word appears at
    ipa_pronunciation: Optional[str] = None  # e.g., "ke.ˈðaɾ"
    audio_sample_path: Optional[str] = None  # Filesystem path to native-speaker audio
    frequency_rank: Optional[int] = None  # Rank within Plan curricular; lower = more frequent

    created_at: datetime
    archived_at: Optional[datetime] = None  # Soft delete; archived words stay in DB

    model_config = ConfigDict(frozen=False)  # Words can be edited (e.g. correcting a typo)


class Sense(BaseModel):
    """
    A specific meaning of a Word.

    THIS IS THE UNIT OF VOCABULARY TRACKING. The vocabulary engine, FSRS, the
    state machine, and the user's "vocabulary count" all operate on Senses,
    never on Words directly.

    `sense_rank` matters: rank 1 is the primary/most-frequent sense, rank 2 is
    the next most frequent, etc. The Pacer's Depth lever uses this to decide
    when to introduce secondary senses (per FR-022).

    Spec reference: §6.2.
    """

    id: UUID = Field(default_factory=uuid4)
    word_id: UUID  # FK to Word
    sense_identifier: str  # e.g., "quedar:to_remain", "quedar:to_meet_up"
    gloss_en: str  # English gloss
    example_sentences: list[str]  # ≥3 examples, generated up front
    cefr_level: CefrLevel  # Level for THIS sense (may differ from primary)
    sense_rank: int = Field(ge=1)  # 1 = primary, 2 = first secondary, etc.
    thematic_domain_ids: list[UUID] = Field(default_factory=list)

    created_at: datetime

    @model_validator(mode="after")
    def validate_examples(self) -> "Sense":
        if len(self.example_sentences) < 3:
            raise ValueError(
                f"Sense {self.sense_identifier} requires ≥3 example sentences; "
                f"got {len(self.example_sentences)}"
            )
        return self


class ThematicDomain(BaseModel):
    """
    CEFR thematic domain (greetings, family, food, weather, etc.).

    Static reference data seeded from CEFR / Plan curricular documentation.

    Spec reference: §6.2.
    """

    id: UUID = Field(default_factory=uuid4)
    name: str          # e.g., "Family and personal life"
    name_es: str       # Spanish version, e.g. "Familia y vida personal"
    cefr_level: CefrLevel
    description: str


# --------------------------------------------------------------------------- #
# FSRS state and semantic mastery                                             #
# --------------------------------------------------------------------------- #


class FsrsState(BaseModel):
    """
    Per-sense FSRS scheduler state.

    Parameters per the FSRS algorithm; see the py-fsrs library docs. We mirror
    the library's state shape here so persistence is straightforward.

    Mutable: updated on every review.

    LIFECYCLE: Created lazily on a sense's first exposure (UNTESTED -> LEARNING
    transition), NOT at sense registration. UNTESTED senses have no FsrsState
    row; trying to read one before first exposure is a programming error.

    Spec reference: §6.2 FSRS state, §8.6.
    """

    sense_id: UUID  # PK; one FsrsState per Sense
    stability: float
    difficulty: float
    retrievability: float  # Computed from stability + time-since-review
    last_review: Optional[datetime]
    next_due: datetime
    review_count: int = Field(ge=0)
    lapse_count: int = Field(ge=0)
    updated_at: datetime


class StateTransition(BaseModel):
    """
    Append-only audit log of semantic state changes for a Sense.

    The current state of a Sense is derived from the LATEST StateTransition
    for that sense. We never overwrite state; we only insert.

    Spec reference: §6.3, FR-002.
    """

    id: UUID = Field(default_factory=uuid4)
    sense_id: UUID
    from_state: Optional[SemanticState]  # None for the initial UNTESTED entry
    to_state: SemanticState
    reason: str  # Human-readable: "passed weekly review", "3 corrects in 2 formats", etc.
    triggering_event_id: Optional[UUID] = None  # Exercise result, weekly review, etc.
    timestamp: datetime

    @model_validator(mode="after")
    def from_to_must_differ(self) -> "StateTransition":
        if self.from_state is not None and self.from_state == self.to_state:
            raise ValueError(
                f"StateTransition recorded with from_state == to_state "
                f"({self.from_state}); this is a no-op and indicates a logic bug"
            )
        return self


# --------------------------------------------------------------------------- #
# Pronunciation tracking (independent from semantic)                          #
# --------------------------------------------------------------------------- #


class Phoneme(BaseModel):
    """
    A Castilian phoneme tracked for coverage purposes.

    Static reference data; ~24 entries seeded once. The standard Castilian
    inventory includes /θ/ (ceceo) and /ʎ/ (lleísmo) which are NOT in most
    Latin American Spanish.

    Spec reference: §4.7, FR-035.
    """

    symbol: str  # IPA symbol, e.g., "θ", "r", "ʎ"
    description_en: str  # e.g., "voiceless dental fricative (ceceo s/c)"
    example_words: list[str]  # ≥2 example words featuring this phoneme


class PronunciationAttempt(BaseModel):
    """
    A single pronunciation attempt by the user, scored by a PronunciationScorer.

    Append-only.

    `target_type` discriminates what was being pronounced (phoneme / word /
    phrase). `target_value` is the literal string that was expected, regardless
    of type.

    Spec reference: §6.2 PronunciationAttempt, FR-031, FR-032.
    """

    id: UUID = Field(default_factory=uuid4)
    timestamp: datetime
    target_type: PronunciationTargetType
    target_value: str
    word_id: Optional[UUID] = None  # FK to Word if target was word/phrase containing words
    session_id: UUID  # FK to Session
    audio_path: str   # Filesystem path to user's audio
    scorer_name: ScorerName
    outcome: PronunciationOutcome
    confidence: float = Field(ge=0.0, le=1.0)
    raw_response: dict[str, Any]  # Full scorer response for debugging


class PhonemeCoverage(BaseModel):
    """
    Coverage state for a single phoneme.

    Mutable: updated when a relevant PronunciationAttempt is recorded.

    Per FR-034:
      uncovered -> covered: ≥2 correct attempts in different sessions
      covered -> uncovered: ≥3 consecutive failures in subsequent sessions
    """

    phoneme_symbol: str  # PK; FK to Phoneme.symbol
    correct_attempts_count: int = Field(ge=0)
    distinct_sessions_with_correct_attempt: int = Field(ge=0)
    consecutive_failures: int = Field(ge=0)
    current_state: PronunciationCoverageState
    last_attempt_at: Optional[datetime] = None
    updated_at: datetime


class WordPronunciationCoverage(BaseModel):
    """
    Coverage state for a single Word's pronounceability.

    Same transition rules as PhonemeCoverage.

    Independent from the Word's semantic state — a word can be CONFIRMED for
    semantics and UNCOVERED for pronunciation.
    """

    word_id: UUID  # PK; FK to Word
    correct_attempts_count: int = Field(ge=0)
    distinct_sessions_with_correct_attempt: int = Field(ge=0)
    consecutive_failures: int = Field(ge=0)
    current_state: PronunciationCoverageState
    last_attempt_at: Optional[datetime] = None
    updated_at: datetime


# --------------------------------------------------------------------------- #
# Sessions and exercises                                                      #
# --------------------------------------------------------------------------- #


class Session(BaseModel):
    """
    A user-initiated work session in one of the four modes (or a system-
    initiated weekly review).

    Spec reference: §6.2 Session, FR-040.
    """

    id: UUID = Field(default_factory=uuid4)
    mode: SessionMode
    started_at: datetime
    ended_at: Optional[datetime] = None  # Set when session is finalized
    summary_stats: dict[str, Any] = Field(default_factory=dict)  # Mode-specific
    pacer_evaluated_at_end: bool = False  # True once Pacer has run post-session


class Exercise(BaseModel):
    """
    A single generated exercise presented to the user.

    Append-only (an exercise is generated once and never edited).

    `generation_prompt_hash` lets us replay or audit Claude's generation later.
    `grammar_constructions_required` is set by the Tutor based on the current
    Grammar lever state — useful for evaluating whether the user's response
    actually exercises that construction.

    Spec reference: §6.2 Exercise.
    """

    id: UUID = Field(default_factory=uuid4)
    session_id: UUID
    target_sense_id: Optional[UUID]  # None for Speaking exercises
    format: ExerciseFormat
    prompt_text: str  # What the user sees
    expected_response_shape: dict[str, Any]  # Schema hint for evaluation
    grammar_constructions_required: list[GrammaticalConstruction] = Field(default_factory=list)
    generated_at: datetime
    generation_model: ClaudeModel
    generation_prompt_hash: str  # SHA-256 of the construction prompt


class ExerciseResultDraft(BaseModel):
    """
    Transient transfer object: the Tutor Engine's evaluation output BEFORE
    the Vocabulary Engine has decided whether a state transition occurred.

    Not persisted. Produced by `ITutorEngine.evaluate_response`; consumed by
    `IVocabularyEngine.record_exercise_result`, which produces a final
    `ExerciseResult` plus the optional `StateTransition`.

    Why this split: the Tutor cannot know whether a result will cause a state
    transition — only the Vocabulary Engine can, since the decision depends on
    historical exercise results, current FSRS state, and the state machine.
    Letting the Tutor populate `state_change_triggered` was an anti-pattern.

    Spec reference: §6.2 ExerciseResult, FR-009.
    """

    exercise_id: UUID
    user_response_text: str
    user_response_audio_path: Optional[str] = None
    outcome: ExerciseOutcome
    score: float = Field(ge=0.0, le=1.0)
    reasoning: str  # Claude's explanation of the grade
    grammar_constructions_used: list[GrammaticalConstruction] = Field(default_factory=list)
    latency_ms: int = Field(ge=0)
    evaluation_model: ClaudeModel
    timestamp: datetime


class ExerciseResult(BaseModel):
    """
    Evaluation of a user's response to an Exercise — final, persisted form.

    Append-only.

    `grammar_constructions_used` is extracted by Claude from the user's
    response (separate from `grammar_constructions_required` on the exercise).
    The Pacer's Grammar lever uses this to detect unprompted construction use
    (FR-023).

    `state_change_triggered` is set by the Vocabulary Engine when it records
    the draft, never by the Tutor Engine. See `ExerciseResultDraft`.

    Spec reference: §6.2 ExerciseResult, FR-009.
    """

    id: UUID = Field(default_factory=uuid4)
    exercise_id: UUID
    user_response_text: str
    user_response_audio_path: Optional[str] = None
    outcome: ExerciseOutcome
    score: float = Field(ge=0.0, le=1.0)
    reasoning: str  # Claude's explanation of the grade
    grammar_constructions_used: list[GrammaticalConstruction] = Field(default_factory=list)
    latency_ms: int = Field(ge=0)
    state_change_triggered: bool  # Did this result cause a StateTransition?
    evaluation_model: ClaudeModel
    timestamp: datetime


# --------------------------------------------------------------------------- #
# Conversation                                                                #
# --------------------------------------------------------------------------- #


class ConversationTurn(BaseModel):
    """
    One turn in a Conversation-mode session.

    Speaker is either "user" or "tutor". Both have text; user turns may also
    have audio_path; tutor turns may also have audio_path (TTS output) and a
    list of words-surfaced (untracked words the tutor introduced).

    Spec reference: §6.2 ConversationTurn.
    """

    id: UUID = Field(default_factory=uuid4)
    session_id: UUID
    speaker: Speaker
    sequence_number: int = Field(ge=0)  # Within session
    text: str
    audio_path: Optional[str] = None
    words_surfaced: list[UUID] = Field(default_factory=list)  # Word IDs of stretch-budget introductions
    constructions_used: list[GrammaticalConstruction] = Field(default_factory=list)
    timestamp: datetime


class ConversationOnRamp(BaseModel):
    """
    Record of a stretch-budget word being routed into the vocabulary system
    based on the user's response in conversation.

    Append-only.

    Spec reference: §4.6, §6.2 ConversationOnRamp, FR-036, FR-037.
    """

    id: UUID = Field(default_factory=uuid4)
    introducing_turn_id: UUID  # FK to the tutor turn that surfaced the word
    user_response_turn_id: UUID  # FK to the user turn that demonstrated comprehension (or not)
    word_id: UUID
    comprehension_evaluation: ConversationComprehension
    claude_reasoning: str
    resulting_action: str  # e.g., "fast_tracked_to_learning", "added_untested", "added_priority_drill"
    evaluation_model: ClaudeModel
    timestamp: datetime


class EnglishExplanation(BaseModel):
    """
    Record of an "Explain in English" invocation.

    Append-only. Used both to resume the session afterward (the trigger context
    is the resume point) and as a learning signal — frequent invocations on
    the same construction tell us the user has a comprehension gap there.

    Spec reference: FR-042, FR-043, FR-044, R-021.
    """

    id: UUID = Field(default_factory=uuid4)
    session_id: UUID
    triggered_by_exercise_id: Optional[UUID] = None
    triggered_by_turn_id: Optional[UUID] = None
    trigger_method: TriggerMethod
    user_context_snapshot: dict[str, Any]  # What was on screen at trigger
    explanation_text: str
    timestamp: datetime

    @model_validator(mode="after")
    def must_have_one_trigger_source(self) -> "EnglishExplanation":
        if (self.triggered_by_exercise_id is None) == (self.triggered_by_turn_id is None):
            raise ValueError(
                "EnglishExplanation must have exactly one of "
                "triggered_by_exercise_id or triggered_by_turn_id set"
            )
        return self


# --------------------------------------------------------------------------- #
# Pacer                                                                       #
# --------------------------------------------------------------------------- #


class PacerLever(BaseModel):
    """
    Current state of one of the four Pacer levers.

    Mutable. Exactly four rows in the table; one per lever. Updated when the
    Pacer advances or the user manually regresses.

    Spec reference: §4.5, §6.2 PacerLever.
    """

    lever_name: PacerLeverName  # PK
    # current_state is one of BreadthState/DepthState/GrammarState/ProductionState
    # depending on lever_name; stored as string here, validated by application logic
    current_state: str
    last_advancement_at: Optional[datetime] = None
    cooldown_expires_at: Optional[datetime] = None
    updated_at: datetime


class PacerSignalSample(BaseModel):
    """
    A single computed signal value used by the Pacer for an evaluation pass.

    Append-only. Stored so Pacer decisions are reproducible — given the same
    samples, the same decision should be reached. This matters when
    calibrating thresholds after weeks of real use.

    Spec reference: §6.2 PacerSignalSample.
    """

    id: UUID = Field(default_factory=uuid4)
    timestamp: datetime
    signal_name: str  # e.g., "accuracy_7day_translate_es_to_en"
    value: float
    computed_from: dict[str, Any]  # Window definition: which exercises fed this


class PacerDecision(BaseModel):
    """
    A single Pacer evaluation decision (advance, hold, or suggest-ease-back).

    Append-only.

    `signals_evaluated` is the FULL evaluation context — every signal looked
    at, what value it had, what threshold it was compared against, and whether
    that signal contributed positively or negatively to the decision. This
    enables the user-browsable "why didn't I advance" view.

    Spec reference: §6.2 PacerDecision, FR-027.
    """

    id: UUID = Field(default_factory=uuid4)
    timestamp: datetime
    lever: PacerLeverName
    decision_type: PacerDecisionType
    from_state: str
    to_state: str  # Same as from_state for HOLD; same for SUGGEST_EASE_BACK
    signals_evaluated: list[dict[str, Any]]
    reasoning_text: str  # Human-readable summary

    @model_validator(mode="after")
    def state_consistency(self) -> "PacerDecision":
        if self.decision_type == PacerDecisionType.ADVANCE and self.from_state == self.to_state:
            raise ValueError("ADVANCE decision must have from_state != to_state")
        if self.decision_type == PacerDecisionType.HOLD and self.from_state != self.to_state:
            raise ValueError("HOLD decision must have from_state == to_state")
        if (
            self.decision_type == PacerDecisionType.SUGGEST_EASE_BACK
            and self.from_state != self.to_state
        ):
            raise ValueError(
                "SUGGEST_EASE_BACK decision must have from_state == to_state "
                "(it is a notification, not a state change)"
            )
        if (
            self.decision_type == PacerDecisionType.USER_REGRESSED
            and self.from_state == self.to_state
        ):
            # TODO: also assert that to_state is an *earlier* state for this lever
            # once a lever-ordering helper exists. For now, the inequality check
            # catches no-op regressions.
            raise ValueError(
                "USER_REGRESSED decision must have from_state != to_state "
                "(a no-op regression is a bug)"
            )
        return self


# --------------------------------------------------------------------------- #
# Priority drill flags                                                        #
# --------------------------------------------------------------------------- #


class PriorityDrillFlag(BaseModel):
    """
    Flag indicating a sense should be force-included in the next Vocabulary or
    Sentences mode session, ahead of FSRS scheduling.

    Set by:
      - Conversation on-ramp when the user STRUGGLED with a stretch word
      - Manual flagging from the Vocabulary Browser (future)

    Cleared when:
      - One successful exercise on the flagged sense in any mode

    Spec reference: FR-038.
    """

    id: UUID = Field(default_factory=uuid4)
    sense_id: UUID
    set_by: str  # "conversation_onramp" | "manual" | etc.
    set_by_event_id: Optional[UUID] = None  # FK to the originating event
    set_at: datetime
    cleared_at: Optional[datetime] = None
    cleared_by_exercise_id: Optional[UUID] = None

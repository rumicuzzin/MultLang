"""
Abstract base classes defining the public interface of every backend module.

DESIGN PRINCIPLE: These ABCs are the integration contract between modules.
A change to any signature here is a breaking change and requires updating
every caller and re-running the test set against the new contract.

Concrete implementations live in:
    backend/vocabulary_engine/
    backend/pacer/
    backend/tutor_engine/
    backend/speech_engine/
    backend/pronunciation_engine/

Spec reference: §8 Architecture (castellano-spec-v0.4).
"""

from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any, Optional
from uuid import UUID

from .entities import (
    ConversationOnRamp,
    ConversationTurn,
    EnglishExplanation,
    Exercise,
    ExerciseResult,
    ExerciseResultDraft,
    FsrsState,
    PacerDecision,
    PacerLever,
    PriorityDrillFlag,
    PronunciationAttempt,
    Sense,
    Session,
    StateTransition,
    Word,
)
from .enums import (
    CefrLevel,
    ConversationComprehension,
    ExerciseFormat,
    ExerciseOutcome,
    GrammaticalConstruction,
    PacerLeverName,
    PronunciationOutcome,
    PronunciationTargetType,
    ScorerName,
    SemanticState,
    SessionMode,
)


# --------------------------------------------------------------------------- #
# Vocabulary Engine                                                           #
# --------------------------------------------------------------------------- #


class IVocabularyEngine(ABC):
    """
    Owns the FSRS layer, the semantic state machine, and validation logic.

    PURE LOGIC, NO AI. Every method here is deterministic given inputs and
    database state. This is the most heavily unit-tested module.

    Spec reference: §8.1 module 1, FR-001 through FR-006.

    INVARIANTS the implementation must maintain:
    1. A Sense's current SemanticState is always derivable from the latest
       StateTransition for that sense.
    2. State transitions only happen via record_exercise_result() or
       process_weekly_review_outcome(); never by direct mutation.
    3. The vocabulary count exposed via get_confirmed_vocabulary_count() is
       always consistent with the StateTransition log.
    4. FSRS updates are atomic with state transition writes — both happen or
       neither happens.
    """

    @abstractmethod
    def add_sense(self, sense: Sense, initial_state: SemanticState = SemanticState.UNTESTED) -> StateTransition:
        """
        Register a new sense in the tracking system.

        Returns the StateTransition recording the initial state.

        FsrsState is NOT created at registration. It is created lazily on the
        sense's first transition out of UNTESTED (typically UNTESTED ->
        LEARNING on first exposure). UNTESTED senses are not scheduled, so
        giving them FsrsState rows is dead weight.

        Used by:
        - Manual additions via the API
        - Pacer's Breadth advancement (batch of 10 senses)
        - Pacer's Depth advancement (secondary senses)
        - ConversationOnRamp routing (handled-well -> LEARNING with credit;
          in this case initial_state=LEARNING and FsrsState is created here)
        """
        ...

    @abstractmethod
    def record_exercise_result(
        self, draft: ExerciseResultDraft
    ) -> tuple[ExerciseResult, Optional[StateTransition]]:
        """
        Process an exercise result draft: persist the final ExerciseResult,
        update FSRS state, evaluate state machine transitions, persist any
        resulting StateTransition.

        Returns (persisted_result, state_transition_or_None).

        IMPLEMENTATION NOTES:
        - Must read the exercise's target_sense_id (looked up via the draft's
          exercise_id), the exercise's format, and the draft's outcome.
        - Must check the LEARNING -> CANDIDATE transition rule (FR-003):
          ≥3 successful exercises across ≥2 formats with ≥24h between first
          and third success.
        - Speaking mode results do NOT call this method — they go to the
          Pronunciation Engine instead.
        - LAPSED transitions on 2 consecutive Again responses on a CONFIRMED
          sense per FR-005.
        - The persisted ExerciseResult sets `state_change_triggered` based on
          whether a StateTransition was produced. Tutor Engine never sets this
          field; the Tutor returns an ExerciseResultDraft.

        FSRS RATING MAPPING (FR-046):
          INCORRECT             -> Again
          PARTIAL, score < 0.7  -> Hard
          PARTIAL, score >= 0.7 -> Good
          CORRECT               -> Good
          (Easy is reserved for V2; not used in V1.)
        """
        ...

    @abstractmethod
    def process_weekly_review_outcome(
        self, sense_id: UUID, passed: bool, fresh_contexts_count: int
    ) -> Optional[StateTransition]:
        """
        Apply weekly review outcome to a sense.

        CANDIDATE -> CONFIRMED requires passed=True AND fresh_contexts_count ≥ 2
        (FR-004). Otherwise drops back to LEARNING.

        Spec reference: FR-004.
        """
        ...

    @abstractmethod
    def get_due_senses(self, limit: int, mode: SessionMode) -> list[tuple[Sense, ExerciseFormat]]:
        """
        Return senses due for review, paired with the exercise format the
        scheduler chose for each.

        The (sense, format) pairing matters: the engine should not return
        the same sense with the same format twice in a row, and should bias
        toward formats the user hasn't seen for that sense recently.

        For mode=VOCABULARY, formats are drawn from the Vocabulary subset
        (TRANSLATE_EN_ES, TRANSLATE_ES_EN, DEFINITION_MATCH, etc.).
        For mode=SENTENCES, from the Sentences subset.
        Other modes raise NotImplementedError on this method (they don't use
        FSRS scheduling).

        Priority drill flags (PriorityDrillFlag) override FSRS — flagged
        senses come first regardless of due date (FR-038).
        """
        ...

    @abstractmethod
    def get_current_state(self, sense_id: UUID) -> SemanticState:
        """Return the current SemanticState for a sense."""
        ...

    @abstractmethod
    def get_fsrs_state(self, sense_id: UUID) -> FsrsState:
        """Return the current FSRS state for a sense."""
        ...

    @abstractmethod
    def get_confirmed_vocabulary_count(self) -> int:
        """
        Return count of senses currently in CONFIRMED state.

        This is the headline number on the dashboard.
        """
        ...

    @abstractmethod
    def get_active_pool(self) -> list[Sense]:
        """
        Return senses currently in LEARNING, CANDIDATE, or CONFIRMED state
        (i.e. eligible for exercises and tutor speech).

        Used by the Pacer for pool-saturation calculations and by the Tutor
        Engine for vocabulary scoping.
        """
        ...

    @abstractmethod
    def get_state_history(self, sense_id: UUID) -> list[StateTransition]:
        """Return all StateTransitions for a sense, oldest first."""
        ...

    @abstractmethod
    def set_priority_drill_flag(self, sense_id: UUID, set_by: str, set_by_event_id: Optional[UUID]) -> PriorityDrillFlag:
        """Flag a sense for priority drill in the next Vocabulary/Sentences session."""
        ...

    @abstractmethod
    def clear_priority_drill_flag(self, sense_id: UUID, by_exercise_id: UUID) -> None:
        """Clear the priority drill flag after one successful exercise."""
        ...


# --------------------------------------------------------------------------- #
# Pacer                                                                       #
# --------------------------------------------------------------------------- #


class IPacer(ABC):
    """
    Macro-progression engine: monitors performance, advances levers.

    PURE LOGIC, NO AI. Reads from the database, computes signals, makes
    advancement decisions. Runs only between sessions, never during.

    INVARIANTS:
    1. Auto-regression is impossible. Only user_initiated_regression() can
       lower a lever's state.
    2. Cooldowns are absolute: if cooldown_expires_at > now, no advancement
       on that lever, period.
    3. Every evaluate_after_session() call writes ≥1 PacerDecision per lever
       (advance, hold, or suggest_ease_back) so the decision log shows the
       Pacer's reasoning even when nothing changed.

    Spec reference: §4.5, FR-019 through FR-030.
    """

    @abstractmethod
    def evaluate_after_session(self, session_id: UUID) -> list[PacerDecision]:
        """
        Run a full Pacer evaluation pass after a session ends.

        For each of the 4 levers, computes the relevant signals, checks
        thresholds + cooldown, and emits a PacerDecision (ADVANCE, HOLD, or
        SUGGEST_EASE_BACK).

        For ADVANCE on Breadth, also calls VocabularyEngine.add_sense() for
        the new batch of word-senses (FR-029).

        Returns the list of PacerDecisions made (one per lever, so always 4
        unless a lever is on cooldown — even cooldown produces a HOLD entry).
        """
        ...

    @abstractmethod
    def get_lever_state(self, lever: PacerLeverName) -> PacerLever:
        """Return the current state of a lever."""
        ...

    @abstractmethod
    def get_all_lever_states(self) -> list[PacerLever]:
        """Return states for all four levers."""
        ...

    @abstractmethod
    def user_initiated_regression(
        self, lever: PacerLeverName, target_state: str, user_reason: str
    ) -> PacerDecision:
        """
        Apply a user-initiated regression on a lever.

        target_state must be a valid earlier state for that lever (e.g.
        Breadth can go from CORE_1000 to CORE_500, but not to a state ahead
        of its current position).

        Records a PacerDecision with decision_type=USER_REGRESSED.
        """
        ...

    @abstractmethod
    def get_decisions(
        self,
        lever: Optional[PacerLeverName] = None,
        since: Optional[datetime] = None,
        limit: int = 100,
    ) -> list[PacerDecision]:
        """Return the decision log, filterable."""
        ...

    @abstractmethod
    def get_active_suggestions(self) -> list[PacerDecision]:
        """
        Return any non-dismissed SUGGEST_EASE_BACK decisions for display on
        the dashboard.
        """
        ...

    @abstractmethod
    def dismiss_suggestion(self, lever: PacerLeverName) -> None:
        """User dismissed a SUGGEST_EASE_BACK without acting on it."""
        ...


# --------------------------------------------------------------------------- #
# Tutor Engine                                                                #
# --------------------------------------------------------------------------- #


class ITutorEngine(ABC):
    """
    Owns Claude prompts, response parsing, evaluation logic.

    Calls Claude (Sonnet for generation, Opus for evaluation per §8.6).

    Reads from but does not write to the Vocabulary Engine (it gets handed
    the active pool and Pacer state and produces exercises/responses; state
    changes flow back through the Vocabulary Engine).

    Spec reference: §8.1 module 3.
    """

    @abstractmethod
    def generate_exercise(
        self,
        target_sense: Sense,
        format: ExerciseFormat,
        active_pool: list[Sense],
        pacer_state: dict[PacerLeverName, str],
    ) -> Exercise:
        """
        Generate an exercise.

        `pacer_state` is a dict like {BREADTH: "core_500", GRAMMAR: "present_only", ...}
        passed verbatim into the generation prompt so the model can adjust
        complexity (only use words from active_pool, only use constructions
        the Grammar lever permits, etc.).

        Uses Claude Sonnet.
        """
        ...

    @abstractmethod
    def evaluate_response(
        self,
        exercise: Exercise,
        user_response_text: str,
        target_sense: Sense,
    ) -> ExerciseResultDraft:
        """
        Evaluate a user's response.

        Uses Claude Opus.

        Returns an ExerciseResultDraft — a transient transfer object without
        `state_change_triggered`. The Vocabulary Engine produces the final
        ExerciseResult (and any StateTransition) via record_exercise_result.

        Must populate `grammar_constructions_used` based on Claude's analysis
        of the response — this feeds the Pacer's Grammar lever signals
        (FR-023).
        """
        ...

    @abstractmethod
    def generate_conversation_turn(
        self,
        session_id: UUID,
        prior_turns: list[ConversationTurn],
        active_pool: list[Sense],
        pacer_state: dict[PacerLeverName, str],
        stretch_budget_remaining: int,
    ) -> ConversationTurn:
        """
        Generate the next tutor turn in a conversation.

        Uses Claude Sonnet.

        Tutor MAY introduce up to `stretch_budget_remaining` new words; any
        new words used must be tagged in `words_surfaced`. The conversational
        on-ramp will be evaluated separately on the user's next response.
        """
        ...

    @abstractmethod
    def evaluate_onramp_comprehension(
        self,
        introducing_turn: ConversationTurn,
        word_id: UUID,
        user_response_turn: ConversationTurn,
    ) -> ConversationOnRamp:
        """
        Evaluate whether the user comprehended a stretch-budget word.

        Uses Claude Opus.

        Returns a ConversationOnRamp with a comprehension_evaluation of
        HANDLED_WELL, HANDLED_NEUTRAL, or STRUGGLED, plus reasoning.

        The caller (typically the API layer) is responsible for then calling
        VocabularyEngine.add_sense() and/or set_priority_drill_flag() based
        on the comprehension evaluation.
        """
        ...

    @abstractmethod
    def explain_in_english(
        self,
        session_id: UUID,
        context: dict[str, Any],
        triggering_exercise_id: Optional[UUID] = None,
        triggering_turn_id: Optional[UUID] = None,
    ) -> EnglishExplanation:
        """
        Generate an English-language explanation of the current item.

        Uses Claude Sonnet (cheap; this gets invoked frequently per R-021).

        Does NOT modify session state. The session can resume immediately
        after the explanation is rendered.

        Spec reference: FR-042 through FR-044.
        """
        ...

    @abstractmethod
    def assess_cefr_level(
        self,
        confirmed_vocabulary: list[Sense],
        recent_productions: list[str],
    ) -> tuple[CefrLevel, str]:
        """
        Estimate the user's current CEFR level.

        Uses Claude Opus.

        Returns (level, reasoning). Level is a CefrLevel enum value; the API
        layer converts to its string form at the serialization boundary.

        Run after each weekly review. Spec reference: FR-018.
        """
        ...

    @abstractmethod
    def compose_weekly_review_session(
        self,
        candidate_senses: list[Sense],
        confirmed_senses_due_for_maintenance: list[Sense],
        pronunciation_phoneme_sample_size: int,
        pronunciation_word_sample_size: int,
    ) -> list[Exercise]:
        """
        Compose the exercise list for a weekly review session.

        For each candidate sense, generate ≥2 exercises in fresh contexts
        (formats and prompts not previously seen by the user).
        For each maintenance sense, generate 1 exercise.
        Plus a small pronunciation sample for decay detection.

        Uses Claude Sonnet.

        Spec reference: Journey 5 in §4.3, FR-013, FR-018, FR-047.
        """
        ...


# --------------------------------------------------------------------------- #
# Speech Engine                                                               #
# --------------------------------------------------------------------------- #


class ISpeechEngine(ABC):
    """
    STT and TTS adapters with a common interface.

    Pluggable: V1 ships with Whisper (STT) and ElevenLabs (TTS); other
    providers slot in via configuration.

    Spec reference: §8.1 module 4.
    """

    @abstractmethod
    def transcribe(self, audio_path: str, language: str = "es-ES") -> tuple[str, float]:
        """
        Transcribe audio to text.

        Returns (transcript, confidence). Confidence is in [0, 1] but its
        meaning depends on the provider — treat as relative.

        Whisper has a known limitation that it normalizes non-native
        pronunciation toward correct text (R-016). Callers needing
        pronunciation correctness should use the PronunciationEngine, not
        rely on the transcript.
        """
        ...

    @abstractmethod
    def synthesize(
        self, text: str, voice: str, output_path: str, language: str = "es-ES"
    ) -> str:
        """
        Generate speech audio from text.

        Returns the path to the generated audio file. Callers should pass
        Castilian voice IDs (e.g. ElevenLabs "Carlos", "Lucia") via the
        `voice` parameter.
        """
        ...


# --------------------------------------------------------------------------- #
# Pronunciation Engine                                                        #
# --------------------------------------------------------------------------- #


class IPronunciationScorer(ABC):
    """
    Pluggable scoring backend for pronunciation assessment.

    V1 ships with WhisperHeuristicScorer (uses Whisper STT, returns
    correct = (normalized_transcript == normalized_expected)).

    Future: AzurePronunciationScorer using Azure Speech Pronunciation
    Assessment for phoneme-level scoring.

    Spec reference: §4.7, FR-031, FR-032.
    """

    @property
    @abstractmethod
    def scorer_name(self) -> ScorerName:
        """Identifier for this scorer; written to PronunciationAttempt records."""
        ...

    @abstractmethod
    def score(
        self, audio_path: str, expected_text: str, language: str = "es-ES"
    ) -> tuple[PronunciationOutcome, float, dict[str, Any]]:
        """
        Score an audio attempt against an expected text.

        Returns (outcome, confidence, raw_response).
        - outcome: CORRECT | INCORRECT | NOT_DETECTED
        - confidence: [0, 1]; meaning depends on scorer
        - raw_response: full provider response, for debugging and future
          re-scoring
        """
        ...


class IPronunciationEngine(ABC):
    """
    Manages pronunciation tracking: phoneme coverage, word coverage,
    decay rules.

    Uses an injected IPronunciationScorer. The Engine owns coverage state;
    the Scorer owns single-attempt scoring.

    Spec reference: §4.7, FR-031 through FR-035.
    """

    @abstractmethod
    def score_attempt(
        self,
        session_id: UUID,
        target_type: PronunciationTargetType,
        target_value: str,
        audio_path: str,
        word_id: Optional[UUID] = None,
    ) -> PronunciationAttempt:
        """
        Score a pronunciation attempt and update coverage state.

        Calls the configured scorer, persists a PronunciationAttempt, then
        applies the FR-034 transition rules to update PhonemeCoverage and
        WordPronunciationCoverage as relevant.

        NOT_DETECTED outcomes (mic failure, silence, scorer error) are logged
        for diagnostics but do not count toward coverage advancement or decay.

        Does NOT affect the semantic vocabulary state (FR-033).
        """
        ...

    @abstractmethod
    def get_phoneme_coverage(self) -> dict[str, str]:
        """
        Return current coverage state for every Castilian phoneme.

        Returns dict of {phoneme_symbol: state} where state is "covered" or
        "uncovered".
        """
        ...

    @abstractmethod
    def get_word_pronunciation_coverage(self, word_id: UUID) -> str:
        """Return current pronunciation coverage state for a word."""
        ...

    @abstractmethod
    def get_phoneme_coverage_percentage(self) -> float:
        """Coverage percentage for the dashboard. covered / total_phonemes."""
        ...

    @abstractmethod
    def get_word_pronunciation_coverage_percentage(
        self, active_pool_word_ids: list[UUID]
    ) -> float:
        """
        Coverage percentage over the active pool.

        Denominator rule: a word is "in the active pool" iff at least one of
        its tracked senses is in LEARNING, CANDIDATE, or CONFIRMED state.
        Callers must pre-deduplicate `active_pool_word_ids` to distinct word
        IDs (deriving from the sense-level active pool returned by
        IVocabularyEngine.get_active_pool).

        Returns pronounceable_distinct_words / distinct_active_pool_words.

        Spec reference: §4.7, FR-035.
        """
        ...

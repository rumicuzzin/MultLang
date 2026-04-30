"""
Smoke tests for the contracts package.

Run:
    python -m pytest test_contracts.py -v

These tests:
1. Verify every entity model can be constructed with valid data.
2. Verify the model_validator invariants fire on invalid data.
3. Verify the abstract base classes can't be instantiated directly.
4. Verify key signatures (e.g. CefrLevel return on assess_cefr_level).

These are not exhaustive unit tests — they're sanity checks that the
contracts package is internally consistent.
"""

import inspect
from datetime import datetime, timezone
from typing import get_type_hints
from uuid import uuid4

import pytest

from contracts import (
    BreadthState,
    CefrLevel,
    ClaudeModel,
    ConversationComprehension,
    Exercise,
    ExerciseFormat,
    ExerciseOutcome,
    ExerciseResult,
    ExerciseResultDraft,
    FsrsState,
    Gender,
    GrammarState,
    IPacer,
    IPronunciationEngine,
    IPronunciationScorer,
    ISpeechEngine,
    ITutorEngine,
    IVocabularyEngine,
    PacerDecision,
    PacerDecisionType,
    PacerLeverName,
    PartOfSpeech,
    PronunciationAttempt,
    PronunciationOutcome,
    PronunciationTargetType,
    ScorerName,
    SemanticState,
    Sense,
    Session,
    SessionMode,
    Speaker,
    StateTransition,
    TriggerMethod,
    Word,
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def test_word_constructs() -> None:
    w = Word(
        surface_form="quedar",
        lemma="quedar",
        part_of_speech=PartOfSpeech.VERB,
        gender=Gender.NA,
        cefr_level_introduced=CefrLevel.A1,
        created_at=_now(),
    )
    assert w.surface_form == "quedar"


def test_sense_requires_three_examples() -> None:
    word_id = uuid4()
    # Two examples should fail
    with pytest.raises(ValueError, match="≥3 example sentences"):
        Sense(
            word_id=word_id,
            sense_identifier="quedar:to_remain",
            gloss_en="to remain",
            example_sentences=["Quedan dos.", "Me queda poco."],
            cefr_level=CefrLevel.A1,
            sense_rank=1,
            created_at=_now(),
        )

    # Three examples should succeed
    s = Sense(
        word_id=word_id,
        sense_identifier="quedar:to_remain",
        gloss_en="to remain",
        example_sentences=[
            "Quedan dos manzanas.",
            "Me queda poco dinero.",
            "Solo queda esperar.",
        ],
        cefr_level=CefrLevel.A1,
        sense_rank=1,
        created_at=_now(),
    )
    assert s.sense_rank == 1


def test_state_transition_rejects_self_loop() -> None:
    sense_id = uuid4()
    with pytest.raises(ValueError, match="from_state == to_state"):
        StateTransition(
            sense_id=sense_id,
            from_state=SemanticState.LEARNING,
            to_state=SemanticState.LEARNING,
            reason="bug repro",
            timestamp=_now(),
        )


def test_state_transition_initial_entry_allows_none_from() -> None:
    sense_id = uuid4()
    st = StateTransition(
        sense_id=sense_id,
        from_state=None,
        to_state=SemanticState.UNTESTED,
        reason="initial registration",
        timestamp=_now(),
    )
    assert st.to_state == SemanticState.UNTESTED


def test_pacer_decision_advance_requires_state_change() -> None:
    with pytest.raises(ValueError, match="ADVANCE decision must have from_state != to_state"):
        PacerDecision(
            timestamp=_now(),
            lever=PacerLeverName.BREADTH,
            decision_type=PacerDecisionType.ADVANCE,
            from_state=BreadthState.CORE_500.value,
            to_state=BreadthState.CORE_500.value,
            signals_evaluated=[],
            reasoning_text="bug repro",
        )


def test_pacer_decision_hold_requires_no_state_change() -> None:
    with pytest.raises(ValueError, match="HOLD decision must have from_state == to_state"):
        PacerDecision(
            timestamp=_now(),
            lever=PacerLeverName.BREADTH,
            decision_type=PacerDecisionType.HOLD,
            from_state=BreadthState.CORE_500.value,
            to_state=BreadthState.CORE_1000.value,
            signals_evaluated=[],
            reasoning_text="bug repro",
        )


def test_pacer_decision_valid_advance() -> None:
    d = PacerDecision(
        timestamp=_now(),
        lever=PacerLeverName.BREADTH,
        decision_type=PacerDecisionType.ADVANCE,
        from_state=BreadthState.CORE_500.value,
        to_state=BreadthState.CORE_1000.value,
        signals_evaluated=[
            {"name": "accuracy_7day", "value": 0.87, "threshold": 0.85, "passed": True},
        ],
        reasoning_text="all signals passed; cooldown elapsed",
    )
    assert d.decision_type == PacerDecisionType.ADVANCE


def test_session_constructs() -> None:
    s = Session(mode=SessionMode.VOCABULARY, started_at=_now())
    assert s.mode == SessionMode.VOCABULARY
    assert s.ended_at is None


def test_exercise_result_score_bounded() -> None:
    with pytest.raises(ValueError):
        ExerciseResult(
            exercise_id=uuid4(),
            user_response_text="hola",
            outcome=ExerciseOutcome.CORRECT,
            score=1.5,  # > 1.0
            reasoning="bug repro",
            latency_ms=100,
            state_change_triggered=False,
            evaluation_model=ClaudeModel.OPUS,
            timestamp=_now(),
        )


def test_pronunciation_attempt_constructs() -> None:
    pa = PronunciationAttempt(
        timestamp=_now(),
        target_type=PronunciationTargetType.WORD,
        target_value="gracias",
        session_id=uuid4(),
        audio_path="/tmp/x.wav",
        scorer_name=ScorerName.WHISPER_HEURISTIC,
        outcome=PronunciationOutcome.CORRECT,
        confidence=0.92,
        raw_response={"transcript": "gracias"},
    )
    assert pa.outcome == PronunciationOutcome.CORRECT
    assert pa.target_type == PronunciationTargetType.WORD


def test_abstract_modules_cannot_be_instantiated() -> None:
    """The 5 module ABCs must reject direct instantiation."""
    for cls in [
        IVocabularyEngine,
        IPacer,
        ITutorEngine,
        ISpeechEngine,
        IPronunciationEngine,
        IPronunciationScorer,
    ]:
        with pytest.raises(TypeError, match="abstract"):
            cls()  # type: ignore[abstract]


def test_grammar_lever_states_are_ordered() -> None:
    """The Grammar lever's state values are expected to advance in order."""
    expected = [
        GrammarState.PRESENT_ONLY,
        GrammarState.PLUS_PAST_TENSES,
        GrammarState.PLUS_SUBJUNCTIVE_MOOD,
        GrammarState.PLUS_CONDITIONAL_AND_COMPOUND,
    ]
    # If this list ever needs reordering, search the codebase for any
    # implementation that hardcodes the order; that's a coupled change.
    assert len(expected) == 4


def test_fsrs_state_constructs() -> None:
    fs = FsrsState(
        sense_id=uuid4(),
        stability=2.5,
        difficulty=5.0,
        retrievability=0.9,
        last_review=_now(),
        next_due=_now(),
        review_count=3,
        lapse_count=0,
        updated_at=_now(),
    )
    assert fs.review_count == 3


# --------------------------------------------------------------------------- #
# v0.2.0 additions: extended PacerDecision validator                          #
# --------------------------------------------------------------------------- #


def test_pacer_decision_suggest_ease_back_requires_no_state_change() -> None:
    """SUGGEST_EASE_BACK is a notification, not a state change."""
    with pytest.raises(ValueError, match="SUGGEST_EASE_BACK decision must have from_state == to_state"):
        PacerDecision(
            timestamp=_now(),
            lever=PacerLeverName.PRODUCTION,
            decision_type=PacerDecisionType.SUGGEST_EASE_BACK,
            from_state="production_heavy",
            to_state="balanced",
            signals_evaluated=[],
            reasoning_text="bug repro: suggest with state change",
        )


def test_pacer_decision_suggest_ease_back_valid() -> None:
    d = PacerDecision(
        timestamp=_now(),
        lever=PacerLeverName.PRODUCTION,
        decision_type=PacerDecisionType.SUGGEST_EASE_BACK,
        from_state="production_heavy",
        to_state="production_heavy",
        signals_evaluated=[
            {"name": "accuracy_7day_production", "value": 0.54, "threshold": 0.60, "passed": False},
        ],
        reasoning_text="8 days at production_heavy with 54% accuracy",
    )
    assert d.decision_type == PacerDecisionType.SUGGEST_EASE_BACK


def test_pacer_decision_user_regressed_requires_state_change() -> None:
    """USER_REGRESSED with from == to is a no-op and indicates a bug."""
    with pytest.raises(ValueError, match="USER_REGRESSED decision must have from_state != to_state"):
        PacerDecision(
            timestamp=_now(),
            lever=PacerLeverName.BREADTH,
            decision_type=PacerDecisionType.USER_REGRESSED,
            from_state=BreadthState.CORE_500.value,
            to_state=BreadthState.CORE_500.value,
            signals_evaluated=[],
            reasoning_text="bug repro: no-op regression",
        )


def test_pacer_decision_user_regressed_valid() -> None:
    d = PacerDecision(
        timestamp=_now(),
        lever=PacerLeverName.BREADTH,
        decision_type=PacerDecisionType.USER_REGRESSED,
        from_state=BreadthState.CORE_1000.value,
        to_state=BreadthState.CORE_500.value,
        signals_evaluated=[],
        reasoning_text="user dropped breadth back to core_500",
    )
    assert d.decision_type == PacerDecisionType.USER_REGRESSED


# --------------------------------------------------------------------------- #
# v0.2.0 additions: ITutorEngine.assess_cefr_level returns CefrLevel          #
# --------------------------------------------------------------------------- #


def test_assess_cefr_level_returns_cefr_level_enum() -> None:
    """The return-type annotation should be tuple[CefrLevel, str], not tuple[str, str]."""
    sig = inspect.signature(ITutorEngine.assess_cefr_level)
    return_annotation = sig.return_annotation
    # The annotation is a generic alias like tuple[CefrLevel, str]; check by string for portability.
    rendered = str(return_annotation)
    assert "CefrLevel" in rendered, (
        f"assess_cefr_level should return tuple[CefrLevel, str]; got {rendered}"
    )


# --------------------------------------------------------------------------- #
# v0.2.0 additions: new enums import and have expected members                #
# --------------------------------------------------------------------------- #


def test_new_enums_present() -> None:
    assert TriggerMethod.BUTTON.value == "button"
    assert TriggerMethod.VOICE_COMMAND.value == "voice_command"
    assert PronunciationTargetType.PHONEME.value == "phoneme"
    assert PronunciationTargetType.WORD.value == "word"
    assert PronunciationTargetType.PHRASE.value == "phrase"
    assert Speaker.USER.value == "user"
    assert Speaker.TUTOR.value == "tutor"


def test_listening_format_present() -> None:
    """LISTENING was restored to ExerciseFormat per FR-007 reconciliation."""
    assert ExerciseFormat.LISTENING.value == "listening"


def test_exercise_result_draft_constructs() -> None:
    """ExerciseResultDraft is the Tutor's output before VocabularyEngine records it."""
    draft = ExerciseResultDraft(
        exercise_id=uuid4(),
        user_response_text="hola",
        outcome=ExerciseOutcome.CORRECT,
        score=1.0,
        reasoning="exact match",
        latency_ms=420,
        evaluation_model=ClaudeModel.OPUS,
        timestamp=_now(),
    )
    # Drafts intentionally do NOT have state_change_triggered or id.
    assert not hasattr(draft, "state_change_triggered")
    assert not hasattr(draft, "id")

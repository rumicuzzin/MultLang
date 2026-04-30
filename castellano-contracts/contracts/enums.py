"""
Enumerations used across the Castellano system.

DESIGN INVARIANT: All state values used anywhere in the codebase appear here.
If you find yourself defining a Literal[...] or string constant for a state,
stop and add it here instead. This is the single source of truth.
"""

from enum import Enum


class SemanticState(str, Enum):
    """
    State of a word-sense in the semantic vocabulary tracking system.

    Lifecycle: UNTESTED -> LEARNING -> CANDIDATE -> CONFIRMED
    Decay: CONFIRMED can drop to LAPSED, which re-enters LEARNING.

    Transitions are gated by the validation rules in spec §4.4 / §5 (FR-003 to FR-005).
    Spec reference: §4.4 word-sense state machine, FR-002 through FR-006.
    """

    UNTESTED = "untested"        # Just added, no exposure yet
    LEARNING = "learning"        # Has had ≥1 exposure, working toward CANDIDATE
    CANDIDATE = "candidate"      # Met LEARNING -> CANDIDATE bar; awaiting weekly review
    CONFIRMED = "confirmed"      # Counts toward vocabulary count
    LAPSED = "lapsed"            # Recently CONFIRMED but failed maintenance


class PronunciationCoverageState(str, Enum):
    """
    State of a phoneme or word in pronunciation coverage tracking.

    DELIBERATELY SIMPLER than SemanticState. Pronunciation is a motor skill;
    you can do it or you can't. No partial-credit intermediate state.

    Transition rules (FR-034):
      uncovered -> covered: ≥2 correct attempts in different sessions
      covered -> uncovered: ≥3 consecutive failures in subsequent sessions
    """

    UNCOVERED = "uncovered"
    COVERED = "covered"


class SessionMode(str, Enum):
    """
    Top-level session types the user can start.

    Spec reference: §4.1 #3, §4.3 (Journeys 1-4), FR-040.

    The Pacer operates ACROSS modes; signals from any mode contribute to lever
    advancement decisions. Modes are not isolated.
    """

    VOCABULARY = "vocabulary"      # Single-word drill
    SENTENCES = "sentences"        # Sentence-level work
    SPEAKING = "speaking"          # Pronunciation focus
    CONVERSATION = "conversation"  # Open dialogue with on-ramp
    WEEKLY_REVIEW = "weekly_review"  # Scheduled assessment, not user-initiated
    INSPECTION = "inspection"        # Read-only browsing; no exercise generation


class ExerciseFormat(str, Enum):
    """
    Available exercise formats. Different modes draw from different subsets.

    Spec reference: FR-007.

    Mode -> format affinity:
      VOCABULARY mode: TRANSLATE_EN_ES, TRANSLATE_ES_EN, DEFINITION_MATCH,
                       SENSE_DISAMBIGUATION, LISTENING (single-word audio)
      SENTENCES mode:  CLOZE, FULL_TRANSLATE, ERROR_CORRECTION, PRODUCTION,
                       LISTENING (sentence-level audio)
      SPEAKING mode:   READ_ALOUD, REPEAT_AFTER (no semantic evaluation)
      CONVERSATION:    no formal exercise; uses ConversationTurn
    """

    TRANSLATE_EN_ES = "translate_en_es"      # Vocabulary mode
    TRANSLATE_ES_EN = "translate_es_en"      # Vocabulary mode
    DEFINITION_MATCH = "definition_match"    # Vocabulary mode
    SENSE_DISAMBIGUATION = "sense_disambiguation"  # Vocabulary or Sentences
    LISTENING = "listening"                  # Vocabulary (word) or Sentences (sentence)
    CLOZE = "cloze"                          # Sentences mode
    FULL_TRANSLATE = "full_translate"        # Sentences mode
    ERROR_CORRECTION = "error_correction"    # Sentences mode
    PRODUCTION = "production"                # Sentences mode (compose sentence)
    READ_ALOUD = "read_aloud"                # Speaking mode
    REPEAT_AFTER = "repeat_after"            # Speaking mode


class ExerciseOutcome(str, Enum):
    """
    Result of evaluating a user response to an exercise.

    Spec reference: FR-009.

    Used by Vocabulary and Sentences modes. Speaking mode uses
    PronunciationOutcome instead. Conversation mode uses
    ConversationComprehension.
    """

    CORRECT = "correct"
    PARTIAL = "partial"        # Right idea, minor errors (gender, accent, etc.)
    INCORRECT = "incorrect"


class PronunciationOutcome(str, Enum):
    """
    Result of a pronunciation attempt, per the binary model in §4.7.

    The PronunciationScorer interface returns a boolean; this enum makes the
    boolean explicit and adds a diagnostic-only NOT_DETECTED state for cases
    where the scorer couldn't process the audio (mic failure, silence, etc.).
    """

    CORRECT = "correct"
    INCORRECT = "incorrect"
    NOT_DETECTED = "not_detected"  # Scorer couldn't process; not counted either way


class ConversationComprehension(str, Enum):
    """
    Claude's evaluation of how the user handled a stretch word in conversation.

    Spec reference: §4.6, FR-036, FR-037.

    Drives different downstream actions:
      HANDLED_WELL    -> word fast-tracks to LEARNING with one credit
      HANDLED_NEUTRAL -> word enters UNTESTED (normal track)
      STRUGGLED       -> word enters UNTESTED + priority_drill_next_session flag
    """

    HANDLED_WELL = "handled_well"
    HANDLED_NEUTRAL = "handled_neutral"
    STRUGGLED = "struggled"


class PacerLeverName(str, Enum):
    """
    The four difficulty levers the Pacer controls.

    Spec reference: §4.5, FR-019.

    These are independent. Each has its own state, cooldown, and advancement
    signals. They MUST NOT be conflated into a single "difficulty" axis.
    """

    BREADTH = "breadth"
    DEPTH = "depth"
    GRAMMAR = "grammar"
    PRODUCTION = "production"


class BreadthState(str, Enum):
    """States of the Breadth lever. Per §4.5."""

    CORE_500 = "core_500"
    CORE_1000 = "core_1000"
    EXTENDED_1500 = "extended_1500"
    EXTENDED_2000 = "extended_2000"


class DepthState(str, Enum):
    """States of the Depth lever. Per §4.5."""

    PRIMARY_ONLY = "primary_only"
    COMMON_SECONDARY = "common_secondary"
    ALL_DOCUMENTED = "all_documented"


class GrammarState(str, Enum):
    """States of the Grammar lever. Per §4.5."""

    PRESENT_ONLY = "present_only"
    PLUS_PAST_TENSES = "plus_past_tenses"
    PLUS_SUBJUNCTIVE_MOOD = "plus_subjunctive_mood"
    PLUS_CONDITIONAL_AND_COMPOUND = "plus_conditional_and_compound"


class ProductionState(str, Enum):
    """States of the Production lever. Per §4.5."""

    RECOGNITION_HEAVY = "recognition_heavy"  # 70/30 favoring recognition
    BALANCED = "balanced"                    # 50/50
    PRODUCTION_HEAVY = "production_heavy"    # 30/70 favoring production


class PacerDecisionType(str, Enum):
    """
    What kind of decision the Pacer made on a given evaluation pass.

    Spec reference: FR-027.

    HOLD is logged just like ADVANCE, so the decision log shows why advancement
    DIDN'T happen. This is essential for debugging "why hasn't my Pacer
    advanced" questions weeks into use.
    """

    ADVANCE = "advance"
    HOLD = "hold"
    SUGGEST_EASE_BACK = "suggest_ease_back"
    USER_REGRESSED = "user_regressed"


class GrammaticalConstruction(str, Enum):
    """
    Grammar features extracted from user responses by Claude during evaluation.

    Spec reference: FR-023 (used by Pacer Grammar lever to detect unprompted use).

    This list is for A0-A1; will need extending for A2+. Each enum value should
    correspond to a construction the Tutor's evaluation prompt knows how to
    detect.
    """

    PRESENT_INDICATIVE = "present_indicative"
    PRETERITE = "preterite"
    IMPERFECT = "imperfect"
    PRESENT_PERFECT = "present_perfect"  # he hablado, has comido
    SUBJUNCTIVE_PRESENT = "subjunctive_present"
    CONDITIONAL = "conditional"
    IMPERATIVE = "imperative"
    SER_VS_ESTAR_CORRECT = "ser_vs_estar_correct"
    POR_VS_PARA_CORRECT = "por_vs_para_correct"
    GENDER_AGREEMENT = "gender_agreement"
    NUMBER_AGREEMENT = "number_agreement"
    REFLEXIVE_PRONOUN = "reflexive_pronoun"
    DIRECT_OBJECT_PRONOUN = "direct_object_pronoun"
    INDIRECT_OBJECT_PRONOUN = "indirect_object_pronoun"


class PartOfSpeech(str, Enum):
    """Part of speech tags used in the lexicon."""

    NOUN = "noun"
    VERB = "verb"
    ADJECTIVE = "adjective"
    ADVERB = "adverb"
    PRONOUN = "pronoun"
    PREPOSITION = "preposition"
    CONJUNCTION = "conjunction"
    DETERMINER = "determiner"
    INTERJECTION = "interjection"
    NUMERAL = "numeral"


class Gender(str, Enum):
    """Grammatical gender for Spanish nouns and adjectives."""

    MASCULINE = "masculine"
    FEMININE = "feminine"
    BOTH = "both"  # e.g., "estudiante" can be either
    NEUTER = "neuter"  # rare; "lo" constructions
    NA = "not_applicable"  # for parts of speech without gender


class CefrLevel(str, Enum):
    """
    CEFR level designations.

    A0 is non-standard but used for pre-A1 absolute beginners. The system covers
    A0-A1 in V1 with architecture for A2-B1.
    """

    A0 = "a0"
    A1 = "a1"
    A2 = "a2"
    B1 = "b1"
    B2 = "b2"
    C1 = "c1"
    C2 = "c2"


class ClaudeModel(str, Enum):
    """
    Claude models used. Routing decisions per §8.6.

    OPUS for: response evaluation, weekly review assessment, CEFR level
    estimation, conversational on-ramp comprehension, grammar extraction.

    SONNET for: exercise generation, conversational tutor turns, content seed
    structuring.

    The string values must match the actual API model strings.
    """

    OPUS = "claude-opus-4-7"
    SONNET = "claude-sonnet-4-6"
    HAIKU = "claude-haiku-4-5-20251001"  # Reserved; not used in V1


class ScorerName(str, Enum):
    """
    Identifiers for installed PronunciationScorer implementations.

    V1 ships with WHISPER_HEURISTIC. AZURE_PRONUNCIATION slots in via config
    when ready. The string values are stored on PronunciationAttempt records
    so historical attempts know which scorer produced them.
    """

    WHISPER_HEURISTIC = "whisper_heuristic"
    AZURE_PRONUNCIATION = "azure_pronunciation"


class TriggerMethod(str, Enum):
    """
    How an "Explain in English" invocation was triggered.

    Spec reference: FR-042, FR-043.
    """

    BUTTON = "button"
    VOICE_COMMAND = "voice_command"


class PronunciationTargetType(str, Enum):
    """
    What the user was attempting to pronounce.

    Spec reference: §4.7, §6.2 PronunciationAttempt.
    """

    PHONEME = "phoneme"
    WORD = "word"
    PHRASE = "phrase"


class Speaker(str, Enum):
    """
    Speaker identifier on a ConversationTurn.

    Spec reference: §6.2 ConversationTurn.
    """

    USER = "user"
    TUTOR = "tutor"

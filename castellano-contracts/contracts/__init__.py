"""
Castellano contracts package.

This package defines the integration boundaries of the Castellano language
tutor. Every backend module conforms to interfaces defined here. Every API
request and response uses models defined here. Every persisted entity has a
Pydantic model defined here.

Changes to this package are BREAKING CHANGES and require updating every
caller and re-running the contract test suite.

Spec reference: castellano-spec-v0.4.md sections 6 (Data Model), 8
(Architecture), 9 (Interfaces).
"""

from contracts.enums import (  # noqa: F401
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

from contracts.entities import (  # noqa: F401
    ConversationOnRamp,
    ConversationTurn,
    EnglishExplanation,
    Exercise,
    ExerciseResult,
    ExerciseResultDraft,
    FsrsState,
    PacerDecision,
    PacerLever,
    PacerSignalSample,
    Phoneme,
    PhonemeCoverage,
    PriorityDrillFlag,
    PronunciationAttempt,
    Sense,
    Session,
    StateTransition,
    ThematicDomain,
    Word,
    WordPronunciationCoverage,
)

from contracts.modules import (  # noqa: F401
    IPacer,
    IPronunciationEngine,
    IPronunciationScorer,
    ISpeechEngine,
    ITutorEngine,
    IVocabularyEngine,
)

from contracts.api import (  # noqa: F401
    AddWordRequest,
    CandidateSense,
    ConversationTurnRequest,
    ConversationTurnResponse,
    DismissSuggestionRequest,
    EndSessionRequest,
    ErrorResponse,
    ExercisePayload,
    ExplainRequest,
    OnRampNotification,
    PacerDecisionsResponse,
    PacerDecisionListItem,
    PacerDecisionSummary,
    PacerLeverStatus,
    PacerRegressionRequest,
    PacerSignalProgress,
    PacerStatusResponse,
    PacerSuggestion,
    ProgressResponse,
    PronunciationCoverageNotification,
    PronunciationCoverageResponse,
    RespondToExerciseRequest,
    RespondToExerciseResponse,
    ScorePronunciationRequest,
    ScorePronunciationResponse,
    SenseDetail,
    SessionSummary,
    SpeakingPrompt,
    StartSessionRequest,
    StartSessionResponse,
    StateChangeNotification,
    VocabularyListItem,
    VocabularyListResponse,
    WeeklyReviewStartResponse,
    WordDetailResponse,
)

__version__ = "0.2.0"

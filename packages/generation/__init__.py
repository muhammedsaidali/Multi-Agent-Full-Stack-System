"""Evidence-bound answer synthesis and deterministic citation validation."""

from packages.generation.contracts import (
    CitedClaim,
    GroundedAnswerDecision,
    GroundedAnswerDraft,
    GroundedPrompt,
    SourceConflict,
    VerifiedCitation,
    VerifiedGroundedAnswer,
)
from packages.generation.prompting import GroundedPromptError, build_grounded_prompt
from packages.generation.validation import (
    CitationScopeError,
    CitationValidationError,
    InvalidCitationError,
    validate_grounded_answer,
)

__all__ = [
    "CitationScopeError",
    "CitationValidationError",
    "CitedClaim",
    "GroundedAnswerDecision",
    "GroundedAnswerDraft",
    "GroundedPrompt",
    "GroundedPromptError",
    "InvalidCitationError",
    "SourceConflict",
    "VerifiedCitation",
    "VerifiedGroundedAnswer",
    "build_grounded_prompt",
    "validate_grounded_answer",
]

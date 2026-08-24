"""Evidence-bound answer synthesis and deterministic citation validation."""

from packages.generation.contracts import (
    CitedClaim,
    GroundedAnswerDraft,
    GroundedPrompt,
    SourceConflict,
)
from packages.generation.prompting import GroundedPromptError, build_grounded_prompt

__all__ = [
    "CitedClaim",
    "GroundedAnswerDraft",
    "GroundedPrompt",
    "GroundedPromptError",
    "SourceConflict",
    "build_grounded_prompt",
]

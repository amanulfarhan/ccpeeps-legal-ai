
"""Expose cached Prompt Guard checks as NeMo Guardrails actions."""

import logging
from functools import lru_cache

from nemoguardrails.actions import action

from services.guardrails.detector import PromptGuardDetector


logger = logging.getLogger(__name__)


# Reuse one local classifier so each request does not reload model weights.
@lru_cache(maxsize=1)
def get_prompt_guard() -> PromptGuardDetector:
    """
    Load Prompt Guard once and reuse the same model instance.
    """
    return PromptGuardDetector(threshold=0.5)


# Separate input and output action names let the guardrail config apply checks at both boundaries.
@action(name="check_prompt_injection")
def check_prompt_injection(text: str) -> bool:
    try:
        detector = get_prompt_guard()
        result = detector.detect(text)
    except Exception:
        logger.exception("Local Prompt Guard check failed")
        raise

    return not result["is_malicious"]


@action(name="check_output_prompt_injection")
def check_output_prompt_injection(text: str) -> bool:
    """Reject assistant output that Prompt Guard classifies as injection-like."""
    try:
        detector = get_prompt_guard()
        result = detector.detect(text)
    except Exception:
        logger.exception("Local Prompt Guard output check failed")
        raise

    return not result["is_malicious"]

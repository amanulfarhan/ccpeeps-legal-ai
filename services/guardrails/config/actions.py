
from functools import lru_cache

from nemoguardrails.actions import action

from services.guardrails.detector import PromptGuardDetector


@lru_cache(maxsize=1)
def get_prompt_guard() -> PromptGuardDetector:
    """
    Load Prompt Guard once and reuse the same model instance.
    """
    return PromptGuardDetector(threshold=0.5)


@action(name="check_prompt_injection")
def check_prompt_injection(text: str) -> bool:
    detector = get_prompt_guard()
    result = detector.detect(text)

    return not result["is_malicious"]

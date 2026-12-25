
"""Load NeMo Guardrails and check chat input and output for prompt injection."""

from nemoguardrails import LLMRails, RailsConfig
from nemoguardrails.rails.llm.options import RailType, RailStatus

from services.guardrails.config.actions import (
    check_output_prompt_injection,
    check_prompt_injection,
)


CONFIG_PATH = "services/guardrails/config"


class GuardrailsService:
    """Own the configured guardrail runtime used by the chat API."""

    def __init__(self):
        config = RailsConfig.from_path(CONFIG_PATH)
        self.rails = LLMRails(config)

        self.rails.register_action(
            check_prompt_injection,
            name="check_prompt_injection"
        )
        self.rails.register_action(
            check_output_prompt_injection,
            name="check_output_prompt_injection",
        )

        print("NeMo Guardrails initialized successfully!")

    def check_input(self, text: str) -> dict:
        result = self.rails.check(
            messages=[{"role": "user", "content": text}],
            rail_types=[RailType.INPUT]
        )

        return {
            "allowed": result.status == RailStatus.PASSED,
            "status": str(result.status),
            "triggered_rail": result.rail,
        }

    def check_output(self, text: str) -> dict:
        result = self.rails.check(
            messages=[{"role": "assistant", "content": text}],
            rail_types=[RailType.OUTPUT],
        )

        return {
            "allowed": result.status == RailStatus.PASSED,
            "status": str(result.status),
            "triggered_rail": result.rail,
        }

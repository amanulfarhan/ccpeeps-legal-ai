"""Structural and source-label checks for the final LegalQAPipeline response."""

from __future__ import annotations

from typing import Any

from services.agent.orchestrator import valid_citation_labels


def validate_final_answer(result: Any) -> dict[str, Any]:
    """Validate response shape and ensure cited S-labels exist in sources.

    This deliberately does not claim to verify legal grounding or language
    quality; those require separately specified policy and validation.
    """
    if not isinstance(result, dict):
        raise ValueError("LegalQAPipeline returned an invalid response structure.")
    answer = result.get("answer")
    sources = result.get("sources")
    if not isinstance(answer, str) or not answer.strip():
        raise ValueError("LegalQAPipeline returned an empty answer.")
    if not isinstance(sources, list) or any(not isinstance(source, dict) for source in sources):
        raise ValueError("LegalQAPipeline returned invalid source metadata.")

    allowed_labels = {f"S{index}" for index in range(1, len(sources) + 1)}
    invalid_labels = valid_citation_labels(answer) - allowed_labels
    if invalid_labels:
        labels = ", ".join(sorted(invalid_labels))
        raise ValueError(f"Answer cites unavailable source labels: {labels}.")

    return {"answer": answer.strip(), "sources": sources}

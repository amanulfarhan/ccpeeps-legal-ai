# Legal agent

This module coordinates legal question handling between the FastAPI service,
retrieval, and answer generation.

- `orchestrator.py` routes user requests to the supported tools and combines
  their results.
- `prompts.py` contains the system and tool instructions.
- `validation.py` checks the shape and grounding of tool outputs.

The API entry point is `services/main.py`. Keep legal answers tied to retrieved
evidence and preserve the existing insufficient-evidence behavior when changing
the orchestration or prompts.

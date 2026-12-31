# Guardrails

This module checks incoming requests and generated responses for prompt
injection and other disallowed content.

- `guardrails_service.py` exposes the request-scoped service used by FastAPI.
- `detector.py` contains detector integration and classification helpers.
- `config/` stores NeMo Guardrails configuration, rails, and custom actions.
- `tests/` contains guardrail-specific checks.

The runtime is initialized by `services/main.py`. Model downloads may require
the backend-only `HF_TOKEN`; review model access and resource use before cloud
deployment.

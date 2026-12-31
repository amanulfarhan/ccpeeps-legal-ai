# Guardrail tests

This directory contains checks for input/output rails, jailbreak detection,
and NeMo Guardrails behavior. Run from the repository root with:

```powershell
python -m pytest services/guardrails/tests -q
```

Some cases may depend on the locally installed guardrail runtime and model
assets. These checks are separate from the legal retrieval tests in
`services/rag/test/`.

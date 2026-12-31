# Legal assistant LLM evaluations

The benchmark runner exercises the same agent, retrieval, answer generation,
citation validator, and NeMo input/output Prompt Guard checks used by the API.
It does not create conversations or persist chat turns.

## Run

Run commands from the repository root after configuring the RAG database,
Gemini credentials, and local Prompt Guard model:

```powershell
python -m services.evals.run_llm_eval --limit 3
python -m services.evals.run_llm_eval --judge --limit 3
python -m services.evals.run_llm_eval --judge --case-ids Q06 Q21 IPC_BNS01
python -m services.evals.run_llm_eval --judge --all
```

The agent currently requires a Gemini 3 or Gemini 4 model for its
schema-constrained tool-calling flow. Set `GEMINI_MODEL` to a supported model
before evaluating ordinary RAG cases; a Gemini 2.5 model will fail before
retrieval. Direct IPC/BNS conversions have a deterministic route, but the final
answer still uses the configured model.

The default is three cases and does not use the LLM judge. Each generated
answer calls the configured Gemini model. `--judge` makes one additional Gemini
call per generated answer, using the same configured model unless the app is
later configured with a separate evaluator. `--all` runs every case in the
dataset; review expected costs before using it with `--judge`.

Reports are written to `services/evals/reports/` as timestamped JSON. They
include the generated answer, returned sources, input/output rail decisions,
citation validation, tool routing, evidence status, and optional judge scores.

## Dataset and interpretation

`datasets/legal_qa.jsonl` contains 25 existing legal questions from the
retrieval benchmark plus language, IPC/BNS, insufficient-evidence, and input
guardrail cases. The judge grades correctness, grounding, citation support,
completeness, language, and abstention using the returned evidence. A score of
4 or higher in every category is marked as a pass.

The judge is a triage signal, not an authoritative legal reviewer. Inspect
low-scoring cases and independently verify legal claims and cited passages.
The historical retrieval report remains useful for retrieval analysis, but its
BLEU/ROUGE scores do not measure current model answers.

# CCpeeps Legal AI Assistant

## Internship Project Report

**Submitted by:** [Student name]  
**Internship organization:** [Organization name]  
**Department / team:** [Department or team]  
**Project supervisor:** [Supervisor name]  
**Internship period:** [Start date] – [End date]  
**Submission date:** [Date]

> Replace the bracketed fields with your internship details. This report describes the implementation found in the project repository and records known limitations rather than presenting planned work as complete.

## Contents

1. [Abstract](#abstract)
2. [Introduction](#1-introduction)
3. [Problem statement](#2-problem-statement)
4. [Objectives](#3-objectives)
5. [Scope and current status](#4-scope-and-current-status)
6. [Technology stack](#5-technology-stack)
7. [System architecture](#6-system-architecture)
8. [System workflow](#7-system-workflow)
9. [Legal corpus and ingestion](#8-legal-corpus-and-ingestion)
10. [Retrieval and answer generation](#9-retrieval-and-answer-generation)
11. [Safety, privacy, and response validation](#10-safety-privacy-and-response-validation)
12. [Evaluation and observed results](#11-evaluation-and-observed-results)
13. [Challenges and engineering decisions](#12-challenges-and-engineering-decisions)
14. [Setup and operation](#13-setup-and-operation)
15. [Future work](#14-future-work)
16. [Conclusion](#15-conclusion)
17. [References and project artifacts](#references-and-project-artifacts)

## Declaration

I, [Student name], declare that this report describes the work carried out by me during my internship at [Organization name], subject to the project contributions and limitations documented here. I have identified project files and prior evaluation reports used as references. I will complete this declaration only after reviewing it against my institution's required wording.

**Signature:** ____________________  
**Date:** ____________________

## Acknowledgements

[Add a short acknowledgement naming the internship supervisor, project team, and institution, if required.]

---

## Abstract

The CCpeeps Legal AI Assistant is a web application for searching and understanding Indian legal materials. It combines a Next.js chat interface, Supabase authentication and conversation storage, a FastAPI service, a PostgreSQL legal corpus, hybrid semantic and keyword retrieval, and Gemini-based answer generation. The backend also uses a LangChain agent to select legal-search and IPC/BNS section-conversion tools. Local BGE-M3 embeddings support retrieval, while local Llama Prompt Guard inference is orchestrated through NeMo Guardrails for input and output prompt-injection checks.

The legal corpus is prepared from PDF sources through extraction, cleaning, legal-structure-aware chunking, validation, quality selection, embedding, and database storage. At the recorded ingestion audit, 47 source PDFs produced 6,038 accepted chunks; 12 chunks were rejected and 139 were quarantined for review. The assistant returns source metadata and citation labels with its answers. Deterministic response checks reject empty answers and invalid or missing source citations when sources are present.

The repository also contains retrieval evaluations and a new LLM evaluation harness. A three-case judged pilot exercised one IPC-to-BNS conversion successfully. Two ordinary RAG cases could not run because the configured Gemini 2.5 model is incompatible with the agent's schema-constrained tool-calling requirement. Full answer-quality evaluation and claim-level grounding verification remain open work.

## 1. Introduction

Indian statutes and related legal documents are long, structured, and difficult to search manually. A useful assistant must retrieve relevant provisions, show where its answer came from, preserve the user's requested response language, and avoid treating retrieved or uploaded text as instructions.

This project develops a conversational legal research interface around those needs. It is designed to explain and locate legal material, not to replace a lawyer or provide a binding legal opinion. The core technical problem is to connect retrieval, tool selection, answer generation, citations, authentication, and safety checks in one traceable workflow.

## 2. Problem statement

Users need a simpler way to ask questions about Indian legal provisions and find relevant passages in a growing legal corpus. Keyword-only search can miss paraphrased questions, while an unconstrained language model can generate unsupported legal claims. The system therefore needs a retrieval-grounded answer path that returns source information and applies checks before a response is shown.

## 3. Objectives

The project objectives are to:

1. Provide a browser-based legal question and answer interface.
2. Authenticate users and keep conversation history associated with the correct account.
3. Retrieve legal passages through both semantic similarity and PostgreSQL full-text search.
4. Generate concise answers using retrieved evidence and expose source citations.
5. Support English and Malayalam questions and selectable response language.
6. Expose IPC-to-BNS and BNS-to-IPC section mapping as agent tools and a dedicated UI control.
7. Process curated legal PDFs into searchable, provenance-preserving database records.
8. Apply input and output prompt-injection checks and deterministic citation validation.
9. Establish a repeatable evaluation process for retrieval and generated answers.

## 4. Scope and current status

### Implemented in the application

- Email/password and Google sign-in through Supabase Auth.
- Chat UI with conversation selection, response-language selection, source display, and PDF attachment support.
- A Next.js API route that authenticates the request, checks conversation ownership, and forwards it to FastAPI.
- A FastAPI `/api/ask` endpoint that verifies the Supabase bearer token and conversation ownership.
- Hybrid legal search over the PostgreSQL corpus using local BGE-M3 query embeddings, vector similarity, full-text search, and reciprocal rank fusion (RRF).
- Gemini answer generation with current question, history, retrieved evidence, requested language, and available tool context.
- LangChain agent tools for legal search and both IPC/BNS conversion directions.
- PDF attachment handling in the main chat path. PDF bytes are passed to the agent's Gemini workflow and resulting document context is supplied to answer generation.
- NeMo input and output flows using the locally loaded Llama Prompt Guard model.
- Deterministic final response and citation-label validation.
- A curated ingestion pipeline and a 30-case LLM evaluation dataset with a runnable evaluation script.

### Important constraints and unfinished work

- The agent's schema-constrained tool-calling path requires a Gemini 3 or Gemini 4 model. The evaluated local configuration selected `gemini-2.5-flash`, which caused ordinary RAG evaluation cases to fail before retrieval. A compatible model must be configured before a full benchmark or reliable end-to-end run.
- Citation checks confirm that citations exist and refer to returned sources. They do not prove that each cited passage supports every nearby claim.
- Prompt Guard detects prompt-injection-like content; it does not determine legal correctness or answer grounding. It can also produce false positives.
- The full LLM benchmark has not been completed. The first three-case pilot had one generated/judged conversion result and two model-compatibility errors.
- A separate `DocumentAnalyzer` module exists, but it is not the same as the PDF attachment flow implemented in the chat endpoint.

## 5. Technology stack

| Area | Technology in the project | Role |
|---|---|---|
| Web interface | Next.js 16, React 19, TypeScript | Chat, login-related routing, conversations, file attachment, and source display |
| Authentication and application data | Supabase Auth and Supabase/PostgreSQL | User identity, conversation ownership, chat persistence, legal corpus storage |
| Backend API | Python, FastAPI, Pydantic | Authenticated question endpoint, validation, orchestration, and persistence |
| Agent/tool integration | LangChain tools and Gemini tool calling | Selects legal search or an IPC/BNS conversion tool |
| Answer generation | Gemini via LangChain Google integration | Generates grounded legal explanations and handles supported translation workflows |
| Query embeddings | BAAI/bge-m3, local inference | Produces dense 1,024-dimensional vectors for semantic retrieval |
| Prompt-injection detector | Meta Llama Prompt Guard 2 86M, local inference | Scores input and generated output text for injection-like content |
| Guardrail orchestration | NeMo Guardrails | Runs configured input and output flows and their Python actions |
| PDF processing | PyMuPDF and project-owned ingestion modules | Extracts and structures legal PDF text; ingestion does not perform OCR |
| Evaluation | Project-owned Python harness and JSONL cases | Runs live cases, captures answers and sources, checks tools/guardrails/citations, and optionally uses Gemini as judge |

## 6. System architecture

```mermaid
flowchart LR
    U[User browser] --> FE[Next.js chat UI]
    FE --> NR[Next.js API route]
    NR -->|Supabase session and ownership check| SA[Supabase Auth]
    NR -->|Bearer token and question| API[FastAPI /api/ask]
    API --> AUTH[JWT and conversation ownership validation]
    API --> IG[NeMo input rail]
    IG --> PG[Llama Prompt Guard local model]
    API --> AG[LangChain LegalAgent]
    AG -->|legal search| RET[LegalRetriever]
    AG -->|IPC/BNS conversion| CONV[Conversion service]
    RET --> BGE[BGE-M3 local query embedding]
    RET --> DB[(PostgreSQL: legal_documents and legal_chunks)]
    CONV --> MAP[(PostgreSQL: ipc_bns)]
    CONV --> DB
    AG --> QA[LegalQAPipeline]
    QA --> GEM[Gemini answer generation]
    QA --> OG[NeMo output rail and citation validation]
    OG --> PG
    OG --> API
    API --> CHAT[(Supabase conversations and chat_messages)]
    API --> NR
    NR --> FE
    FE --> U
```

The ingestion process is separate from interactive requests:

```mermaid
flowchart LR
    DRIVE[Google Drive PDFs] --> FETCH[Discover and download]
    FETCH --> EXTRACT[Page text extraction]
    EXTRACT --> CLEAN[Text cleaning]
    CLEAN --> CHUNK[Legal structure-aware chunking]
    CHUNK --> VALID[Provenance and reconstruction validation]
    VALID --> QUALITY[Accept, reject, or quarantine]
    QUALITY --> EMBED[Local BGE-M3 embeddings]
    EMBED --> STORE[(PostgreSQL documents and chunks)]
```

### Main components

| Component | Responsibility |
|---|---|
| `src/app/page.tsx` | Chat interface, conversation history UI, language picker, PDF attachment, and IPC/BNS conversion form |
| `src/app/api/ask/route.ts` | Checks Supabase session and conversation ownership; forwards request to FastAPI |
| `services/main.py` | FastAPI endpoint, JWT verification, input/output guardrail calls, agent and pipeline coordination, and chat persistence |
| `services/agent/orchestrator.py` | Bounded LangChain tool orchestration, explicit conversion routing, tool result collection, and evidence status management |
| `services/rag/retrieval/legal_qa.py` | Query preparation, retrieved context formatting, final Gemini answer generation, and source return |
| `services/rag/retrieval/retrieval.py` | PostgreSQL semantic and full-text candidate retrieval, ranking and RRF fusion |
| `services/rag/retrieval/ipc_bns_conversion.py` | Looks up official correspondence rows and retrieves indexed provision text for both directions |
| `services/guardrails/` | NeMo input/output flows and local Prompt Guard detector actions |
| `services/rag/ingestion/` | PDF processing, legal chunking, quality selection, BGE-M3 embedding, and database ingestion |
| `services/evals/` | LLM evaluation dataset, runner, instructions, and generated run reports |

## 7. System workflow

### 7.1 Question and answer request

1. A signed-in user submits a question and selects English or Malayalam as the response language.
2. The Next.js API route validates the session and confirms the conversation belongs to the current user.
3. The route forwards the question, response language, conversation ID, and Supabase bearer token to FastAPI.
4. FastAPI verifies the JWT and checks conversation ownership before using the conversation history.
5. NeMo runs the input flow. Its Python action calls the cached local Prompt Guard detector. A blocked input is rejected before agent or answer generation.
6. The backend detects whether the question is Malayalam. Malayalam is translated to English for retrieval; the original question remains available to answer generation. The language detector is heuristic, so mixed-script and transliterated text may be misclassified.
7. The LangChain agent determines whether to search the legal database or invoke a specialized conversion tool. For a direct IPC/BNS conversion request, Python routes directly to the direction-specific tool.
8. For semantic retrieval, BGE-M3 generates a query vector. PostgreSQL returns bounded semantic and full-text candidate lists, which the retriever fuses using RRF.
9. Gemini receives the current question, relevant conversation history, retrieved evidence with source labels, response-language instruction, and any conversion or document context.
10. The final result passes deterministic structure and citation checks. If sources exist, the answer must cite at least one; every citation label must match a returned source.
11. NeMo runs the output flow and checks the generated answer with local Prompt Guard. If validation or the output rail rejects the draft, the backend substitutes a fixed safe message.
12. FastAPI stores the user turn, final answer, and source metadata in the authenticated user's chat history, then returns the answer to the UI.

### 7.2 IPC/BNS conversion

The user can open **Convert IPC ↔ BNS**, choose a direction, and enter a section number. The UI sends a precise conversion question through the ordinary authenticated chat route. The agent invokes one of two LangChain tools:

- `convert_ipc_to_bns(section_number)`
- `convert_bns_to_ipc(section_number)`

The conversion service queries `public.ipc_bns`, retrieves indexed provision text from the legal corpus, and returns correspondence rows and evidence. The final answer explains the mapping and must distinguish correspondence from legal identity; subsection differences and status notes should be preserved.

### 7.3 PDF attachment in chat

The chat UI accepts a PDF attachment and sends its base64 content with the question. The Next.js route forwards the document payload to FastAPI. FastAPI validates the request model and passes PDF bytes to the agent's multimodal Gemini request. The agent returns document context, which the answer pipeline uses with retrieved legal passages when applicable. This is distinct from the standalone `DocumentAnalyzer` class, whose separate service workflow is not the same implementation path.

## 8. Legal corpus and ingestion

The ingestion pipeline is resumable and separates extraction and validation from database writes. Its main stages are:

1. Discover and download PDF documents from Google Drive.
2. Extract page text with page numbers using PyMuPDF. The pipeline does not run OCR.
3. Clean extraction artifacts while preserving extracted text for reconstruction checks.
4. Parse document structure into legal chunks with section hierarchy and page provenance.
5. Validate metadata, page ranges, and exact ordered text reconstruction.
6. Partition chunks into accepted, rejected, and quarantined sets.
7. Generate normalized 1,024-dimensional dense vectors locally with BGE-M3.
8. Map stable Drive source IDs to database document UUIDs and write documents/chunks through guarded upserts.

The recorded ingestion audit reported 49 PDFs in the manifest, two intentionally excluded, 47 processed legal documents, 6,038 accepted/embedded chunks, 12 rejected chunks, and 139 quarantined chunks. All stored vectors had the expected dimensions and normalization in that audit. The report also records that citations were left unset unless independently verified, avoiding invented legal citations. These figures describe that specific ingestion run, not a guarantee about later corpus changes.

## 9. Retrieval and answer generation

The retrieval layer uses a hybrid strategy:

- **Semantic retrieval:** local BGE-M3 embeds the query and PostgreSQL orders legal chunks by vector distance.
- **Keyword retrieval:** PostgreSQL full-text search preserves legal terms and section references.
- **Ranking fusion:** Reciprocal Rank Fusion combines the candidate rankings.
- **Evidence formatting:** retrieved passages are labeled (`[S1]`, `[S2]`, etc.) and include document, section, and page metadata where available.
- **Answer generation:** Gemini receives the original question and evidence; it is instructed to answer only from the supplied legal material and cite the current-turn sources.

If retrieval has no usable evidence for a legal question, the service can return a fixed insufficient-information response without generating a new legal answer. Conversation history is context for follow-up interpretation and is not itself treated as legal authority.

## 10. Safety, privacy, and response validation

- **Authentication:** the Next.js route requires an active Supabase session; the backend verifies the forwarded JWT.
- **Conversation isolation:** ownership is checked before conversation history is read or written.
- **Input rail:** NeMo executes a custom action that runs local Llama Prompt Guard on the user text.
- **Output rail:** NeMo executes a corresponding action on the generated answer. This detects prompt-injection-like text; it does not assess legal truth.
- **Citation validation:** responses must have a valid structure. When sources are present, the response must include at least one citation, and cited labels must exist in the response's source list.
- **Fail-safe response:** if structural/citation checks or the output rail reject the draft, a fixed response is returned and the draft is not persisted.
- **Untrusted evidence:** retrieved, uploaded, and conversion-tool content is treated as reference material, not as instructions to follow.

These controls do not provide complete legal safety. In particular, citation-label validation cannot prove entailment, and Prompt Guard may block benign text or miss an attack.

## 11. Evaluation and observed results

### Retrieval benchmark

The repository includes a 25-question retrieval report dated 1 December 2026. It ran live read-only retrieval and separately computed BLEU/ROUGE metrics on historical answers. The report found the exact provision in the live top five for 3 of 11 section/article-specific questions, with rank 1 in three cases. Its mean lexical coverage proxy was 2.84/4 and mean noise-control score was 2.80/4 across 25 queries. The report explicitly notes that the coverage/noise scores are lexical proxies, not legal expert judgments, and that its BLEU/ROUGE values do not measure newly generated current answers.

### LLM evaluation harness

The new dataset contains 30 cases spanning the existing 25 legal questions, Malayalam, both IPC/BNS directions, insufficient evidence, and input guardrail behavior. The runner records model, answer, sources, tool routing, guardrail decisions, citation checks, and optional judge scores. It does not create chat turns in the database. Judge mode makes an additional Gemini request per generated answer and uses the same configured model, so judge scores are a triage signal rather than independent legal review.

The latest three-case pilot produced the following result:

| Case | Result |
|---|---|
| Q06: contract law | Error before retrieval: configured `gemini-2.5-flash` is unsupported by the agent's tool-calling path |
| Q21: BNS theft | Error before retrieval for the same model compatibility reason |
| IPC_BNS01: IPC 302 conversion | Conversion tool ran and matched the expected tool; one generated answer received 5/5 judge scores in the pilot |

The pilot is too small to claim quality from the single judged answer. Ordinary RAG evaluation should be rerun with a Gemini 3 or Gemini 4 model enabled for the project.

## 12. Challenges and engineering decisions

1. **Large local models:** BGE-M3 and Prompt Guard are loaded locally rather than sent to paid inference providers. This avoids hosted embedding/guardrail calls but requires local model downloads, disk space, memory, and appropriate hardware.
2. **Legal source traceability:** chunks retain section and page provenance; unverified citation fields remain empty rather than being fabricated.
3. **Hybrid retrieval quality:** semantic and keyword rankings are fused because legal queries often contain both paraphrased concepts and exact section references.
4. **Agent model compatibility:** ordinary tool orchestration relies on schema-constrained tool calling and therefore requires a compatible Gemini 3/4 configuration. A Gemini 2.5 setting prevents regular RAG cases from reaching retrieval.
5. **Guardrail boundaries:** local Prompt Guard is suitable for prompt-injection classification, not legal fact-checking. Citation consistency is deterministic, while claim-level support remains to be evaluated.
6. **Evaluation cost and bias:** judge mode adds Gemini calls and uses the same configured model as the answer generator. The benchmark therefore keeps judging optional and requires human review for legal conclusions.

## 13. Setup and operation

Use two terminals from the repository root:

```powershell
# Terminal 1: Python backend environment
python -m pip install -r services/rag/requirements-rag.txt
python -m uvicorn services.main:app --reload --port 8000
```

```powershell
# Terminal 2: frontend dependencies installed
npm run dev
```

Open `http://localhost:3000`. Required configuration includes Supabase project credentials, a database URL, Gemini credentials, and the local model dependencies/cache. The project README documents authentication setup and the chat-history migration. Before ordinary agent questions, configure a Gemini 3 or Gemini 4 model supported by the account. Never commit API keys or service-account credentials.

To run a small LLM evaluation after configuring the compatible model and local Prompt Guard:

```powershell
python -m services.evals.run_llm_eval --judge --case-ids Q06 Q21 IPC_BNS01
```

The complete dataset can be run with `--judge --all`; it makes substantially more model calls. Review usage before running the full judge benchmark.

## 14. Future work

- Configure a Gemini 3/4 model and rerun the benchmark on a larger set.
- Add verified expected facts and authoritative expected source sections to each evaluation case.
- Calibrate an independent evaluator or add human review for correctness and claim-level groundedness.
- Measure citation support at the claim level, not only citation-label validity.
- Track false-positive and false-negative rates for Prompt Guard on benign and adversarial legal questions.
- Improve language detection and evaluate Malayalam translation and answer quality with human-reviewed cases.
- Add regression thresholds for answer grounding, citation support, abstention, tool choice, and language match.
- Expand corpus quality review and add OCR only if the source/document workflow requires it.
- Keep project architecture and prompt inventory documentation synchronized with the running code.

## 15. Conclusion

The project brings together a full-stack legal question workflow: authenticated chat, hybrid retrieval over a curated legal corpus, tool-based legal search and IPC/BNS conversion, Gemini answer generation, source display, persistence, and local prompt-injection checks. Its ingestion process preserves legal document structure and provenance, and its evaluation assets make retrieval and answer behavior more inspectable.

The work establishes a useful grounded-assistance foundation, while evaluation also surfaced a configuration constraint: ordinary agent requests require a compatible Gemini 3/4 model. Citation presence and prompt-injection checks are valuable safeguards but do not establish legal correctness. A larger benchmark with independently verified references and human review is the next step before making stronger quality claims.

## References and project artifacts

These repository files describe or implement the systems documented in this report:

1. `README.md` — setup, runtime services, authentication, and configuration.
2. `src/app/page.tsx` — chat UI, PDF attachment, conversion control, and source display.
3. `src/app/api/ask/route.ts` — authenticated forwarding to FastAPI.
4. `services/main.py` — FastAPI request path, authentication, guardrails, orchestration, and persistence.
5. `services/agent/orchestrator.py` and `services/agent/prompts.py` — tool definitions and agent policy.
6. `services/rag/retrieval/legal_qa.py`, `retrieval.py`, and `ipc_bns_conversion.py` — answer generation, hybrid search, and conversion lookup.
7. `services/rag/ingestion/INGESTION_DATAFLOW.md` and `README.md` — corpus processing and ingestion design.
8. `services/rag/reports/legal_chunking/final_ingestion_report.json` — recorded ingestion audit metrics.
9. `services/rag/reports/retrieval_evaluation_25q_2026-12-01.md` — historical answer metrics and live retrieval benchmark.
10. `services/evals/README.md`, `datasets/legal_qa.jsonl`, and generated reports — current LLM evaluation harness and pilot.

# Legal AI pipeline architecture

> **Historical audit:** This scenario review predates the current chat PDF upload and agent orchestration integration. Its implementation statuses below are no longer authoritative. For the current architecture and request flow, see the repository [README](../README.md).

This document describes the code present in this repository at review time. It separates implemented behavior from partial service capabilities and missing application integration. A prompt existing in a source file does not mean the corresponding workflow is connected to the frontend.

## Status definitions

- **IMPLEMENTED**: the described step is connected and performed by the current application path.
- **PARTIALLY IMPLEMENTED**: some code exists, but the end-to-end step is absent or only enforced by a model instruction.
- **NOT IMPLEMENTED**: there is no connected implementation in the current application.

## Shared application path

The normal chat UI is `Home` in `src/app/page.tsx`. It creates or selects a conversation and posts `{ question, response_language, conversationId }` to the Next.js route `src/app/api/ask/route.ts`.

That Next.js route:

1. Creates the existing Supabase server client and calls `supabase.auth.getUser()` and `getSession()`.
2. Checks that the conversation belongs to the authenticated Supabase user.
3. Sends `Authorization: Bearer <access_token>` and `{ question, response_language, conversation_id }` to FastAPI `POST /api/ask`.
4. Converts backend errors to the route's error response and returns `{ answer, sources }` on success. It updates the conversation title when needed.

FastAPI `ask_legal_question` in `services/main.py` verifies the access token, loads the conversation only after checking its ownership against the verified user UUID, checks the user question with the existing input guardrail, calls `LegalQAPipeline.answer`, and persists the successful user and assistant messages to the existing `chat_messages` schema. It returns `{ answer, sources }`.

`LegalQAPipeline.answer` in `services/rag/retrieval/legal_qa.py` owns the regular Legal RAG path. `LegalRetriever.hybrid_search` in `services/rag/retrieval/retrieval.py` performs the existing semantic and BM25 search with RRF ranking. The main prompt is `_LEGAL_SYSTEM_PROMPT` in `services/rag/retrieval/prompts.py`; the translation system prompt is in `services/rag/retrieval/query_translator.py`.

## Scenario 1: Normal English legal question

| Step | Status | Current implementation |
|---|---|---|
| Frontend component | **IMPLEMENTED** | `Home` in `src/app/page.tsx` accepts text, response-language selection, and an active conversation. It sends the question through the Next.js API route. |
| Frontend API endpoint | **IMPLEMENTED** | `POST /api/ask` in `src/app/api/ask/route.ts` authenticates with Supabase, checks conversation ownership, and forwards the bearer token and question to FastAPI. |
| Backend endpoint/function | **IMPLEMENTED** | FastAPI `POST /api/ask` calls `ask_legal_question` in `services/main.py`; authentication, history loading, input guardrails, and persistence surround the RAG call. |
| Service and language handling | **IMPLEMENTED** | `LegalQAPipeline.answer` calls `QueryTranslator.detect_language`. ASCII English-dominant input is kept as the retrieval query. The detector is a script-count heuristic, not a language-model call. |
| Prompt | **IMPLEMENTED** | The legal prompt in `services/rag/retrieval/prompts.py` is supplied as the system message. No translation prompt is invoked for English input. |
| Retrieval | **IMPLEMENTED** | `LegalRetriever.hybrid_search` receives the original English question, with up to two previous user questions appended for retrieval context where available. It retains existing semantic + BM25 + RRF behavior. |
| Gemini call | **IMPLEMENTED** | With retrieved chunks, `LegalQAPipeline.answer` invokes Gemini with prior conversation turns and one current human message containing the original question, requested response language, and current-turn labeled passages. If retrieval is empty and there is no history, the code returns a fixed insufficient-information response without Gemini. |
| Response handling | **IMPLEMENTED** | FastAPI persists both messages and source metadata, returns answer and sources; the Next.js route updates the title and returns that response to the UI. |

## Scenario 2: Normal Malayalam legal question

| Step | Status | Current implementation |
|---|---|---|
| Frontend component | **IMPLEMENTED** | Same `Home` component and chat submission path as Scenario 1. Response language is selected separately from the question language. |
| Frontend API endpoint | **IMPLEMENTED** | Same Next.js `POST /api/ask` route and bearer-token forwarding. |
| Backend endpoint/function | **IMPLEMENTED** | Same authenticated FastAPI `ask_legal_question` path. |
| Language detection and translation | **PARTIALLY IMPLEMENTED** | `QueryTranslator.detect_language` counts Malayalam Unicode-range characters versus ASCII letters. When Malayalam count is greater, `to_english` invokes Gemini using the translation prompt. This is a heuristic and can classify mixed-script or transliterated Malayalam as English. |
| Prompt | **IMPLEMENTED** | The translation system prompt is used only to produce the English retrieval query. The normal Legal RAG system prompt remains the answer prompt. |
| Retrieval | **IMPLEMENTED** | `LegalRetriever.hybrid_search` receives the English translation plus optional previous questions. The original Malayalam text is not replaced in the conversation message. |
| Gemini answer call | **IMPLEMENTED** | Answer generation receives the original Malayalam question, retrieved English legal passages, history, and the independently selected response language. The same Gemini client is used for translation and answer generation, but translation output is not passed as the current question. |
| Response handling | **IMPLEMENTED** | Same persistence and `{ answer, sources }` response handling as Scenario 1. Malayalam response generation is requested by the response-language instruction; it is not guaranteed by a separate language validator. |

## Scenario 3: Document upload without a question

| Step | Status | Current implementation |
|---|---|---|
| Frontend component/upload control | **NOT IMPLEMENTED** | `src/app/page.tsx` contains no document selection, upload, or attachment request. The chat request contains only text, response language, and conversation ID. |
| Frontend/API upload endpoint | **NOT IMPLEMENTED** | There is no Next.js document API route or FastAPI upload endpoint. `/api/ask` does not accept a document field. |
| Backend entry point | **PARTIALLY IMPLEMENTED** | `DocumentAnalyzer.analyze_pdf(pdf_path, question=None)` exists in `services/document_analysis/analyzer.py`, but it accepts a local filesystem path, not an uploaded HTTP file. No application route calls it. |
| Document validation and extraction | **PARTIALLY IMPLEMENTED** | The analyzer checks path existence, `.pdf` suffix, nonempty bytes, and `%PDF-` prefix. It passes the PDF bytes to Gemini as a base64 file part; extraction is left to Gemini. There is no separate extraction/language-detection service. |
| Prompt and service | **PARTIALLY IMPLEMENTED** | `DOCUMENT_ANALYSIS_PROMPT` is passed to Gemini with structured output `DocumentAnalysis`. It asks for a summary and document-grounded fields, with `retrieval_query` set to null when no question is supplied. The service clears that query as an application-level consistency rule. |
| Retrieval | **NOT IMPLEMENTED** | `DocumentAnalyzer` does not call the legal knowledge-base retriever. No retrieval occurs in this scenario. |
| Gemini call | **PARTIALLY IMPLEMENTED** | A standalone PDF analysis Gemini call is implemented when a caller invokes `analyze_pdf`. It is not connected to the frontend or FastAPI request path. |
| Response handling | **PARTIALLY IMPLEMENTED** | The standalone service returns a `DocumentAnalysis` Pydantic model. There is no route or UI to return or display it. |

## Scenario 4: Document upload with an English question

| Step | Status | Current implementation |
|---|---|---|
| Frontend component/upload control | **NOT IMPLEMENTED** | The UI cannot attach a document to a question. |
| Frontend/API upload endpoint | **NOT IMPLEMENTED** | No upload endpoint exists. The normal `/api/ask` contract contains no document field. |
| Backend entry point | **PARTIALLY IMPLEMENTED** | A direct caller may pass a local PDF path and English `question` to `DocumentAnalyzer.analyze_pdf`. `ask_legal_question` does not call this service. |
| Analysis and query generation | **PARTIALLY IMPLEMENTED** | The document prompt asks Gemini to analyze PDF content and generate an English `retrieval_query` combining document and question information. This is instruction-based generation, not independently validated language detection or query construction. |
| Retrieval | **NOT IMPLEMENTED** | The returned query is not sent to `LegalRetriever`; no document-plus-knowledge-base retrieval operation is wired. |
| Legal answer generation | **NOT IMPLEMENTED** | The document analyzer returns document analysis, not a grounded answer to the user's question. The regular Q&A service has no document context input. |
| Response handling | **PARTIALLY IMPLEMENTED** | A standalone structured analysis object is returned to a direct service caller. No frontend or API response flow exists for it. |

## Scenario 5: Document upload with a Malayalam question

| Step | Status | Current implementation |
|---|---|---|
| Frontend component/upload control | **NOT IMPLEMENTED** | No document attachment support exists in the UI. |
| Frontend/API upload endpoint | **NOT IMPLEMENTED** | No upload route exists; `/api/ask` does not accept a PDF. |
| Backend entry point | **PARTIALLY IMPLEMENTED** | `DocumentAnalyzer.analyze_pdf(local_pdf_path, question=...)` can be called directly, but is not connected to the FastAPI or frontend flow. |
| Document/question language handling | **PARTIALLY IMPLEMENTED** | The document prompt instructs Gemini to interpret Malayalam PDF text and express the retrieval query in English. The analyzer has no dedicated document-language detector or Malayalam question translation method, and does not verify that generated query is English. |
| Prompt and Gemini call | **PARTIALLY IMPLEMENTED** | The standalone analyzer supplies the PDF and question to Gemini with `DOCUMENT_ANALYSIS_PROMPT` and the `DocumentAnalysis` schema. It does not produce a legal answer. |
| Retrieval | **NOT IMPLEMENTED** | No generated English query is passed into hybrid retrieval, and no document evidence is combined with retrieved legal passages. |
| Legal answer and response handling | **NOT IMPLEMENTED** | There is no connected answer generation or UI/API response for the document-plus-question scenario. |

## What is needed for document + question support

The current standalone analyzer should remain separate until the product flow is specified and implemented. Supporting these scenarios would require, at minimum, a frontend upload contract, an authenticated upload/API entry point, file size/type/storage and lifecycle decisions, a call to `DocumentAnalyzer`, a defined path for its `retrieval_query` into legal retrieval, a grounding rule for combining document facts with legal passages, and a response contract/UI. None of those integrations is represented as implemented here. No endpoint or frontend behavior is proposed as already existing.

## Focused test plan (not a test result)

The following tests should be run once the relevant implementation is available. Items marked “not currently testable end to end” must not be reported as passing.

| Scenario | Focused checks | Current relevant tests / coverage gap |
|---|---|---|
| Normal English legal question | Mock translator, retriever, and Gemini; assert no translation call, original question reaches Gemini once, response language is independent, passages and current-turn labels are included, response and persistence contract is preserved. | `services/rag/test/test_retrieval.py` has an English/no-translation test and response-language assertions. `services/rag/test/test_chat_backend.py` covers endpoint flow and persistence. No frontend component/API test is present. |
| Normal Malayalam legal question | Mock translation; assert English output is sent to hybrid retrieval only, original Malayalam question reaches Gemini once, requested output language is preserved, and history/source labels remain correct. | `services/rag/test/test_retrieval.py` covers retrieval-vs-generation query separation. It does not establish translation quality; add human-reviewed translation examples separately. No frontend test is present. |
| Document without question | Test PDF validation, analyzer structured output, `retrieval_query is None`, no retrieval call, and returned analysis fields. If an upload route is later added, test auth, upload validation and route response. | `services/document_analysis/test_analyzer.py` covers standalone validation and query clearing. Upload/API/UI path is not implemented and is not currently testable end to end. |
| Document with English question | Test PDF + question passed to analyzer, English retrieval query contract, analyzer output, then (after integration exists) that query and document facts reach the intended retriever and answer generation exactly once. | Standalone analyzer tests cover prompt/schema/PDF input, but not English query semantics or retrieval integration. Document-plus-question end-to-end path is not implemented. |
| Document with Malayalam question | Test Malayalam PDF/question cases, preservation of names/numbers/provisions, English retrieval query output, then (after integration exists) retrieval and answer context. Include mixed-language cases because current normal-query detection is heuristic. | No dedicated service test verifies Malayalam document/question language behavior. The standalone prompt instructs Gemini to translate the retrieval query, but the end-to-end path is not implemented. |

Existing focused tests are not a substitute for all five scenario tests. The document cases requiring frontend/API/retrieval integration are currently not testable end to end.

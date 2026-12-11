import base64
import json

import pytest

pytest.importorskip("langchain_core")

from langchain_core.messages import AIMessage

from services.agent.orchestrator import (
    AgentRequest,
    LegalAgent,
    MAX_RETRIEVAL_CALLS,
    MAX_TOP_K,
)
from services.agent.validation import validate_final_answer
from services.agent.prompts import SYSTEM_PROMPT


def _chunk(index, **overrides):
    return {
        "document_id": "act-1",
        "chunk_index": index,
        "title": "Example Act",
        "section_number": str(index),
        "content": f"Provision {index}.",
        "citation": f"Example Act, section {index}",
        **overrides,
    }


class _BoundLLM:
    def __init__(self, responses):
        self.responses = list(responses)
        self.messages = []
        self.invocations = 0

    def invoke(self, messages):
        self.messages.append(list(messages))
        self.invocations += 1
        return self.responses.pop(0)


class _LLM:
    def __init__(self, responses, model=None):
        self.bound = _BoundLLM(responses)
        self.tools = None
        self.model = model
        self.bind_kwargs = None

    def bind_tools(self, tools, **kwargs):
        self.tools = tools
        self.bind_kwargs = kwargs
        return self.bound


def _metadata(
    *,
    intent="legal_question",
    evidence="not_evaluated",
    document_context="",
    missing=None,
    target=None,
    retrieval_required=False,
):
    return json.dumps({
        "legal_intent_status": intent,
        "document_context": document_context,
        "evidence_status": evidence,
        "missing_information": missing or [],
        "targeted_query": target,
        "retrieval_required": retrieval_required,
    })


def _response(metadata, calls=None):
    calls = calls or []
    if calls and metadata:
        parsed = json.loads(metadata)
        if parsed.get("legal_intent_status") != "out_of_scope":
            parsed["retrieval_required"] = True
            metadata = json.dumps(parsed)
    return AIMessage(
        content=metadata,
        tool_calls=[
            {"name": name, "args": args, "id": call_id, "type": "tool_call"}
            for name, args, call_id in calls
        ],
    )


def _search(query, top_k, call_id="search"):
    return ("search_legal_database", {"query": query, "top_k": top_k}, call_id)


def _request(**overrides):
    values = {
        "original_question": "Explain the provision.",
        "conversation_history": [
            {"role": "user", "content": "Earlier question?"},
            {"role": "assistant", "content": "Earlier answer."},
        ],
        "detected_language": "English",
        "retrieval_query": "Explain the provision.",
        "response_language": "Malayalam",
    }
    values.update(overrides)
    return AgentRequest(**values)


def test_system_prompt_names_role_and_single_search_tool():
    assert "orchestration agent" in SYSTEM_PROMPT
    assert "LegalQAPipeline.answer()" in SYSTEM_PROMPT
    assert "search_legal_database(query, top_k)" in SYSTEM_PROMPT
    assert "Do not automatically reject ambiguous requests" in SYSTEM_PROMPT
    assert "assess_legal_intent" not in SYSTEM_PROMPT
    assert "evaluate_retrieved_evidence" not in SYSTEM_PROMPT


@pytest.mark.parametrize(
    ("missing_information", "expected"),
    [("", []), ("The effective date is missing.", ["The effective date is missing."])],
)
def test_terminal_metadata_normalizes_gemini_string_missing_information(
    missing_information, expected
):
    metadata = json.loads(_metadata())
    metadata["missing_information"] = missing_information
    parsed = LegalAgent._parse_terminal_metadata(AIMessage(content=json.dumps(metadata)))
    assert parsed.missing_information == expected


def test_agent_registers_one_tool_and_uses_terminal_metadata_without_extra_call():
    llm = _LLM([_response(_metadata(intent="document_analysis", document_context="PDF facts."))])
    pdf = b"%PDF-1.7\nmock"
    result = LegalAgent(llm, lambda _query, _top_k: []).invoke(
        _request(original_question=None, pdf_bytes=pdf)
    )

    assert [tool.name for tool in llm.tools] == ["search_legal_database"]
    assert llm.bind_kwargs["response_mime_type"] == "application/json"
    assert llm.bind_kwargs["response_json_schema"]["required"] == [
        "legal_intent_status", "document_context", "evidence_status",
        "missing_information", "targeted_query", "retrieval_required",
    ]
    assert llm.bound.invocations == 1
    assert result.summary.legal_intent_status == "document_analysis"
    assert result.summary.evidence_status == "not_evaluated"
    assert result.summary.retrieval_attempted is False
    context = llm.bound.messages[0][-1].content
    assert "[no question supplied]" in context[0]["text"]
    assert base64.b64decode(context[1]["data"]) == pdf


def test_gemini_25_fails_fast_with_clear_schema_compatibility_error():
    llm = _LLM(
        [],
        model="gemini-2.5-flash",
    )

    with pytest.raises(ValueError, match="Use a compatible Gemini 3 or 4 model"):
        LegalAgent(llm, lambda *_args: []).invoke(_request())

    assert llm.tools is None
    assert llm.bound.invocations == 0


def test_agent_repairs_one_unstructured_terminal_response_in_same_run():
    llm = _LLM([
        _response("I can help with that legal question."),
        _response(_metadata(intent="legal_question")),
    ])

    result = LegalAgent(
        llm, lambda *_args: pytest.fail("retrieval was not requested")
    ).invoke(_request())

    assert result.summary.legal_intent_status == "legal_question"
    assert llm.bound.invocations == 2
    assert len(llm.tools) == 1
    assert llm.tools[0].name == "search_legal_database"
    repair_message = llm.bound.messages[1][-1]
    assert "not valid structured orchestration JSON" in repair_message.content


def test_agent_rejects_repeated_unstructured_response_after_one_repair():
    llm = _LLM([
        _response("I can help with that legal question."),
        _response("Here is a normal answer, not JSON."),
    ])

    with pytest.raises(ValueError, match="valid structured orchestration JSON"):
        LegalAgent(llm, lambda *_args: []).invoke(_request())

    assert llm.bound.invocations == 2


def test_agent_passes_original_question_and_history_to_gemini():
    llm = _LLM([_response(_metadata(intent="legal_follow_up"))])
    result = LegalAgent(llm, lambda *_args: pytest.fail("follow-up should not retrieve")).invoke(
        _request(original_question="Translate this into Malayalam.")
    )
    first_messages = llm.bound.messages[0]
    assert first_messages[1].content == "Earlier question?"
    assert first_messages[2].content == "Earlier answer."
    assert "Translate this into Malayalam." in first_messages[-1].content[0]["text"]
    assert result.summary.legal_intent_status == "legal_follow_up"


def test_out_of_scope_metadata_stops_even_if_same_response_requests_search():
    llm = _LLM([
        _response(_metadata(intent="out_of_scope"), [_search("python sorting", 10)]),
        _response(_metadata(intent="out_of_scope")),
    ])
    calls = []
    result = LegalAgent(llm, lambda *args: calls.append(args) or []).invoke(
        _request(
            original_question="Write a Python sorting algorithm.",
            response_language="English",
        )
    )
    assert calls == []
    assert result.scope_response.startswith("I'm designed to assist with legal-related questions")
    assert result.retrieval_records == []


@pytest.mark.parametrize("intent", ["ambiguous", "conversational"])
def test_ambiguous_and_conversational_requests_are_not_rejected_or_retrieved(intent):
    llm = _LLM([_response(_metadata(intent=intent))])
    result = LegalAgent(
        llm, lambda *_args: pytest.fail("retrieval is unnecessary for this intent")
    ).invoke(_request())

    assert result.summary.legal_intent_status == intent
    assert result.scope_response is None
    assert result.summary.evidence_status == "not_evaluated"


def test_search_without_structured_intent_metadata_does_not_execute():
    llm = _LLM([
        _response("", [_search("legal query", 10)]),
        _response(_metadata(intent="legal_question")),
    ])
    calls = []
    result = LegalAgent(llm, lambda *args: calls.append(args) or []).invoke(_request())
    assert calls == []
    assert result.summary.evidence_status == "not_evaluated"
    assert result.summary.retrieval_attempted is False


def test_agent_makes_targeted_second_search_and_returns_final_evidence_metadata():
    llm = _LLM([
        _response(_metadata(), [_search("first query", 10, "c1")]),
        _response(
            _metadata(evidence="partial", missing=["Applicable exception"], target="second query"),
            [_search("second query", 15, "c2")],
        ),
        _response(_metadata(evidence="sufficient")),
    ])
    calls = []

    def search(query, top_k):
        calls.append((query, top_k))
        start = 0 if len(calls) == 1 else 100
        return [_chunk(start + i) for i in range(top_k)]

    result = LegalAgent(llm, search).invoke(_request())

    assert calls == [("first query", 10), ("second query", 5)]
    assert [row.attempt for row in result.retrieval_records] == [1, 2]
    assert [row.executed for row in result.retrieval_records] == [True, True]
    assert result.summary.evidence_status == "sufficient"
    assert result.summary.retrieval_attempted is True
    assert result.evidence_assessments[0]["status"] == "partial"
    assert len(result.retrieved_chunks) == 15
    assert result.sources == result.retrieved_chunks
    assert [tool.name for tool in llm.tools] == ["search_legal_database"]
    assert llm.bound.invocations == 3  # No post-loop summary invocation.
    assert MAX_RETRIEVAL_CALLS == 2
    assert MAX_TOP_K == 15


def test_agent_decision_turn_authorizes_empty_content_tool_call_without_extra_chain():
    llm = _LLM([
        _response(_metadata(retrieval_required=True)),
        _response("", [_search("first query", 10, "c1")]),
        _response(_metadata(evidence="sufficient")),
    ])
    calls = []
    result = LegalAgent(
        llm, lambda query, top_k: calls.append((query, top_k)) or [_chunk(1)]
    ).invoke(_request())

    assert calls == [("first query", 10)]
    assert llm.bound.invocations == 3
    assert result.summary.evidence_status == "sufficient"


def test_retry_assessment_is_a_same_agent_decision_turn_before_second_search():
    llm = _LLM([
        _response(_metadata(retrieval_required=True)),
        _response("", [_search("first query", 2, "c1")]),
        _response(_metadata(
            evidence="partial", missing=["An exception"],
            target="exception to the rule", retrieval_required=True,
        )),
        _response("", [_search("exception to the rule", 2, "c2")]),
        _response(_metadata(evidence="sufficient")),
    ])
    calls = []
    result = LegalAgent(
        llm, lambda query, top_k: calls.append((query, top_k)) or [_chunk(len(calls))]
    ).invoke(_request())

    assert calls == [("first query", 2), ("exception to the rule", 2)]
    assert [assessment["status"] for assessment in result.evidence_assessments] == [
        "partial", "sufficient",
    ]
    assert result.summary.evidence_status == "sufficient"


def test_top_k_zero_records_request_without_consuming_retrieval_attempt():
    llm = _LLM([
        _response(_metadata(), [_search("query", 0)]),
        _response(_metadata()),
    ])
    calls = []
    result = LegalAgent(llm, lambda *args: calls.append(args) or []).invoke(_request())
    record = result.retrieval_records[0]
    assert calls == []
    assert record.status == "skipped_top_k_zero"
    assert record.executed is False
    assert record.attempt is None
    assert result.summary.evidence_status == "not_evaluated"
    assert result.summary.retrieval_attempted is False


@pytest.mark.parametrize("top_k", [1, 10, 15])
def test_valid_top_k_values_are_passed_to_the_existing_retriever(top_k):
    llm = _LLM([
        _response(_metadata(), [_search("legal query", top_k)]),
        _response(_metadata(evidence="sufficient")),
    ])
    calls = []
    result = LegalAgent(
        llm,
        lambda query, requested: calls.append((query, requested))
        or [_chunk(index) for index in range(requested)],
    ).invoke(_request())

    assert calls == [("legal query", top_k)]
    assert result.retrieval_records[0].effective_top_k == top_k
    assert len(result.retrieved_chunks) == top_k


def test_invalid_top_k_above_15_is_rejected_without_consuming_an_attempt():
    llm = _LLM([
        _response(_metadata(), [_search("query", 30)]),
        _response(_metadata()),
    ])
    calls = []
    result = LegalAgent(llm, lambda *args: calls.append(args) or []).invoke(_request())
    assert calls == []
    assert result.retrieval_records[0].status == "invalid_top_k"
    assert result.retrieval_records[0].attempt is None
    assert result.summary.evidence_status == "not_evaluated"


def test_non_integer_top_k_uses_safe_default():
    llm = _LLM([
        _response(_metadata(), [_search("query", 10.0)]),
        _response(_metadata(evidence="sufficient")),
    ])
    calls = []
    LegalAgent(llm, lambda query, top_k: calls.append((query, top_k)) or [_chunk(1)]).invoke(_request())
    assert calls == [("query", 10)]


@pytest.mark.parametrize("invalid_top_k", [True, False, 10.5, "10", [], {}])
def test_invalid_top_k_types_use_the_safe_default(invalid_top_k):
    llm = _LLM([
        _response(_metadata(), [_search("query", invalid_top_k)]),
        _response(_metadata(evidence="sufficient")),
    ])
    calls = []
    LegalAgent(llm, lambda query, top_k: calls.append((query, top_k)) or [_chunk(1)]).invoke(_request())
    assert calls == [("query", 10)]


def test_empty_retrieval_query_is_rejected_without_consuming_attempt():
    llm = _LLM([
        _response(_metadata(), [_search("  ", 5)]),
        _response(_metadata()),
    ])
    calls = []
    result = LegalAgent(llm, lambda *args: calls.append(args) or []).invoke(_request())

    assert calls == []
    assert result.retrieval_records[0].status == "invalid_query"
    assert result.summary.retrieval_attempted is False


def test_skipped_zero_top_k_does_not_consume_budget_before_a_real_search():
    llm = _LLM([
        _response(_metadata(), [_search("skipped", 0, "c1")]),
        _response(_metadata(), [_search("actual", 1, "c2")]),
        _response(_metadata(evidence="sufficient")),
    ])
    calls = []
    result = LegalAgent(
        llm, lambda query, top_k: calls.append((query, top_k)) or [_chunk(1)]
    ).invoke(_request())

    assert calls == [("actual", 1)]
    assert [record.attempt for record in result.retrieval_records] == [None, 1]


def test_third_actual_retrieval_is_rejected_by_backend():
    llm = _LLM([
        _response(_metadata(), [_search("first", 1, "c1")]),
        _response(
            _metadata(evidence="partial", missing=["Second issue"], target="second"),
            [_search("second", 1, "c2")],
        ),
        _response(
            _metadata(evidence="partial", missing=["Third issue"], target="third"),
            [_search("third", 1, "c3")],
        ),
        _response(_metadata(evidence="partial", missing=["Third issue"])),
    ])
    calls = []
    result = LegalAgent(llm, lambda query, top_k: calls.append((query, top_k)) or [_chunk(len(calls))]).invoke(_request())
    assert calls == [("first", 1), ("second", 1)]
    assert result.retrieval_records[-1].status == "retrieval_call_limit_exceeded"
    assert result.summary.evidence_status == "partial"


def test_duplicate_normalized_query_is_blocked_without_consuming_attempt():
    llm = _LLM([
        _response(_metadata(), [_search("same query", 2, "c1")]),
        _response(
            _metadata(evidence="partial", missing=["Gap"], target=" SAME   QUERY "),
            [_search(" SAME   QUERY ", 2, "c2")],
        ),
        _response(_metadata(evidence="partial", missing=["Gap"])),
    ])
    calls = []
    result = LegalAgent(llm, lambda query, top_k: calls.append((query, top_k)) or [_chunk(1)]).invoke(_request())
    assert len(calls) == 1
    assert result.retrieval_records[-1].duplicate is True
    assert result.retrieval_records[-1].executed is False
    assert result.summary.evidence_status == "partial"


def test_second_search_requires_valid_assessment_and_exact_target():
    llm = _LLM([
        _response(_metadata(), [_search("first", 1, "c1")]),
        _response(
            _metadata(evidence="sufficient"),
            [_search("second", 1, "c2")],
        ),
        _response(_metadata(evidence="sufficient")),
    ])
    calls = []
    result = LegalAgent(llm, lambda query, top_k: calls.append((query, top_k)) or [_chunk(1)]).invoke(_request())
    assert calls == [("first", 1)]
    assert result.retrieval_records[-1].status == "targeted_retry_not_authorized"


def test_terminal_evidence_cannot_contradict_same_attempt_without_new_results():
    llm = _LLM([
        _response(_metadata(), [_search("first", 1, "c1")]),
        _response(_metadata(
            evidence="partial", missing=["An exception"], target="exception query",
            retrieval_required=True,
        )),
        _response(_metadata(evidence="sufficient")),
    ])
    with pytest.raises(ValueError, match="without new retrieval results"):
        LegalAgent(llm, lambda *_args: [_chunk(1)]).invoke(_request())


def test_no_useful_retrieval_is_no_evidence_but_no_retrieval_is_not_evaluated():
    no_search = LegalAgent(
        _LLM([_response(_metadata(intent="conversational"))]),
        lambda *_args: pytest.fail("conversational request should not search"),
    ).invoke(_request())
    attempted = LegalAgent(
        _LLM([
            _response(_metadata(), [_search("legal question", 5)]),
            _response(_metadata(evidence="no_evidence")),
        ]),
        lambda *_args: [],
    ).invoke(_request())
    assert no_search.summary.evidence_status == "not_evaluated"
    assert attempted.summary.evidence_status == "no_evidence"


@pytest.mark.parametrize("status", ["sufficient", "partial", "irrelevant", "no_evidence"])
def test_final_evidence_status_is_validated_against_executed_retrieval(status):
    missing = ["An exception"] if status == "partial" else []
    retrieved = [] if status == "no_evidence" else [_chunk(1)]
    llm = _LLM([
        _response(_metadata(), [_search("legal query", 1)]),
        _response(_metadata(evidence=status, missing=missing)),
    ])
    result = LegalAgent(llm, lambda *_args: retrieved).invoke(_request())
    assert result.summary.evidence_status == status


def test_partial_evidence_requires_missing_information():
    llm = _LLM([
        _response(_metadata(), [_search("legal query", 1)]),
        _response(_metadata(evidence="partial")),
    ])
    with pytest.raises(ValueError, match="missing-information details"):
        LegalAgent(llm, lambda *_args: [_chunk(1)]).invoke(_request())


def test_chunk_identity_uses_database_fields_and_fallback_preserves_unidentified_chunks():
    first = _chunk(1)
    repeated = _chunk(1, content="duplicate retrieval copy")
    no_ids_a = {"content": "Unique unidentified chunk A."}
    no_ids_b = {"content": "Unique unidentified chunk B."}
    results = [[first, no_ids_a, no_ids_b], [repeated, no_ids_a, no_ids_b, _chunk(2)]]
    result = LegalAgent(_LLM([
        _response(_metadata(), [_search("first", 4, "c1")]),
        _response(
            _metadata(evidence="partial", missing=["Gap"], target="second"),
            [_search("second", 4, "c2")],
        ),
        _response(_metadata(evidence="sufficient")),
    ]), lambda *_args: results.pop(0)).invoke(_request())

    assert len(result.retrieved_chunks) == 4
    assert result.retrieved_chunks[-1]["chunk_index"] == 2


def test_malformed_retrieval_rows_are_dropped_without_losing_valid_chunks():
    valid = _chunk(1)
    llm = _LLM([
        _response(_metadata(), [_search("query", 5)]),
        _response(_metadata(evidence="sufficient")),
    ])
    result = LegalAgent(
        llm, lambda *_args: [None, {}, {"content": " "}, valid]
    ).invoke(_request())

    record = result.retrieval_records[0]
    assert record.returned_count == 1
    assert record.malformed_chunk_count == 3
    assert result.retrieved_chunks == [valid]


def test_final_answer_structure_and_source_labels_are_validated():
    sources = [_chunk(1)]
    assert validate_final_answer({"answer": "Supported by [S1].", "sources": sources}) == {
        "answer": "Supported by [S1].",
        "sources": sources,
    }
    with pytest.raises(ValueError, match="unavailable source labels"):
        validate_final_answer({"answer": "Claim [S2].", "sources": sources})

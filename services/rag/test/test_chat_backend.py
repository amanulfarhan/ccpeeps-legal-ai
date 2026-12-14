import json
import sys
import types
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import UUID

import jwt
import pytest
import pymupdf

pytest.importorskip("fastapi")
pytest.importorskip("langchain_core")

# Import the real application module; guardrails are initialized only on request.
from services import main
from services.agent import orchestrator as agent_orchestrator


CONVERSATION_ID = UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
USER_ID = UUID("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb")


def _valid_pdf_bytes(page_count=1):
    document = pymupdf.open()
    for index in range(page_count):
        page = document.new_page()
        page.insert_text((72, 72), f"Legal document test page {index + 1}")
    contents = document.tobytes()
    document.close()
    return contents


class _Cursor:
    def __init__(self, row=None, rows=None):
        self.row = row
        self.rows = rows or []

    def fetchone(self):
        return self.row

    def fetchall(self):
        return self.rows


class _Connection:
    def __init__(self, *, history_rows=None, owned=True, fail_on_assistant=False):
        self.history_rows = history_rows or []
        self.owned = owned
        self.fail_on_assistant = fail_on_assistant
        self.executed = []
        self.pending = []
        self.committed = []
        self.rolled_back = False

    def __enter__(self):
        return self

    def __exit__(self, exc_type, _exc, _tb):
        if exc_type is None:
            self.committed = list(self.pending)
        else:
            self.rolled_back = True
            self.pending.clear()
        return False

    def execute(self, query, params=()):
        self.executed.append((query, params))
        if "SELECT 1" in query:
            return _Cursor((1,) if self.owned else None)
        if "WITH ordered_messages" in query:
            return _Cursor(rows=self.history_rows)
        if "UPDATE public.conversations" in query:
            if self.owned:
                self.pending.append((query, params))
            return _Cursor((CONVERSATION_ID,) if self.owned else None)
        if "INSERT INTO public.chat_messages" in query:
            if self.fail_on_assistant and "'assistant'" in query:
                raise RuntimeError("simulated database failure")
            self.pending.append((query, params))
            if "'user'" in query:
                return _Cursor((datetime.now(timezone.utc),))
        return _Cursor()


def _install_connection(monkeypatch, connection):
    driver = types.ModuleType("psycopg")
    driver.connect = lambda _url: connection
    monkeypatch.setitem(sys.modules, "psycopg", driver)
    monkeypatch.setenv("SUPABASE_DB_URL", "postgresql://test.invalid/db")


def test_history_returns_latest_three_complete_pairs_in_chronological_order(monkeypatch):
    connection = _Connection(
        history_rows=[
            ("Question 4", "Answer 4"),
            ("Question 3", "Answer 3"),
            ("Question 2", "Answer 2"),
            ("Question 1", "Answer 1"),
        ]
    )
    _install_connection(monkeypatch, connection)

    history = main._get_conversation_history(
        CONVERSATION_ID, USER_ID, "Current question"
    )

    assert history == [
        {"role": "user", "content": "Question 2"},
        {"role": "assistant", "content": "Answer 2"},
        {"role": "user", "content": "Question 3"},
        {"role": "assistant", "content": "Answer 3"},
        {"role": "user", "content": "Question 4"},
        {"role": "assistant", "content": "Answer 4"},
    ]
    history_sql = connection.executed[1][0]
    assert "lag(role)" in history_sql
    assert "previous_role = 'user'" in history_sql
    assert "LIMIT 4" in history_sql


def test_history_excludes_a_current_question_already_persisted_as_a_pair(monkeypatch):
    connection = _Connection(
        history_rows=[
            ("Current question", "Answer already persisted"),
            ("Previous question", "Previous answer"),
        ]
    )
    _install_connection(monkeypatch, connection)

    history = main._get_conversation_history(
        CONVERSATION_ID, USER_ID, "Current question"
    )

    assert history == [
        {"role": "user", "content": "Previous question"},
        {"role": "assistant", "content": "Previous answer"},
    ]


def test_history_rejects_conversation_not_owned_by_verified_user(monkeypatch):
    connection = _Connection(owned=False)
    _install_connection(monkeypatch, connection)

    with pytest.raises(main.HTTPException) as error:
        main._get_conversation_history(
            CONVERSATION_ID, USER_ID, "Current question"
        )

    assert error.value.status_code == 404
    assert len(connection.executed) == 1


def test_persistence_saves_both_messages_sources_and_timestamp_atomically(monkeypatch):
    connection = _Connection()
    _install_connection(monkeypatch, connection)

    main._persist_chat_turn(
        CONVERSATION_ID,
        USER_ID,
        "Question?",
        "Answer [S1].",
        [{"title": "Act", "section_number": "1"}],
    )
    assert len(connection.committed) == 3
    assert "UPDATE public.conversations" in connection.committed[0][0]
    assert "updated_at = clock_timestamp()" in connection.executed[0][0]
    assert connection.committed[1][1][2] == "Question?"
    assert connection.committed[2][1][2] == "Answer [S1]."
    assert json.loads(connection.committed[2][1][3]) == [
        {"title": "Act", "section_number": "1"}
    ]
    assert not connection.rolled_back


def test_persistence_rolls_back_both_messages_when_second_insert_fails(monkeypatch):
    connection = _Connection(fail_on_assistant=True)
    _install_connection(monkeypatch, connection)

    with pytest.raises(main.HTTPException) as error:
        main._persist_chat_turn(
            CONVERSATION_ID, USER_ID, "Question?", "Answer.", []
        )

    assert error.value.status_code == 503
    assert connection.rolled_back
    assert connection.committed == []


def test_database_connection_error_is_reported_as_service_unavailable(monkeypatch):
    driver = types.ModuleType("psycopg")
    driver.connect = lambda _url: (_ for _ in ()).throw(RuntimeError("db down"))
    monkeypatch.setitem(sys.modules, "psycopg", driver)
    monkeypatch.setenv("SUPABASE_DB_URL", "postgresql://test.invalid/db")

    with pytest.raises(main.HTTPException) as error:
        main._persist_chat_turn(
            CONVERSATION_ID, USER_ID, "Question?", "Answer.", []
        )

    assert error.value.status_code == 503


def test_successful_ask_runs_guardrails_then_pipeline_then_persistence(monkeypatch):
    calls = []
    previous_history = [
        {"role": "user", "content": "Old question"},
        {"role": "assistant", "content": "Old answer"},
    ]

    class Guardrails:
        def check_input(self, question):
            calls.append(("guardrails", question))
            return {"allowed": True}

        def check_output(self, _answer):
            return {"allowed": True}

    class Pipeline:
        llm = object()

        def prepare_retrieval_query(self, question):
            calls.append(("prepare_query", question))
            return "English", question

        def search_legal_database(self, query, top_k):
            calls.append(("search", query, top_k))
            return []

        def answer(
            self, question, *, response_language, history,
            prepared_retrieval_query, retrieved_chunks, document_context,
            evidence_status, missing_information, legal_intent_status, retrieval_attempted,
        ):
            calls.append(("pipeline", question, response_language, history))
            return {"answer": "New answer [S1]", "sources": [{"title": "Act"}]}

    class AgentSummary:
        document_context = ""
        evidence_status = "not_evaluated"
        missing_information = []
        legal_intent_status = "not_evaluated"
        retrieval_attempted = False

    class AgentResult:
        retrieval_query = "Current question"
        retrieved_chunks = []
        summary = AgentSummary()
        scope_response = None

    class Agent:
        def __init__(self, llm, search_fn):
            calls.append(("agent_init", llm))

        def invoke(self, request):
            calls.append(("agent", request))
            return AgentResult()

    monkeypatch.setattr(
        agent_orchestrator,
        "AgentRequest",
        lambda **kwargs: SimpleNamespace(**kwargs),
        raising=False,
    )
    monkeypatch.setattr(agent_orchestrator, "LegalAgent", Agent)

    monkeypatch.setattr(
        main,
        "_get_conversation_history",
        lambda _conversation_id, _user_id, _question: (
            calls.append(("history",)) or previous_history
        ),
    )
    monkeypatch.setattr(main, "_get_guardrails", lambda: Guardrails())
    monkeypatch.setattr(main, "_get_pipeline", lambda: Pipeline())
    monkeypatch.setattr(
        main,
        "_persist_chat_turn",
        lambda *args: calls.append(("persist", *args)),
    )

    response = main.ask_legal_question(
        main.AskRequest(
            question="Current question",
            conversation_id=CONVERSATION_ID,
            response_language="Malayalam",
        ),
        user_id=USER_ID,
    )

    assert response == {"answer": "New answer [S1]", "sources": [{"title": "Act"}]}
    assert [call[0] for call in calls] == [
        "history", "guardrails", "prepare_query", "agent_init", "agent",
        "pipeline", "persist"
    ]
    agent_request = calls[4][1]
    assert agent_request.original_question == "Current question"
    assert agent_request.conversation_history == previous_history
    assert calls[5][1:4] == ("Current question", "Malayalam", previous_history)
    assert calls[6][3] == "Current question"


def test_malayalam_question_is_checked_before_and_after_translation(monkeypatch):
    guardrail_inputs = []

    class Guardrails:
        def check_input(self, text):
            guardrail_inputs.append(text)
            return {"allowed": True}

        def check_output(self, _answer):
            return {"allowed": True}

    class Pipeline:
        llm = object()

        def prepare_retrieval_query(self, _question):
            return "Malayalam", "English translated query"

        def search_legal_database(self, _query, _top_k):
            return []

        def answer(self, *_args, **_kwargs):
            return {"answer": "ഉത്തരം", "sources": []}

    class AgentSummary:
        document_context = ""
        evidence_status = "no_evidence"
        missing_information = []
        legal_intent_status = "not_evaluated"
        retrieval_attempted = False

    class AgentResult:
        retrieval_query = "English translated query"
        retrieved_chunks = []
        summary = AgentSummary()
        scope_response = None

    class Agent:
        def __init__(self, *_args):
            pass

        def invoke(self, _request):
            return AgentResult()

    monkeypatch.setattr(
        agent_orchestrator,
        "AgentRequest",
        lambda **kwargs: SimpleNamespace(**kwargs),
        raising=False,
    )
    monkeypatch.setattr(agent_orchestrator, "LegalAgent", Agent)
    monkeypatch.setattr(main, "_get_conversation_history", lambda *_args: [])
    monkeypatch.setattr(main, "_get_guardrails", lambda: Guardrails())
    monkeypatch.setattr(main, "_get_pipeline", lambda: Pipeline())
    monkeypatch.setattr(main, "_persist_chat_turn", lambda *_args: None)

    main.ask_legal_question(
        main.AskRequest(question="മലയാളം ചോദ്യം", conversation_id=CONVERSATION_ID),
        user_id=USER_ID,
    )

    assert guardrail_inputs == ["മലയാളം ചോദ്യം", "English translated query"]


def test_pdf_without_question_is_passed_as_request_bound_bytes(monkeypatch):
    pdf_bytes = _valid_pdf_bytes()
    received = {}

    class Pipeline:
        llm = object()

        def search_legal_database(self, *_args):
            pytest.fail("PDF-only analysis should not trigger legal retrieval unless the agent requests it")

        def answer(self, question, **kwargs):
            received["final_question"] = question
            received["final_args"] = kwargs
            return {"answer": "Document summary", "sources": []}

    class AgentSummary:
        document_context = "Neutral facts from document."
        evidence_status = "no_evidence"
        missing_information = []
        legal_intent_status = "not_evaluated"
        retrieval_attempted = False

    class AgentResult:
        retrieval_query = None
        retrieved_chunks = []
        summary = AgentSummary()
        scope_response = None

    class Agent:
        def __init__(self, *_args):
            pass

        def invoke(self, request):
            received["request"] = request
            return AgentResult()

    module = types.ModuleType("services.agent.orchestrator")
    module.AgentRequest = lambda **kwargs: SimpleNamespace(**kwargs)
    module.LegalAgent = Agent
    module.valid_citation_labels = lambda answer: set()
    monkeypatch.setitem(sys.modules, "services.agent.orchestrator", module)
    monkeypatch.setattr(main, "_get_conversation_history", lambda *_args: [])
    monkeypatch.setattr(main, "_get_pipeline", lambda: Pipeline())
    monkeypatch.setattr(main, "_persist_chat_turn", lambda *_args: None)

    response = main.ask_legal_question(
        main.AskRequest(
            conversation_id=CONVERSATION_ID,
            document=main.PDFRequest(
                filename="notice.pdf",
                data_base64=__import__("base64").b64encode(pdf_bytes).decode("ascii"),
            ),
        ),
        user_id=USER_ID,
    )

    assert received["request"].original_question is None
    assert received["request"].pdf_bytes == pdf_bytes
    assert received["final_question"] == "Summarize the uploaded document."
    assert received["final_args"]["document_context"] == "Neutral facts from document."
    assert response == {"answer": "Document summary", "sources": []}


def test_owned_conversation_failure_prevents_guardrails_agent_and_persistence(monkeypatch):
    def reject_ownership(*_args):
        raise main.HTTPException(status_code=404, detail="Conversation not found.")

    monkeypatch.setattr(main, "_get_conversation_history", reject_ownership)
    monkeypatch.setattr(
        main,
        "_get_guardrails",
        lambda: pytest.fail("guardrails must not run before ownership is confirmed"),
    )
    monkeypatch.setattr(
        main,
        "_get_pipeline",
        lambda: pytest.fail("agent pipeline must not initialize for an unowned conversation"),
    )
    monkeypatch.setattr(
        main,
        "_persist_chat_turn",
        lambda *_args: pytest.fail("unowned conversation must not be persisted"),
    )

    with pytest.raises(main.HTTPException) as error:
        main.ask_legal_question(
            main.AskRequest(question="Question", conversation_id=CONVERSATION_ID),
            user_id=USER_ID,
        )

    assert error.value.status_code == 404


def test_out_of_scope_agent_result_skips_final_answer_and_persists_scope_response(monkeypatch):
    scope_response = "I'm designed to assist with legal-related questions and document analysis. Please ask me a legal-related question, and I'll be happy to help."
    persisted = []

    class Guardrails:
        def check_input(self, _text):
            return {"allowed": True}

        def check_output(self, _answer):
            return {"allowed": True}

    class Pipeline:
        llm = object()

        def prepare_retrieval_query(self, question):
            return "English", question

        def search_legal_database(self, *_args):
            pytest.fail("out-of-scope requests must not retrieve")

        def answer(self, *_args, **_kwargs):
            pytest.fail("out-of-scope requests must not enter final answer generation")

    class Agent:
        def __init__(self, *_args):
            pass

        def invoke(self, _request):
            return SimpleNamespace(
                scope_response=scope_response,
                retrieval_query="Write a sorting algorithm",
                retrieved_chunks=[],
                summary=SimpleNamespace(
                    legal_intent_status="out_of_scope",
                    document_context="",
                    evidence_status="no_evidence",
                    missing_information=[],
                ),
            )

    monkeypatch.setattr(agent_orchestrator, "LegalAgent", Agent)
    monkeypatch.setattr(main, "_get_conversation_history", lambda *_args: [])
    monkeypatch.setattr(main, "_get_guardrails", lambda: Guardrails())
    monkeypatch.setattr(main, "_get_pipeline", lambda: Pipeline())
    monkeypatch.setattr(main, "_persist_chat_turn", lambda *args: persisted.append(args))

    response = main.ask_legal_question(
        main.AskRequest(
            question="Write a Python sorting algorithm.",
            conversation_id=CONVERSATION_ID,
        ),
        user_id=USER_ID,
    )

    assert response == {"answer": scope_response, "sources": []}
    assert persisted[0][3] == scope_response


def test_pdf_request_rejects_paths_invalid_mime_and_non_pdf_bytes():
    encoded = __import__("base64").b64encode(b"not a PDF").decode("ascii")
    with pytest.raises(ValueError):
        main.PDFRequest(filename="../notice.pdf", data_base64=encoded)
    with pytest.raises(ValueError):
        main.PDFRequest(filename="notice.txt", data_base64=encoded)
    with pytest.raises(ValueError):
        main.PDFRequest(filename="notice.pdf", data_base64=encoded)


def test_pdf_request_accepts_a_valid_multipage_pdf_and_rejects_malformed_empty_or_oversized():
    import base64

    valid_pdf = _valid_pdf_bytes(page_count=3)
    request = main.PDFRequest(
        filename="notice.pdf",
        data_base64=base64.b64encode(valid_pdf).decode("ascii"),
    )
    assert request.decoded_bytes() == valid_pdf

    with pytest.raises(ValueError, match="readable PDF|malformed"):
        main.PDFRequest(
            filename="broken.pdf",
            data_base64=base64.b64encode(b"%PDF-1.7\\nthis is not a PDF").decode("ascii"),
        )
    with pytest.raises(ValueError):
        main.PDFRequest(filename="empty.pdf", data_base64="")
    oversized = b"%PDF-" + b"x" * (10 * 1024 * 1024 - 4)
    with pytest.raises(ValueError, match="10 MB"):
        main.PDFRequest(
            filename="oversized.pdf",
            data_base64=base64.b64encode(oversized).decode("ascii"),
        )


@pytest.mark.parametrize(
    ("question", "detected", "retrieval_query"),
    [
        ("What does this notice say?", "English", "What does this notice say?"),
        ("ഈ നോട്ടീസിൽ എന്താണ് പറയുന്നത്?", "Malayalam", "What does this notice say?"),
    ],
)
def test_document_question_reaches_agent_and_final_generator(
    monkeypatch, question, detected, retrieval_query
):
    pdf_bytes = _valid_pdf_bytes()
    received = {}

    class Guardrails:
        def check_input(self, text):
            received.setdefault("guardrail_inputs", []).append(text)
            return {"allowed": True}

        def check_output(self, _answer):
            return {"allowed": True}

    class Pipeline:
        llm = object()

        def prepare_retrieval_query(self, _question):
            return detected, retrieval_query

        def search_legal_database(self, _query, _top_k):
            return []

        def answer(self, current_question, **kwargs):
            received["final"] = (current_question, kwargs)
            return {"answer": "Answer from final pipeline", "sources": []}

    class AgentSummary:
        document_context = "Facts extracted from the PDF."
        evidence_status = "not_evaluated"
        missing_information = []
        legal_intent_status = "not_evaluated"
        retrieval_attempted = False

    class Agent:
        def __init__(self, *_args):
            pass

        def invoke(self, request):
            received["agent"] = request
            return SimpleNamespace(
                retrieval_query=retrieval_query,
                retrieved_chunks=[],
                summary=AgentSummary(),
                scope_response=None,
            )

    monkeypatch.setattr(
        agent_orchestrator,
        "AgentRequest",
        lambda **kwargs: SimpleNamespace(**kwargs),
        raising=False,
    )
    monkeypatch.setattr(agent_orchestrator, "LegalAgent", Agent)
    monkeypatch.setattr(main, "_get_conversation_history", lambda *_args: [])
    monkeypatch.setattr(main, "_get_guardrails", lambda: Guardrails())
    monkeypatch.setattr(main, "_get_pipeline", lambda: Pipeline())
    monkeypatch.setattr(main, "_persist_chat_turn", lambda *_args: None)

    main.ask_legal_question(
        main.AskRequest(
            question=question,
            conversation_id=CONVERSATION_ID,
            document=main.PDFRequest(
                filename="notice.pdf",
                data_base64=__import__("base64").b64encode(pdf_bytes).decode("ascii"),
            ),
        ),
        user_id=USER_ID,
    )

    assert received["agent"].original_question == question
    assert received["agent"].pdf_bytes == pdf_bytes
    assert received["agent"].retrieval_query == retrieval_query
    assert received["final"][0] == question
    assert received["final"][1]["document_context"] == "Facts extracted from the PDF."
    if detected == "Malayalam":
        assert received["guardrail_inputs"] == [question, retrieval_query]
    else:
        assert received["guardrail_inputs"] == [question]


def test_blocked_input_does_not_call_pipeline_or_persist(monkeypatch):
    class Guardrails:
        def check_input(self, _question):
            return {"allowed": False}

    monkeypatch.setattr(main, "_get_conversation_history", lambda *_args: [])
    monkeypatch.setattr(main, "_get_guardrails", lambda: Guardrails())
    monkeypatch.setattr(
        main,
        "_get_pipeline",
        lambda: pytest.fail("pipeline must not run for blocked input"),
    )
    monkeypatch.setattr(
        main,
        "_persist_chat_turn",
        lambda *_args: pytest.fail("blocked input must not be persisted"),
    )

    with pytest.raises(main.HTTPException) as error:
        main.ask_legal_question(
            main.AskRequest(
                question="blocked question",
                conversation_id=CONVERSATION_ID,
            ),
            user_id=USER_ID,
        )

    assert error.value.status_code == 400


def test_authenticated_user_id_comes_from_verified_jwt_subject(monkeypatch):
    secret = "test-only-jwt-secret"
    token = jwt.encode(
        {
            "iss": "https://unit-test.supabase.co/auth/v1",
            "aud": "authenticated",
            "sub": str(USER_ID),
            "exp": 4_102_444_800,
        },
        secret,
        algorithm="HS256",
    )
    monkeypatch.setenv("SUPABASE_URL", "https://unit-test.supabase.co")
    monkeypatch.setenv("SUPABASE_JWT_ALGORITHM", "HS256")
    monkeypatch.setenv("SUPABASE_JWT_SECRET", secret)

    user_id = main.get_authenticated_user_id(
        SimpleNamespace(scheme="Bearer", credentials=token)
    )

    assert user_id == USER_ID


def test_expired_supabase_token_is_rejected(monkeypatch):
    secret = "test-only-jwt-secret"
    token = jwt.encode(
        {
            "iss": "https://unit-test.supabase.co/auth/v1",
            "aud": "authenticated",
            "sub": str(USER_ID),
            "exp": 1,
        },
        secret,
        algorithm="HS256",
    )
    monkeypatch.setenv("SUPABASE_URL", "https://unit-test.supabase.co")
    monkeypatch.setenv("SUPABASE_JWT_ALGORITHM", "HS256")
    monkeypatch.setenv("SUPABASE_JWT_SECRET", secret)

    with pytest.raises(main.HTTPException) as error:
        main.get_authenticated_user_id(
            SimpleNamespace(scheme="Bearer", credentials=token)
        )

    assert error.value.status_code == 401

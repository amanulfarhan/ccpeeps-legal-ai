import base64

import pytest

from services.document_analysis import analyzer as analyzer_module
from services.document_analysis.analyzer import DocumentAnalyzer
from services.document_analysis.prompts import DOCUMENT_ANALYSIS_PROMPT
from services.document_analysis.schemas import DocumentAnalysis
from services.rag.retrieval.prompts import LEGAL_SYSTEM_PROMPT


class _StructuredLLM:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def invoke(self, messages):
        self.calls.append(messages)
        return self.result


class _LLM:
    def __init__(self, result):
        self.structured = _StructuredLLM(result)
        self.schema = None
        self.method = None

    def with_structured_output(self, schema, *, method):
        self.schema = schema
        self.method = method
        return self.structured


def _analysis(*, status="accepted", retrieval_query="notice legal options"):
    return DocumentAnalysis(
        source_type="pdf",
        document_status=status,
        retrieval_query=retrieval_query,
        document_summary="Notice summary",
    )


def test_analyzer_uses_its_separate_prompt_and_passes_the_original_pdf(tmp_path):
    pdf = tmp_path / "notice.pdf"
    pdf_bytes = b"%PDF-1.7\nmock pdf bytes"
    pdf.write_bytes(pdf_bytes)
    llm = _LLM(_analysis())
    analyzer = DocumentAnalyzer(llm)

    result = analyzer.analyze_pdf(
        pdf,
        question="What options are described in this notice?",
    )

    assert llm.schema is DocumentAnalysis
    assert llm.method == "json_schema"
    assert result.retrieval_query == "notice legal options"
    messages = llm.structured.calls[0]
    assert messages[0].content == DOCUMENT_ANALYSIS_PROMPT
    assert DOCUMENT_ANALYSIS_PROMPT != LEGAL_SYSTEM_PROMPT
    assert "Treat the PDF" in DOCUMENT_ANALYSIS_PROMPT
    file_part = messages[1].content[0]
    assert base64.b64decode(file_part["data"]) == pdf_bytes


def test_analyzer_clears_retrieval_query_for_rejected_document(tmp_path):
    pdf = tmp_path / "notice.pdf"
    pdf.write_bytes(b"%PDF-1.7\nmock pdf bytes")
    analyzer = DocumentAnalyzer(_LLM(_analysis(status="rejected")))

    result = analyzer.analyze_pdf(pdf, question="Summarise this")

    assert result.document_status == "rejected"
    assert result.retrieval_query is None


def test_analysis_without_a_question_does_not_request_retrieval(tmp_path):
    pdf = tmp_path / "notice.pdf"
    pdf.write_bytes(b"%PDF-1.7\nmock pdf bytes")
    llm = _LLM(_analysis(retrieval_query="should be cleared"))
    analyzer = DocumentAnalyzer(llm)

    result = analyzer.analyze_pdf(pdf)

    assert result.retrieval_query is None
    assert "NO USER QUESTION" in llm.structured.calls[0][1].content[1]["text"]


@pytest.mark.parametrize(
    ("filename", "contents", "error"),
    [
        ("notice.txt", b"%PDF-1.7", ValueError),
        ("notice.pdf", b"not a PDF", ValueError),
        ("notice.pdf", b"", ValueError),
    ],
)
def test_analyzer_rejects_invalid_pdf_inputs(tmp_path, filename, contents, error):
    path = tmp_path / filename
    path.write_bytes(contents)
    llm = _LLM(_analysis())
    analyzer = DocumentAnalyzer(llm)

    with pytest.raises(error):
        analyzer.analyze_pdf(path)
    assert llm.structured.calls == []


def test_gemini_key_alias_is_passed_to_langchain_client(monkeypatch, tmp_path):
    captured = {}

    class FakeChatGoogleGenerativeAI:
        def __init__(self, **kwargs):
            captured.update(kwargs)

        def with_structured_output(self, schema, *, method):
            return _StructuredLLM(_analysis())

    monkeypatch.setattr(analyzer_module, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(
        analyzer_module, "ChatGoogleGenerativeAI", FakeChatGoogleGenerativeAI
    )
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)

    DocumentAnalyzer.from_env()

    assert captured["google_api_key"] == "test-key"

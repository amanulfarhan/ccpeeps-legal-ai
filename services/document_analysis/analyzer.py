
"""Gemini-powered legal PDF document analysis using LangChain."""

import os
import base64
from pathlib import Path

from dotenv import load_dotenv
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_core.messages import HumanMessage, SystemMessage

from services.document_analysis.prompts import DOCUMENT_ANALYSIS_PROMPT
from services.document_analysis.schemas import DocumentAnalysis


PROJECT_ROOT = Path(__file__).resolve().parents[2]


class DocumentAnalyzer:
    """Analyse uploaded PDFs using Gemini and structured Pydantic output."""

    def __init__(self, llm):
        self.llm = llm
        self.structured_llm = llm.with_structured_output(
            DocumentAnalysis,
            method="json_schema",
        )

    @classmethod
    def from_env(cls):
        """Initialize Gemini using the existing project environment."""

        load_dotenv(PROJECT_ROOT / ".env.local", override=False)
        load_dotenv(PROJECT_ROOT / ".env", override=False)

        api_key = (
            os.getenv("GOOGLE_API_KEY")
            or os.getenv("GEMINI_API_KEY")
        )

        if not api_key:
            raise ValueError(
                "GOOGLE_API_KEY or GEMINI_API_KEY is missing."
            )

        llm = ChatGoogleGenerativeAI(
            model=os.getenv("GEMINI_MODEL", "gemini-3.8-flash"),
            google_api_key=api_key,
            temperature=0.2,
            timeout=120,
            max_retries=1,
        )

        return cls(llm)

    def analyze_pdf(
        self,
        pdf_path: str | Path,
        question: str | None = None,
    ) -> DocumentAnalysis:
        """Analyse a PDF with an optional user question."""

        path = Path(pdf_path)

        if not path.exists() or not path.is_file():
            raise FileNotFoundError(f"PDF not found: {path}")

        if path.suffix.lower() != ".pdf":
            raise ValueError("Only PDF files are supported.")

        pdf_bytes = path.read_bytes()

        if not pdf_bytes:
            raise ValueError("The uploaded PDF is empty.")

        if not pdf_bytes.startswith(b"%PDF-"):
            raise ValueError("The uploaded file is not a valid PDF.")

        if question is not None:
            question = question.strip() or None

        if question:
            user_input = (
                f"USER QUESTION:\n{question}\n\n"
                "Analyse the document in the context of this question. "
                "Generate exactly one useful retrieval query."
            )
        else:
            user_input = (
                "NO USER QUESTION WAS PROVIDED.\n"
                "Analyse the document as a whole and generate a useful "
                "summary. Set retrieval_query to null."
            )

        pdf_base64 = base64.b64encode(pdf_bytes).decode("utf-8")

        messages = [
            SystemMessage(content=DOCUMENT_ANALYSIS_PROMPT),
            HumanMessage(
                content=[
                    {
                        "type": "file",
                        "source_type": "base64",
                        "mime_type": "application/pdf",
                        "data": pdf_base64,
                    },
                    {
                        "type": "text",
                        "text": user_input,
                    },
                ]
            ),
        ]

        analysis = self.structured_llm.invoke(messages)

        if not isinstance(analysis, DocumentAnalysis):
            analysis = DocumentAnalysis.model_validate(analysis)

        # Enforce application-level consistency.
        if analysis.document_status != "accepted":
            analysis.retrieval_query = None

        elif question is None:
            analysis.retrieval_query = None

        elif not analysis.retrieval_query:
            raise ValueError(
                "Gemini did not generate a retrieval query "
                "for the supplied question."
            )

        return analysis

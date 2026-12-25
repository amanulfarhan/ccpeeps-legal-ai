"""FastAPI entry point for the authenticated Legal AI RAG service."""

from __future__ import annotations

import base64
import binascii
from io import BytesIO
from contextlib import asynccontextmanager
import json
import logging
import os
from pathlib import Path
from threading import Lock
from typing import Literal
from uuid import UUID

import jwt
from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, field_validator, model_validator
from dotenv import load_dotenv

from services.guardrails.guardrails_service import GuardrailsService


logger = logging.getLogger(__name__)

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(_PROJECT_ROOT / ".env.local", override=False)
load_dotenv(_PROJECT_ROOT / ".env", override=False)

_pipeline = None
_pipeline_init_lock = Lock()
_converter = None
_converter_init_lock = Lock()
_answer_lock = Lock()

_guardrails = None
_guardrails_init_lock = Lock()
_guardrails_check_lock = Lock()

_bearer_scheme = HTTPBearer(auto_error=False)
_jwks_client = None
_jwks_client_lock = Lock()
_ASYMMETRIC_JWT_ALGORITHMS = {"ES256", "RS256"}


class PDFRequest(BaseModel):
    """Inline request-bound PDF bytes; no path or remote URI is accepted."""

    filename: str = Field(min_length=1, max_length=255)
    mime_type: Literal["application/pdf"] = "application/pdf"
    data_base64: str = Field(min_length=1, max_length=14_000_000)

    @field_validator("filename")
    @classmethod
    def filename_is_a_basename(cls, value: str) -> str:
        if "/" in value or "\\" in value or value in {".", ".."}:
            raise ValueError("PDF filename must not contain a path.")
        if not value.lower().endswith(".pdf"):
            raise ValueError("PDF filename must end with .pdf.")
        return value

    @field_validator("data_base64")
    @classmethod
    def validate_pdf_base64(cls, value: str) -> str:
        try:
            pdf_bytes = base64.b64decode(value, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError("PDF content must be valid base64.") from exc
        if len(pdf_bytes) > 10 * 1024 * 1024:
            raise ValueError("PDF must be 10 MB or smaller.")
        if not pdf_bytes.startswith(b"%PDF-"):
            raise ValueError("Uploaded content is not a valid PDF.")
        try:
            import pymupdf

            with pymupdf.open(stream=pdf_bytes, filetype="pdf") as document:
                if document.page_count < 1 or getattr(document, "is_repaired", False):
                    raise ValueError("Uploaded PDF is empty or malformed.")
                if document.needs_pass:
                    raise ValueError("Password-protected PDFs are not supported.")
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError("Uploaded content is not a readable PDF.") from exc
        return value

    def decoded_bytes(self) -> bytes:
        return base64.b64decode(self.data_base64, validate=True)


_SUPPORTED_ATTACHMENT_TYPES = {
    "application/pdf",
    "image/jpeg", "image/png", "image/webp", "image/gif",
    "audio/mpeg", "audio/wav", "audio/x-wav", "audio/ogg", "audio/flac",
    "audio/aac", "audio/mp4", "audio/webm",
    "video/mp4", "video/webm", "video/quicktime",
    "text/plain", "text/markdown", "text/csv", "application/json",
}
_MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024
_MAX_TOTAL_ATTACHMENT_BYTES = 10 * 1024 * 1024


class AttachmentRequest(BaseModel):
    """Validated, request-bound media bytes passed to Gemini."""

    filename: str = Field(min_length=1, max_length=255)
    mime_type: str = Field(min_length=1, max_length=100)
    data_base64: str = Field(min_length=1, max_length=14_000_000)

    @field_validator("filename")
    @classmethod
    def filename_is_a_basename(cls, value: str) -> str:
        if "/" in value or "\\" in value or value in {".", ".."}:
            raise ValueError("Attachment filename must not contain a path.")
        return value

    @field_validator("mime_type")
    @classmethod
    def mime_type_is_supported(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in _SUPPORTED_ATTACHMENT_TYPES:
            raise ValueError("This attachment type is not supported.")
        return normalized

    @field_validator("data_base64")
    @classmethod
    def base64_is_valid_and_bounded(cls, value: str) -> str:
        try:
            contents = base64.b64decode(value, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError("Attachment content must be valid base64.") from exc
        if not contents:
            raise ValueError("The selected attachment is empty.")
        if len(contents) > _MAX_ATTACHMENT_BYTES:
            raise ValueError("Each attachment must be 10 MB or smaller.")
        return value

    @model_validator(mode="after")
    def validate_content_matches_type(self):
        contents = self.decoded_bytes()
        if self.mime_type == "application/pdf":
            PDFRequest(
                filename=self.filename,
                mime_type="application/pdf",
                data_base64=self.data_base64,
            )
        elif self.mime_type.startswith("image/"):
            try:
                from PIL import Image

                with Image.open(BytesIO(contents)) as image:
                    actual = Image.MIME.get(image.format)
                    image.verify()
                if actual != self.mime_type:
                    raise ValueError("Attachment content does not match its image type.")
            except ValueError:
                raise
            except Exception as exc:
                raise ValueError("The selected image is not readable.") from exc
        elif self.mime_type.startswith("text/") or self.mime_type == "application/json":
            try:
                contents.decode("utf-8-sig")
            except UnicodeDecodeError as exc:
                raise ValueError("Text attachments must use UTF-8 encoding.") from exc
        return self

    def decoded_bytes(self) -> bytes:
        return base64.b64decode(self.data_base64, validate=True)


class AskRequest(BaseModel):
    question: str | None = Field(default=None, min_length=1, max_length=4000)
    response_language: Literal["English", "Malayalam"] = "English"
    conversation_id: UUID
    document: PDFRequest | None = None
    attachments: list[AttachmentRequest] = Field(default_factory=list, max_length=5)

    @model_validator(mode="after")
    def require_question_or_document(self):
        if (
            not (self.question and self.question.strip())
            and self.document is None
            and not self.attachments
        ):
            raise ValueError("A question or an attachment is required.")
        if len(self.attachments) + int(self.document is not None) > 5:
            raise ValueError("You can attach up to 5 files.")
        total_bytes = sum(len(item.decoded_bytes()) for item in self.attachments)
        if self.document is not None:
            total_bytes += len(self.document.decoded_bytes())
        if total_bytes > _MAX_TOTAL_ATTACHMENT_BYTES:
            raise ValueError("Attachments must total 10 MB or less.")
        return self


def get_authenticated_user_id(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
) -> UUID:
    """Verify Supabase JWT and return the authenticated user UUID."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=401,
            detail="Bearer access token required.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    supabase_url = (
        os.getenv("SUPABASE_URL")
        or os.getenv("NEXT_PUBLIC_SUPABASE_URL", "")
    ).rstrip("/")
    algorithm = os.getenv("SUPABASE_JWT_ALGORITHM", "").upper()

    if not supabase_url or algorithm not in (_ASYMMETRIC_JWT_ALGORITHMS | {"HS256"}):
        raise HTTPException(
            status_code=503,
            detail="Supabase JWT verification is not configured.",
        )

    token = credentials.credentials
    try:
        header = jwt.get_unverified_header(token)
    except jwt.InvalidTokenError as exc:
        raise HTTPException(
            status_code=401, detail="Invalid access token.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    if header.get("alg") != algorithm:
        raise HTTPException(
            status_code=401, detail="Invalid access token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        if algorithm == "HS256":
            signing_key = os.getenv("SUPABASE_JWT_SECRET")
            if not signing_key:
                raise HTTPException(
                    status_code=503,
                    detail="HS256 JWT verification is not configured.",
                )
        else:
            global _jwks_client
            if _jwks_client is None:
                with _jwks_client_lock:
                    if _jwks_client is None:
                        _jwks_client = jwt.PyJWKClient(
                            f"{supabase_url}/auth/v1/.well-known/jwks.json",
                            cache_keys=True,
                        )
            signing_key = _jwks_client.get_signing_key_from_jwt(token).key

        claims = jwt.decode(
            token,
            signing_key,
            algorithms=[algorithm],
            audience="authenticated",
            issuer=f"{supabase_url}/auth/v1",
            options={"require": ["exp", "iss", "sub", "aud"]},
        )
        return UUID(claims["sub"])
    except HTTPException:
        raise
    except (jwt.InvalidTokenError, ValueError, KeyError) as exc:
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired access token.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    except Exception as exc:
        logger.warning(
            "Supabase JWT verification unavailable: %s", type(exc).__name__
        )
        raise HTTPException(
            status_code=503, detail="Could not verify access token."
        ) from exc


def _get_conversation_history(
    conversation_id: UUID,
    user_id: UUID,
    current_question: str,
) -> list[dict[str, str]]:
    """Verify ownership and return at most three complete previous Q&A pairs."""
    database_url = os.getenv("SUPABASE_DB_URL") or os.getenv("DATABASE_URL")
    if not database_url:
        raise HTTPException(
            status_code=503, detail="Conversation database is not configured."
        )

    try:
        import psycopg

        with psycopg.connect(database_url) as connection:
            ownership = connection.execute(
                """
                SELECT 1 FROM public.conversations
                WHERE id = %s AND user_id = %s
                """,
                (conversation_id, user_id),
            ).fetchone()
            if ownership is None:
                raise HTTPException(
                    status_code=404, detail="Conversation not found."
                )

            pairs = connection.execute(
                """
                WITH ordered_messages AS (
                    SELECT role, content, created_at, id,
                           lag(role) OVER (ORDER BY created_at, id) AS previous_role,
                           lag(content) OVER (ORDER BY created_at, id) AS previous_content
                    FROM public.chat_messages
                    WHERE conversation_id = %s AND user_id = %s
                ), complete_pairs AS (
                    SELECT previous_content AS user_content,
                           content AS assistant_content, created_at, id
                    FROM ordered_messages
                    WHERE role = 'assistant' AND previous_role = 'user'
                    ORDER BY created_at DESC, id DESC
                    LIMIT 4
                )
                SELECT user_content, assistant_content
                FROM complete_pairs
                ORDER BY created_at DESC, id DESC
                """,
                (conversation_id, user_id),
            ).fetchall()

        # Results are newest first. If an older frontend already saved this
        # request as a complete pair, remove it before selecting prior context.
        normalized_question = current_question.strip().casefold()
        if pairs and str(pairs[0][0] or "").strip().casefold() == normalized_question:
            pairs.pop(0)
        pairs.reverse()
        return [
            turn
            for user_content, assistant_content in pairs[-3:]
            for turn in (
                {"role": "user", "content": user_content},
                {"role": "assistant", "content": assistant_content},
            )
        ]

    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Conversation history retrieval failed")
        raise HTTPException(
            status_code=503,
            detail="Could not retrieve conversation history.",
        ) from exc


def _persist_chat_turn(
    conversation_id: UUID,
    user_id: UUID,
    question: str,
    answer: str,
    sources: list[dict],
) -> None:
    """Atomically save a successful Q&A turn and refresh its conversation."""
    database_url = os.getenv("SUPABASE_DB_URL") or os.getenv("DATABASE_URL")
    if not database_url:
        raise HTTPException(
            status_code=503, detail="Conversation database is not configured."
        )

    sources_json = json.dumps(sources, ensure_ascii=False, default=str)
    try:
        import psycopg

        # psycopg commits on normal connection-context exit and rolls back if
        # an exception escapes; the timestamp and both messages share it.
        with psycopg.connect(database_url) as connection:
            owned = connection.execute(
                """
                UPDATE public.conversations
                SET updated_at = clock_timestamp()
                WHERE id = %s AND user_id = %s
                RETURNING id
                """,
                (conversation_id, user_id),
            ).fetchone()
            if owned is None:
                raise HTTPException(
                    status_code=404, detail="Conversation not found."
                )

            user_row = connection.execute(
                """
                INSERT INTO public.chat_messages
                    (conversation_id, user_id, role, content, created_at)
                VALUES (%s, %s, 'user', %s, clock_timestamp())
                RETURNING created_at
                """,
                (conversation_id, user_id, question),
            ).fetchone()
            if user_row is None:
                raise RuntimeError("User message insert returned no timestamp.")

            connection.execute(
                """
                INSERT INTO public.chat_messages
                    (conversation_id, user_id, role, content, sources, created_at)
                VALUES (
                    %s, %s, 'assistant', %s, %s::jsonb,
                    GREATEST(clock_timestamp(), %s + interval '1 microsecond')
                )
                """,
                (
                    conversation_id,
                    user_id,
                    answer,
                    sources_json,
                    user_row[0],
                ),
            )
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Chat message persistence failed")
        raise HTTPException(
            status_code=503, detail="The answer could not be saved."
        ) from exc


def _get_pipeline():
    """Initialize the Legal RAG pipeline once per process."""
    global _pipeline
    if _pipeline is None:
        with _pipeline_init_lock:
            if _pipeline is None:
                from services.rag.retrieval.legal_qa import LegalQAPipeline
                _pipeline = LegalQAPipeline.from_env(top_k=5)
    return _pipeline


def _get_ipc_bns_converter():
    """Initialize the exact IPC/BNS lookup only when the agent calls it."""
    global _converter
    if _converter is None:
        with _converter_init_lock:
            if _converter is None:
                from services.rag.retrieval.ipc_bns_conversion import IPCBNSConversionService
                _converter = IPCBNSConversionService.from_env()
    return _converter


def _convert_ipc_bns_section(
    section_reference: str,
    *,
    direction: str,
    response_language: str,
) -> dict:
    return _get_ipc_bns_converter().convert(
        section_reference,
        direction=direction,
        response_language=response_language,
    )


def _conversion_tool_context(results: list[dict]) -> str | None:
    if not results:
        return None
    compact_results = [
        {
            "direction": result.get("direction"),
            "input_section": result.get("input_section"),
            "mapping_found": result.get("mapping_found"),
            "mapping_rows": result.get("mapping_rows", []),
            "answer": result.get("answer"),
        }
        for result in results
    ]
    return json.dumps(compact_results, ensure_ascii=False, default=str)


def _conversion_tool_sources(results: list[dict]) -> list[dict]:
    sources: list[dict] = []
    seen: set[tuple[str, str, str]] = set()
    for result in results:
        for act_key in ("ipc_provisions", "bns_provisions"):
            for provision in result.get(act_key, []):
                content = provision.get("content")
                if not isinstance(content, str) or not content.strip():
                    continue
                act = str(provision.get("act") or act_key.split("_")[0]).upper()
                section = str(provision.get("section_number") or "")
                source_url = str(provision.get("source_url") or "")
                identity = (act, section, source_url)
                if identity in seen:
                    continue
                seen.add(identity)
                sources.append({
                    "title": provision.get("document_title") or f"{act} Section {section}",
                    "document_title": provision.get("document_title"),
                    "source_url": provision.get("source_url"),
                    "section_number": section,
                    "section_title": provision.get("title"),
                    "page_number": provision.get("page_number"),
                    "end_page": provision.get("end_page"),
                    "content": content,
                    "jurisdiction": "India",
                })
    return sources


def _get_guardrails():
    """Initialize the guardrails service once per process."""
    global _guardrails
    if _guardrails is None:
        with _guardrails_init_lock:
            if _guardrails is None:
                _guardrails = GuardrailsService()
    return _guardrails


@asynccontextmanager
async def lifespan(_app: FastAPI):
    yield
    if _pipeline is not None:
        _pipeline.close()
    if _converter is not None:
        _converter.close()


app = FastAPI(
    title="CCpeeps Legal AI - RAG Service",
    description="Backend service for legal document ingestion and retrieval.",
    version="0.1.0",
    lifespan=lifespan,
)


@app.get("/")
def root():
    return {"message": "Legal AI backend is running"}


@app.get("/health")
def health_check():
    return {"status": "ok", "message": "backend is running"}


@app.get("/api/health")
def rag_health_check():
    return {"status": "ok", "service": "legal-rag"}


@app.post("/api/ask")
def ask_legal_question(
    payload: AskRequest,
    user_id: UUID = Depends(get_authenticated_user_id),
):
    """Authenticate, orchestrate tools, generate the final answer, and persist."""
    question = payload.question.strip() if payload.question else None
    if question == "":
        question = None
    final_query = question or "Describe or summarize the uploaded attachment."

    try:
        history = _get_conversation_history(
            payload.conversation_id, user_id, question or ""
        )

        if question is not None:
            guardrails = _get_guardrails()
            with _guardrails_check_lock:
                original_validation = guardrails.check_input(question)
            if (
                not isinstance(original_validation, dict)
                or not original_validation.get("allowed", False)
            ):
                raise HTTPException(
                    status_code=400,
                    detail=(
                        "Your message was blocked because it appears "
                        "to contain a prompt injection or jailbreak attempt."
                    ),
                )

        pipeline = _get_pipeline()
        from services.agent.orchestrator import AgentRequest, LegalAgent

        with _answer_lock:
            if question is not None:
                detected_language, retrieval_query = pipeline.prepare_retrieval_query(
                    question
                )
                if (
                    detected_language == "Malayalam"
                    and retrieval_query.casefold() != question.casefold()
                ):
                    with _guardrails_check_lock:
                        translated_validation = guardrails.check_input(retrieval_query)
                    if (
                        not isinstance(translated_validation, dict)
                        or not translated_validation.get("allowed", False)
                    ):
                        raise HTTPException(
                            status_code=400,
                            detail="The translated retrieval query did not pass input checks.",
                        )
            else:
                detected_language, retrieval_query = None, None

            attachments = [
                {
                    "filename": attachment.filename,
                    "mime_type": attachment.mime_type,
                    "data": attachment.decoded_bytes(),
                }
                for attachment in payload.attachments
            ]
            if payload.document is not None:
                attachments.append({
                    "filename": payload.document.filename,
                    "mime_type": payload.document.mime_type,
                    "data": payload.document.decoded_bytes(),
                })

            agent_result = LegalAgent(
                pipeline.llm,
                pipeline.search_legal_database,
                conversion_fn=_convert_ipc_bns_section,
            ).invoke(
                AgentRequest(
                    original_question=question,
                    conversation_history=history,
                    detected_language=detected_language,
                    retrieval_query=retrieval_query,
                    response_language=payload.response_language,
                    attachments=attachments,
                )
            )

            if agent_result.scope_response is not None:
                answer_result = {
                    "answer": agent_result.scope_response,
                    "sources": [],
                }
            else:
                answer_result = pipeline.answer(
                    final_query,
                    response_language=payload.response_language,
                    history=history,
                    prepared_retrieval_query=agent_result.retrieval_query,
                    retrieved_chunks=agent_result.retrieved_chunks,
                    document_context=agent_result.summary.document_context or None,
                    evidence_status=agent_result.summary.evidence_status,
                    missing_information=agent_result.summary.missing_information,
                    legal_intent_status=agent_result.summary.legal_intent_status,
                    retrieval_attempted=agent_result.summary.retrieval_attempted,
                    tool_context=_conversion_tool_context(agent_result.conversion_results),
                    tool_sources=_conversion_tool_sources(agent_result.conversion_results),
                )

        from services.agent.validation import validate_final_answer

        try:
            validated_answer = validate_final_answer(answer_result)
        except ValueError as exc:
            logger.warning("Final answer rejected by output guardrail: %s", exc)
            validated_answer = {
                "answer": (
                    "I couldn't return this answer because it did not pass the "
                    "final source and citation checks. Please try asking again."
                ),
                "sources": [],
            }

        output_validation = None
        try:
            with _guardrails_check_lock:
                output_validation = _get_guardrails().check_output(
                    validated_answer["answer"]
                )
        except Exception:
            logger.exception("NeMo output guardrail failed")

        if (
            not isinstance(output_validation, dict)
            or not output_validation.get("allowed", False)
        ):
            logger.warning(
                "Final answer rejected by NeMo output rail: %s",
                output_validation.get("triggered_rail")
                if isinstance(output_validation, dict)
                else "check_failed",
            )
            validated_answer = {
                "answer": (
                    "I couldn't return this answer because it did not pass "
                    "the output safety check. Please try asking again."
                ),
                "sources": [],
            }

        answer = validated_answer["answer"]
        sources = validated_answer["sources"]

        _persist_chat_turn(
            payload.conversation_id,
            user_id,
            question or "Uploaded attachments: " + ", ".join(
                attachment["filename"] for attachment in attachments
            ),
            answer,
            sources,
        )

        return {"answer": answer, "sources": sources}

    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Legal Q&A request failed")
        raise HTTPException(
            status_code=503,
            detail=(
                "The legal assistant could not process this question. "
                "Check that the RAG backend, database, and model "
                "credentials are available."
            ),
        ) from exc

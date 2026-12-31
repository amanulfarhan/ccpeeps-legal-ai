
from typing import Literal

from pydantic import BaseModel, Field


class DocumentAnalysis(BaseModel):
    source_type: Literal["pdf", "image", "audio", "video"]

    document_status: Literal[
        "accepted",
        "rejected",
        "uncertain",
    ]

    document_type: str = ""
    jurisdiction: str = ""

    rejection_reason: str | None = None

    document_summary: str = ""

    important_facts: list[str] = Field(
        default_factory=list
    )

    legal_provisions: list[str] = Field(
        default_factory=list
    )

    legal_issues: list[str] = Field(
        default_factory=list
    )

    key_information_for_grounding: list[str] = Field(
        default_factory=list
    )

    retrieval_query: str | None = None

    uncertainties: list[str] = Field(
        default_factory=list
    )

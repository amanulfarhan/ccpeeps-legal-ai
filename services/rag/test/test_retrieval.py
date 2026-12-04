from services.rag.retrieval.legal_qa import LegalQAPipeline, _LEGAL_SYSTEM_PROMPT
from services.rag.retrieval.retrieval import (
    LegalRetriever,
    _or_terms_query,
    _query_scope,
    _topic_stem,
)


def _chunk(section, title="Bharatiya Nagarik Suraksha Sanhita 2023", content=None, index=None):
    section_titles = {
        35: "When police may arrest without warrant",
        36: "Procedure of arrest and duties of officer making arrest",
        47: "Person arrested to be informed of grounds of arrest and right to bail",
        48: "Obligation to inform about arrest to relative or friend",
        82: "Procedure on arrest of person against whom warrant issued",
        174: "Information as to non-cognizable cases and investigation of such cases",
        187: "Procedure when investigation cannot be completed in twenty-four hours",
        482: "Direction for grant of bail to person apprehending arrest",
    }
    section_content = {
        35: "An officer making an arrest may receive information about a cognizable offence.",
        36: "The officer shall inform the arrested person of the right to have a relative or friend informed.",
        47: "The arrested person shall be informed of the grounds of arrest and right to bail.",
        48: "The arrest and place held shall be informed to relatives, friends, or nominated persons.",
        82: "For a warrant arrest, information about the arrest and place held goes to designated officers.",
        174: "Information is given to an officer; the informant is referred to a Magistrate.",
        187: "A person is arrested and the officer making the investigation sends information to a Magistrate.",
        482: "A person apprehending arrest may apply for anticipatory bail.",
    }
    return {
        "document_id": "bnss-id",
        "chunk_index": index if index is not None else int(section),
        "section_number": str(section),
        "section_title": section_titles.get(int(section), f"Section {section}"),
        "title": title,
        "content": content or section_content.get(int(section), f"Section {section} statutory text."),
    }


class _Embedder:
    def embed_query(self, _query):
        return [1.0] * 1024


def _retriever(semantic, keyword):
    retriever = LegalRetriever(object(), _Embedder())
    retriever._semantic_candidates = lambda _vector, _limit: semantic
    retriever._keyword_candidates = lambda _query, _limit: keyword
    return retriever


def test_exact_bnss_section_is_prioritized_but_related_sections_remain():
    section_82 = _chunk(82, index=82)
    section_48 = _chunk(48, index=48)
    section_36 = _chunk(36, index=36)
    section_47 = _chunk(47, index=47)
    section_482 = _chunk(482, index=482)
    section_35 = _chunk(35, index=35)
    section_174 = _chunk(174, index=174)
    section_187 = _chunk(187, index=187)
    unrelated_act = _chunk(
        48, title="Copyright Act 1957",
        content="Arrest and place held information is given to a relative or friend.", index=500,
    )
    for item, distance in ((section_48, 0.307), (section_47, 0.381),
                           (section_82, 0.431), (section_36, 0.437),
                           (section_482, 0.433), (section_174, 0.458),
                           (section_187, 0.476), (unrelated_act, 0.35)):
        item["vector_distance"] = distance
    section_35.pop("vector_distance", None)  # keyword-only weak candidate
    results = _retriever(
        [section_48, section_47, section_82, section_482, section_36,
         section_174, section_187, section_35, unrelated_act], []
    ).hybrid_search(
        "Under BNSS Section 48, who must be informed about an arrested person's arrest and where they are being held?",
        top_k=3,
    )
    assert [row["section_number"] for row in results] == ["48", "47", "36"]
    assert all(row["title"].startswith("Bharatiya") for row in results)


def test_narrow_act_section_query_prioritizes_the_cited_section():
    query = "BNSS Section 48(2): must police inform an arrested person of this right?"
    assert _query_scope(query) == (
        "48", "bharatiya nagarik suraksha sanhita"
    )
    exact, close, weak = _chunk(48), _chunk(47), _chunk(82)
    exact["vector_distance"], close["vector_distance"], weak["vector_distance"] = 0.30, 0.36, 0.44
    results = _retriever([weak, close, exact], []).hybrid_search(query, top_k=3)
    assert [row["section_number"] for row in results] == ["48", "47"]


def test_broad_arrest_rights_query_keeps_rrf_order_without_section_filter():
    section_47 = _chunk(47, index=47)
    section_48 = _chunk(48, index=48)
    section_36 = _chunk(36, index=36)
    results = _retriever([section_47, section_48, section_36], []).hybrid_search(
        "What rights does an arrested person have?", top_k=3
    )
    assert [row["section_number"] for row in results] == ["47", "48", "36"]


def test_keyword_fallback_builds_or_terms_without_common_question_words():
    fallback = _or_terms_query(
        "Under BNSS Section 48, who must be informed about an arrested person's arrest?"
    )
    assert fallback.startswith("(bnss & 48) | (48 & informed)")
    assert "(48 & arrest)" in fallback
    assert "section" not in fallback
    assert _topic_stem("relatives") == "relative"
    assert _topic_stem("relating") == "relating"


def test_exact_duplicate_passages_are_removed_but_distinct_sections_remain():
    first = _chunk(48, content="  Same   provision text. ", index=1)
    duplicate = _chunk(48, content="same provision text.", index=2)
    related = _chunk(47, content="Different provision text.", index=3)
    results = _retriever([first, duplicate, related], []).hybrid_search(
        "What rights does an arrested person have under BNSS?", top_k=5
    )
    assert [row["content"].strip() for row in results] == [
        "Same   provision text.", "Different provision text."
    ]


class _NoEvidenceRetriever:
    def hybrid_search(self, *_args, **_kwargs):
        return []


class _FailIfCalled:
    def invoke(self, _messages):
        raise AssertionError("The generator must not run without retrieved evidence.")


def test_insufficient_retrieved_evidence_returns_no_claims_or_citations():
    pipeline = LegalQAPipeline(_NoEvidenceRetriever(), _FailIfCalled())
    result = pipeline.answer("What exact penalty applies under an unknown Act section?")
    assert result["sources"] == []
    assert "could not find relevant chunks" in result["answer"].lower()


def test_generation_instructions_require_concision_and_explicit_evidence_limits():
    assert "2–4 concise sentences" in _LEGAL_SYSTEM_PROMPT
    assert "If the passages do not answer the question" in _LEGAL_SYSTEM_PROMPT
    assert "Do not invent facts, rules, exceptions" in _LEGAL_SYSTEM_PROMPT
    assert "short everyday hypothetical" not in _LEGAL_SYSTEM_PROMPT


def test_context_source_labels_follow_the_final_source_order():
    context = LegalQAPipeline._format_context([_chunk(48), _chunk(47)])
    assert context.index("[S1:") < context.index("[S2:")

"""Database-side hybrid retrieval for the legal_chunks pgvector table.

Only the top semantic and keyword candidates are transferred to Python. Vector
nearest-neighbour search is delegated to PostgreSQL so an existing HNSW index
can be used; ranked lists are fused with reciprocal rank fusion (RRF).
"""

from __future__ import annotations

import math
import re
from typing import Any, Callable


_RESULT_COLUMNS = (
    "document_id", "chunk_index", "section_number", "section_title",
    "subsection_number", "clause", "chapter", "page_number", "end_page",
    "content", "title", "citation", "document_type", "jurisdiction",
    "source_url",
)

_QUERY_STOP_WORDS = {
    "a", "about", "an", "and", "are", "as", "at", "be", "by", "can",
    "did", "do", "does", "for", "from", "how", "i", "in", "is", "it",
    "must", "of", "on", "or", "person", "section", "the", "their", "them", "there",
    "they", "to", "under", "was", "what", "when", "where", "who", "with",
}
_ACT_NAMES = {
    "bnss": "bharatiya nagarik suraksha sanhita",
    "bns": "bharatiya nyaya sanhita",
    "bsa": "bharatiya sakshya adhiniyam",
}
_SECTION_REFERENCE = re.compile(r"\b(?:section|sec\.?|s\.?)\s*(\d+[A-Za-z]?)\b", re.I)
_SCOPED_DISTANCE_MARGIN = 0.08
_TOPIC_STOP_WORDS = _QUERY_STOP_WORDS | {"being"}
_GENERIC_SECTION_TITLE_TERMS = _TOPIC_STOP_WORDS | {
    "act", "arrest", "chapter", "court", "making", "officer", "person", "police",
    "provision", "procedure", "section", "under",
}


def _query_scope(query: str) -> tuple[str | None, str | None]:
    """Extract only explicit Act and section references for a ranking preference."""
    normalized = re.sub(r"[^a-z0-9]+", " ", query.casefold()).strip()
    section = _SECTION_REFERENCE.search(query)
    if section is None:
        # Also accept the common compact form “BNSS 48”.
        section = re.search(r"\b(?:bnss|bns|bsa)\s+(\d+[a-z]?)\b", query, re.I)
    act_name = next(
        (name for alias, name in _ACT_NAMES.items() if re.search(rf"\b{alias}\b", query, re.I)),
        None,
    )
    if act_name is None:
        act_name = next((name for name in _ACT_NAMES.values() if name in normalized), None)
    return (section.group(1).casefold() if section else None, act_name)


def _or_terms_query(query: str) -> str:
    """Build a safe fallback that requires two informative terms when possible."""
    terms = []
    for term in re.findall(r"[A-Za-z0-9]+", query):
        folded = term.casefold()
        if len(folded) < 2 or folded in _QUERY_STOP_WORDS or folded in terms:
            continue
        terms.append(folded)
    terms = terms[:10]
    if len(terms) < 2:
        return terms[0] if terms else ""
    # Pairwise AND clauses prevent a single common word such as "arrest" from
    # filling the keyword candidate list, while OR keeps paraphrases recallable.
    pairs = [(terms[index], terms[index + 1]) for index in range(len(terms) - 1)]
    pairs.extend(
        (terms[left], terms[right])
        for left in range(len(terms))
        for right in range(left + 2, len(terms))
    )
    return " | ".join(f"({left} & {right})" for left, right in pairs)


def _normalized_title(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value or "").casefold()).strip()


def _title_topic_terms(value: Any) -> set[str]:
    return {
        _topic_stem(term) for term in re.findall(r"[a-z0-9]+", _normalized_title(value))
        if len(term) > 3 and term not in _GENERIC_SECTION_TITLE_TERMS and not term.isdigit()
    }


def _topic_stem(term: str) -> str:
    if term.startswith("inform"):
        return "inform"
    if term.startswith("arrest"):
        return "arrest"
    if term.startswith("relativ"):
        return "relative"
    if term.startswith("friend"):
        return "friend"
    if term in {"held", "hold", "holding"}:
        return "held"
    return term


def _query_topic_terms(value: str) -> set[str]:
    return {
        _topic_stem(term) for term in re.findall(r"[a-z0-9]+", _normalized_title(value))
        if len(term) > 3 and term not in _GENERIC_SECTION_TITLE_TERMS and not term.isdigit()
    }


def _topic_overlap_count(anchor_terms: set[str], text: Any) -> int:
    content_terms = {
        _topic_stem(term) for term in re.findall(r"[a-z0-9]+", _normalized_title(text))
    }
    return len(anchor_terms & content_terms)


# Candidate generation combines semantic and keyword search before ranking and source metadata shaping.
class LegalRetriever:
    """Hybrid retriever that queries pgvector and PostgreSQL full-text search.

    Args:
        connection: Open psycopg connection to the database holding
            ``public.legal_chunks`` and ``public.legal_documents``.
        embedder: Object exposing ``embed_query(text)``. Use the same BGE-M3
            model used to create the stored 1024-dimensional chunk vectors.

    The connection is borrowed, not closed by this class. The keyword query
    uses PostgreSQL's ``simple`` text configuration to retain legal terms and
    identifiers such as section numbers.
    """

    def __init__(self, connection, embedder, *, progress_callback: Callable[[str], None] | None = None):
        if connection is None:
            raise ValueError("A PostgreSQL connection is required.")
        if not callable(getattr(embedder, "embed_query", None)):
            raise ValueError("embedder must provide embed_query(text).")
        self.connection = connection
        self.embedder = embedder
        self.progress_callback = progress_callback

    def _report_progress(self, message: str) -> None:
        if self.progress_callback is not None:
            self.progress_callback(message)

    @staticmethod
    def _as_dicts(cursor, rows) -> list[dict[str, Any]]:
        if not rows:
            return []
        if isinstance(rows[0], dict):
            return [dict(row) for row in rows]
        names = [column.name if hasattr(column, "name") else column[0]
                 for column in cursor.description]
        return [dict(zip(names, row)) for row in rows]

    @staticmethod
    def _vector_literal(vector) -> str:
        values = [float(value) for value in vector]
        if len(values) != 1024:
            raise ValueError(f"Expected a 1024-dimensional BGE-M3 query vector, got {len(values)}.")
        if not all(math.isfinite(value) for value in values):
            raise ValueError("Query embedding contains a non-finite value.")
        if not any(values):
            raise ValueError("Query embedding is a zero vector.")
        return "[" + ",".join(str(value) for value in values) + "]"

    def _semantic_candidates(self, vector: str, limit: int) -> list[dict[str, Any]]:
        sql = """
            SELECT c.document_id, c.chunk_index, c.section_number,
                   c.section_title, c.subsection_number, c.clause, c.chapter,
                   c.page_number, c.end_page, c.content,
                   d.title, d.citation, d.document_type, d.jurisdiction,
                   d.source_url, (c.embedding <=> %s::vector) AS vector_distance
            FROM public.legal_chunks AS c
            LEFT JOIN public.legal_documents AS d ON d.id = c.document_id
            ORDER BY c.embedding <=> %s::vector
            LIMIT %s
        """
        with self.connection.cursor() as cursor:
            cursor.execute(sql, (vector, vector, limit))
            return self._as_dicts(cursor, cursor.fetchall())

    def _keyword_candidates(self, query: str, limit: int) -> list[dict[str, Any]]:
        section, act_name = _query_scope(query)
        relaxed_query = _or_terms_query(query) or query
        sql = """
            WITH q AS (
                SELECT websearch_to_tsquery('simple', %s) AS strict_query,
                       to_tsquery('simple', %s) AS relaxed_query
            ), searchable AS (
                SELECT c.document_id, c.chunk_index, c.section_number,
                       c.section_title, c.subsection_number, c.clause, c.chapter,
                       c.page_number, c.end_page, c.content,
                       d.title, d.citation, d.document_type, d.jurisdiction,
                       d.source_url,
                       to_tsvector('simple', concat_ws(' ', c.content,
                           c.section_number::text, c.section_title, d.title,
                           CASE
                               WHEN lower(coalesce(d.title, '')) LIKE '%%bharatiya%%nagarik%%suraksha%%sanhita%%' THEN 'BNSS'
                               WHEN lower(coalesce(d.title, '')) LIKE '%%bharatiya%%nyaya%%sanhita%%' THEN 'BNS'
                               WHEN lower(coalesce(d.title, '')) LIKE '%%bharatiya%%sakshya%%adhiniyam%%' THEN 'BSA'
                               ELSE ''
                           END, 'section')) AS search_vector
                FROM public.legal_chunks AS c
                LEFT JOIN public.legal_documents AS d ON d.id = c.document_id
            )
            SELECT c.document_id, c.chunk_index, c.section_number,
                   c.section_title, c.subsection_number, c.clause, c.chapter,
                   c.page_number, c.end_page, c.content,
                   c.title, c.citation, c.document_type, c.jurisdiction,
                   c.source_url,
                   GREATEST(ts_rank_cd(c.search_vector, q.strict_query),
                            ts_rank_cd(c.search_vector, q.relaxed_query)) AS text_score
            FROM searchable AS c
            CROSS JOIN q
            WHERE c.search_vector @@ q.strict_query
               OR c.search_vector @@ q.relaxed_query
               OR (%s::text IS NOT NULL AND %s::text IS NOT NULL
                   AND c.section_number::text = %s::text
                   AND regexp_replace(lower(coalesce(c.title, '')),
                                      '[^a-z0-9]+', ' ', 'g') LIKE %s::text)
            ORDER BY CASE WHEN %s::text IS NOT NULL AND %s::text IS NOT NULL
                               AND c.section_number::text = %s::text
                               AND regexp_replace(lower(coalesce(c.title, '')),
                                                  '[^a-z0-9]+', ' ', 'g') LIKE %s::text
                          THEN 0 ELSE 1 END,
                     text_score DESC, c.document_id, c.chunk_index
            LIMIT %s
        """
        with self.connection.cursor() as cursor:
            params = (
                query, relaxed_query,
                section, act_name, section, f"%{act_name}%",
                section, act_name, section, f"%{act_name}%", limit,
            )
            cursor.execute(sql, params)
            return self._as_dicts(cursor, cursor.fetchall())

    def hybrid_search(
        self,
        query: str,
        *,
        top_k: int = 10,
        candidate_k: int = 40,
        rrf_k: int = 60,
        semantic_weight: float = 0.75,
        keyword_weight: float = 0.25,
    ) -> list[dict[str, Any]]:
        """Return fused semantic and keyword results without loading the corpus."""
        if not isinstance(query, str) or not query.strip():
            return []
        if top_k <= 0 or candidate_k <= 0 or rrf_k <= 0:
            return []
        if semantic_weight < 0 or keyword_weight < 0:
            raise ValueError("Search weights must be non-negative.")

        self._report_progress("Creating query embedding...")
        vector = self._vector_literal(self.embedder.embed_query(query.strip()))
        self._report_progress("Query embedding ready. Searching vector index...")
        semantic = self._semantic_candidates(vector, candidate_k)
        self._report_progress(
            f"Vector search returned {len(semantic)} candidates. Searching keyword index..."
        )
        keyword = self._keyword_candidates(query.strip(), candidate_k)
        self._report_progress(f"Keyword search returned {len(keyword)} candidates.")

        fused: dict[tuple[str, int], dict[str, Any]] = {}
        for source, weight, score_key in (
            (semantic, semantic_weight, "semantic_score"),
            (keyword, keyword_weight, "keyword_score"),
        ):
            for rank, chunk in enumerate(source, start=1):
                identity = (str(chunk["document_id"]), int(chunk["chunk_index"]))
                item = fused.setdefault(identity, {**chunk, "rrf_score": 0.0})
                item["rrf_score"] += weight / (rrf_k + rank)
                item[score_key] = chunk.get("vector_distance" if score_key == "semantic_score" else "text_score")
                item["semantic_rank" if score_key == "semantic_score" else "keyword_rank"] = rank

        section, act_name = _query_scope(query)
        ranked = sorted(
            fused.values(),
            key=lambda item: (
                bool(
                    section and act_name
                    and str(item.get("section_number") or "").casefold() == section
                    and act_name in _normalized_title(item.get("title"))
                ),
                bool(act_name and act_name in _normalized_title(item.get("title"))),
                item["rrf_score"],
            ),
            reverse=True,
        )
        if section and act_name:
            exact = [
                item for item in ranked
                if str(item.get("section_number") or "").casefold() == section
                and act_name in _normalized_title(item.get("title"))
            ]
            if exact:
                best_exact_distance = min(
                    (float(item["semantic_score"]) for item in exact
                     if item.get("semantic_score") is not None),
                    default=None,
                )
                anchor_terms = set().union(*(
                    _title_topic_terms(item.get("section_title")) for item in exact
                ))
                query_terms = _query_topic_terms(query)
                related = []
                for item in ranked:
                    if item in exact:
                        related.append(item)
                        continue
                    close_semantic_match = (
                        act_name in _normalized_title(item.get("title"))
                        and
                        best_exact_distance is not None
                        and item.get("semantic_score") is not None
                        and float(item["semantic_score"])
                            <= best_exact_distance + _SCOPED_DISTANCE_MARGIN
                    )
                    shares_exact_topic = (
                        act_name in _normalized_title(item.get("title"))
                        and
                        len(anchor_terms) >= 2
                        and _topic_overlap_count(anchor_terms, item.get("content")) >= 2
                        and _topic_overlap_count(query_terms, item.get("content")) >= 2
                    )
                    if close_semantic_match or shares_exact_topic:
                        related.append(item)
                ranked = related
        # Distinct indexes can still contain byte-for-byte duplicate passages.
        # Remove only exact duplicate text; keep separate provisions and spans.
        unique: list[dict[str, Any]] = []
        seen_content: set[tuple[str, str]] = set()
        for item in ranked:
            normalized_content = " ".join(str(item.get("content") or "").split()).casefold()
            identity = (str(item.get("document_id")), normalized_content)
            if not normalized_content or identity in seen_content:
                continue
            seen_content.add(identity)
            unique.append(item)
            if len(unique) >= top_k:
                break
        return unique

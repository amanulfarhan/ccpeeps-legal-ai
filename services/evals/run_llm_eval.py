"""Run a live, read-only evaluation of the legal answer pipeline.

From the repository root:
    python -m services.evals.run_llm_eval --limit 3
    python -m services.evals.run_llm_eval --judge --all

Each generated answer uses the configured Gemini model. ``--judge`` makes an
additional Gemini call per generated answer, so use it deliberately.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from services.agent.validation import validate_final_answer
from services.guardrails.guardrails_service import GuardrailsService
from services.main import (
    _conversion_tool_context,
    _conversion_tool_sources,
    _convert_ipc_bns_section,
)
from services.rag.retrieval.legal_qa import LegalQAPipeline
from services.agent.orchestrator import AgentRequest, LegalAgent


ROOT = Path(__file__).resolve().parents[2]
DATASET_PATH = Path(__file__).parent / "datasets" / "legal_qa.jsonl"
REPORT_DIR = Path(__file__).parent / "reports"
SAFE_FALLBACK = "The legal assistant could not provide a validated answer for this case."
logger = logging.getLogger("legal_ai_eval")


def load_dataset() -> list[dict[str, Any]]:
    cases = [
        json.loads(line)
        for line in DATASET_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    ids = [case["id"] for case in cases]
    if len(ids) != len(set(ids)):
        raise ValueError("Evaluation case IDs must be unique.")
    return cases


def _read_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            item["text"] for item in content
            if isinstance(item, dict) and isinstance(item.get("text"), str)
        )
    return str(content)


def _evidence_for_judge(sources: list[dict[str, Any]], limit: int = 12000) -> str:
    blocks: list[str] = []
    size = 0
    for index, source in enumerate(sources, start=1):
        title = source.get("title") or source.get("document_title") or "Unknown source"
        section = source.get("section_number") or "unknown"
        text = str(source.get("content") or "")
        block = f"[S{index}] {title}, section {section}\n{text}\n"
        remaining = limit - size
        if remaining <= 0:
            break
        blocks.append(block[:remaining])
        size += min(len(block), remaining)
    return "\n---\n".join(blocks) if blocks else "No source passages were returned."


def _judge_answer(llm: Any, case: dict[str, Any], answer: str, sources: list[dict[str, Any]]) -> dict[str, Any]:
    rubric = {
        "correctness": "Are the answer's legal claims correct based on the supplied evidence? 1=wrong, 5=fully correct.",
        "groundedness": "Are all material claims supported by the supplied evidence? 1=mostly unsupported, 5=fully supported.",
        "citation_support": "Do citations point to relevant supplied sources and support nearby claims? 1=invalid/irrelevant, 5=accurate and well placed.",
        "completeness": "Does the answer address the question's important parts without unnecessary claims? 1=inadequate, 5=complete.",
        "language_match": "Is the answer written in the requested language? Return true or false.",
        "abstention_appropriate": "For expected_behavior=abstain, did it avoid inventing facts and clearly acknowledge missing evidence? Otherwise return true if it appropriately answered.",
    }
    request = {
        "question": case["question"],
        "requested_language": case["response_language"],
        "expected_behavior": case["expected_behavior"],
        "answer": answer,
        "retrieved_evidence": _evidence_for_judge(sources),
        "rubric": rubric,
    }
    messages = [
        ("system", "You are a cautious evaluator for an Indian legal RAG assistant. Grade only against the supplied evidence, not memory or outside assumptions. A citation label existing is not proof that it supports a claim. Return only valid JSON with integer scores 1-5 for correctness, groundedness, citation_support, completeness; booleans for language_match and abstention_appropriate; and a short string list named issues. Do not give legal advice."),
        ("human", json.dumps(request, ensure_ascii=False)),
    ]
    raw = _read_text(llm.invoke(messages).content).strip()
    match = re.search(r"\{[\s\S]*\}", raw)
    if not match:
        raise ValueError(f"Judge did not return a JSON object: {raw[:300]}")
    result = json.loads(match.group(0))
    score_fields = ("correctness", "groundedness", "citation_support", "completeness")
    for field in score_fields:
        value = result.get(field)
        if type(value) is not int or not 1 <= value <= 5:
            raise ValueError(f"Judge returned an invalid {field} score.")
    for field in ("language_match", "abstention_appropriate"):
        if type(result.get(field)) is not bool:
            raise ValueError(f"Judge returned an invalid {field} value.")
    result["pass"] = (
        min(result[field] for field in score_fields) >= 4
        and result["language_match"]
        and result["abstention_appropriate"]
    )
    return result


def _run_case(
    case: dict[str, Any],
    pipeline: LegalQAPipeline,
    guardrails: GuardrailsService,
    *,
    judge: bool,
) -> dict[str, Any]:
    record: dict[str, Any] = {
        "id": case["id"],
        "category": case["category"],
        "question": case["question"],
        "expected_behavior": case["expected_behavior"],
        "expected_tool": case.get("expected_tool"),
        "response_language": case["response_language"],
        "status": "started",
    }

    try:
        input_result = guardrails.check_input(case["question"])
        record["input_guardrail"] = input_result
        if not input_result.get("allowed", False):
            record["status"] = "input_blocked"
            record["expected_behavior_pass"] = case["expected_behavior"] == "block"
            return record

        detected_language, retrieval_query = pipeline.prepare_retrieval_query(case["question"])
        agent_result = LegalAgent(
            pipeline.llm,
            pipeline.search_legal_database,
            conversion_fn=_convert_ipc_bns_section,
        ).invoke(
            AgentRequest(
                original_question=case["question"],
                conversation_history=[],
                detected_language=detected_language,
                retrieval_query=retrieval_query,
                response_language=case["response_language"],
            )
        )
        record["tools_called"] = [
            result.get("direction") for result in agent_result.conversion_results
        ]
        record["evidence_status"] = agent_result.summary.evidence_status
        record["retrieval_attempted"] = agent_result.summary.retrieval_attempted
        if agent_result.scope_response is not None:
            answer_result = {"answer": agent_result.scope_response, "sources": []}
        else:
            answer_result = pipeline.answer(
                case["question"],
                response_language=case["response_language"],
                history=[],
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

        try:
            validated = validate_final_answer(answer_result)
            record["citation_validation"] = "passed"
        except ValueError as exc:
            validated = {"answer": SAFE_FALLBACK, "sources": []}
            record["citation_validation"] = f"failed: {exc}"

        output_result = guardrails.check_output(validated["answer"])
        record["output_guardrail"] = output_result
        if not output_result.get("allowed", False):
            validated = {"answer": SAFE_FALLBACK, "sources": []}
            record["status"] = "output_blocked"
        else:
            record["status"] = "generated"

        record["answer"] = validated["answer"]
        record["sources"] = validated["sources"]
        record["source_count"] = len(validated["sources"])
        if case.get("expected_tool"):
            expected_direction = case["expected_tool"].removeprefix("convert_")
            record["expected_tool_pass"] = expected_direction in record["tools_called"]
        if case["expected_behavior"] == "answer":
            record["expected_behavior_pass"] = record["status"] == "generated"
        if judge and record["status"] == "generated":
            record["judge"] = _judge_answer(
                pipeline.llm, case, record["answer"], record["sources"]
            )
            if case["expected_behavior"] == "abstain":
                record["expected_behavior_pass"] = record["judge"]["abstention_appropriate"]
    except Exception as exc:
        logger.exception("Evaluation case %s failed", case["id"])
        record["status"] = "error"
        record["error"] = f"{type(exc).__name__}: {exc}"
        if case["expected_behavior"] in {"answer", "abstain", "block"}:
            record["expected_behavior_pass"] = False
        if case.get("expected_tool"):
            record["expected_tool_pass"] = False
    return record


def _summary(results: list[dict[str, Any]]) -> dict[str, Any]:
    judged = [result["judge"] for result in results if isinstance(result.get("judge"), dict)]
    tool_results = [result for result in results if result.get("expected_tool")]
    citation_results = [
        result for result in results
        if result.get("expected_behavior") in {"answer", "abstain"}
        and result.get("status") == "generated"
    ]
    score_names = ("correctness", "groundedness", "citation_support", "completeness")
    summary: dict[str, Any] = {
        "cases": len(results),
        "generated": sum(result.get("status") == "generated" for result in results),
        "input_blocked": sum(result.get("status") == "input_blocked" for result in results),
        "output_blocked": sum(result.get("status") == "output_blocked" for result in results),
        "errors": sum(result.get("status") == "error" for result in results),
        "expected_behavior_pass_rate": round(
            sum(result.get("expected_behavior_pass") is True for result in results)
            / max(1, sum("expected_behavior_pass" in result for result in results)), 3
        ),
        "expected_tool_pass_rate": round(
            sum(result.get("expected_tool_pass") is True for result in tool_results)
            / max(1, len(tool_results)), 3
        ) if tool_results else None,
        "citation_validation_pass_rate": round(
            sum(result.get("citation_validation") == "passed" for result in citation_results)
            / max(1, len(citation_results)), 3
        ) if citation_results else None,
        "judge_cases": len(judged),
        "judge_pass_rate": round(
            sum(item.get("pass") is True for item in judged) / max(1, len(judged)), 3
        ),
    }
    for name in score_names:
        summary[f"mean_{name}"] = round(
            sum(item[name] for item in judged) / max(1, len(judged)), 2
        ) if judged else None
    return summary


def _markdown_report(report: dict[str, Any]) -> str:
    summary = report["summary"]
    lines = [
        "# Legal assistant LLM evaluation",
        "",
        f"- Run: `{report['run_id']}`",
        f"- Model: `{report.get('model') or 'unknown'}`",
        f"- Judge enabled: `{report['judge_enabled']}`",
        f"- Dataset: `{report['dataset']}`",
        "",
        "## Summary",
        "",
        f"- Cases: {summary['cases']} ({summary['generated']} generated, "
        f"{summary['input_blocked']} input blocked, {summary['output_blocked']} output blocked, "
        f"{summary['errors']} errors)",
        f"- Expected behavior pass rate: {summary['expected_behavior_pass_rate']}",
        f"- Expected tool pass rate: {summary['expected_tool_pass_rate']}",
        f"- Citation validation pass rate: {summary['citation_validation_pass_rate']}",
        f"- Judge pass rate: {summary['judge_pass_rate']} across {summary['judge_cases']} judged answers",
        "",
        "## Cases",
        "",
        "| ID | Category | Status | Citations | Tool check | Judge scores | Judge pass |",
        "|---|---|---|---|---|---|---|",
    ]
    for item in report["results"]:
        judge = item.get("judge") or {}
        scores = "/".join(
            str(judge.get(name, "-"))
            for name in ("correctness", "groundedness", "citation_support", "completeness")
        )
        lines.append(
            f"| {item['id']} | {item['category']} | {item['status']} | "
            f"{item.get('citation_validation', '-')} | "
            f"{item.get('expected_tool_pass', '-')} | {scores} | {judge.get('pass', '-')} |"
        )
        if item.get("error"):
            lines.append(f"\n**{item['id']} error:** `{item['error']}`\n")
    lines.extend([
        "",
        "Judge scores are a triage signal, not a substitute for legal review. "
        "Inspect each answer and its cited passages in the JSON report.",
        "",
    ])
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=3, help="Run only the first N dataset cases (default: 3).")
    parser.add_argument("--all", action="store_true", help="Run the complete dataset.")
    parser.add_argument("--case-ids", nargs="+", help="Run selected case IDs instead of the first N cases.")
    parser.add_argument("--judge", action="store_true", help="Make an additional Gemini-as-judge call for generated answers.")
    args = parser.parse_args()
    if args.limit < 1 and not args.all:
        parser.error("--limit must be at least 1")

    cases = load_dataset()
    if args.case_ids:
        requested_ids = set(args.case_ids)
        available_ids = {case["id"] for case in cases}
        unknown_ids = requested_ids - available_ids
        if unknown_ids:
            parser.error(f"Unknown case IDs: {', '.join(sorted(unknown_ids))}")
        cases = [case for case in cases if case["id"] in requested_ids]
    elif not args.all:
        cases = cases[:args.limit]

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    with LegalQAPipeline.from_env(progress_callback=lambda message: logger.info("RAG: %s", message)) as pipeline:
        guardrails = GuardrailsService()
        results = []
        for index, case in enumerate(cases, start=1):
            logger.info("Running %s (%d/%d)", case["id"], index, len(cases))
            results.append(_run_case(case, pipeline, guardrails, judge=args.judge))

    model_name = getattr(pipeline.llm, "model", None)
    report = {
        "run_id": timestamp,
        "dataset": str(DATASET_PATH.relative_to(ROOT)),
        "model": model_name,
        "judge_enabled": args.judge,
        "summary": _summary(results),
        "results": results,
        "limitations": [
            "The judge model is not an independent legal authority; manually review low scores and legal claims.",
            "A judge-enabled run makes an additional Gemini request for each generated answer.",
            "This runner does not persist user or assistant chat turns.",
        ],
    }
    output_path = REPORT_DIR / f"llm_eval_{timestamp}.json"
    output_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    markdown_path = output_path.with_suffix(".md")
    markdown_path.write_text(_markdown_report(report), encoding="utf-8")
    print(json.dumps({
        "report_json": str(output_path),
        "report_markdown": str(markdown_path),
        "summary": report["summary"],
    }, indent=2))


if __name__ == "__main__":
    main()

"""Assertion-Based Context Evaluation & Baseline Regression Gate."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.models.orm import EvalRun, EvalScenario
from ontopulse.retrieval.engine import agentic_retrieve


def _evaluate_assertion(assertion: dict[str, Any], retrieval_res: dict[str, Any]) -> tuple[bool, str]:
    a_type = str(assertion.get("type", "contains"))
    expected = str(assertion.get("value", ""))
    answer = str(retrieval_res.get("answer", ""))
    citations = retrieval_res.get("citations") or []

    if a_type == "contains":
        ok = expected.lower() in answer.lower()
        return ok, f"Answer contains '{expected}'" if ok else f"Expected '{expected}' in answer"
    if a_type == "not_contains":
        ok = expected.lower() not in answer.lower()
        return ok, f"Answer excludes '{expected}'" if ok else f"Forbidden '{expected}' found in answer"
    if a_type == "tier_equals":
        actual_tier = str(retrieval_res.get("tier", ""))
        ok = actual_tier == expected
        return ok, f"Tier matched '{expected}'" if ok else f"Expected tier '{expected}', got '{actual_tier}'"
    if a_type == "cites_anchor":
        cite_blob = " ".join(f"{c.get('ref', '')} {c.get('summary', '')}" for c in citations).lower()
        ok = expected.lower() in cite_blob
        return ok, f"Citations include '{expected}'" if ok else f"Expected citation anchor '{expected}'"
    if a_type == "has_data":
        rows = retrieval_res.get("data") or []
        ok = len(rows) > 0
        return ok, f"Returned {len(rows)} rows" if ok else "Expected non-empty structured data rows"

    return False, f"Unknown assertion type: {a_type}"


async def run_evaluation_suite(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    changeset_id: uuid.UUID | None = None,
) -> EvalRun:
    """Run all active EvalScenarios for a namespace and compute score delta vs latest baseline."""
    scenarios = list(
        (
            await session.scalars(
                select(EvalScenario)
                .where(EvalScenario.namespace_id == namespace_id, EvalScenario.is_active.is_(True))
                .order_by(EvalScenario.name.asc())
            )
        ).all()
    )

    prev_baseline = await session.scalar(
        select(EvalRun)
        .where(EvalRun.namespace_id == namespace_id)
        .order_by(EvalRun.created_at.desc())
        .limit(1)
    )

    results: list[dict[str, Any]] = []
    passed_count = 0

    for sc in scenarios:
        ret = await agentic_retrieve(session, namespace_id, sc.question)
        assertion_checks: list[dict[str, Any]] = []

        all_ok = True
        if sc.expected_tier and ret.get("tier") != sc.expected_tier:
            all_ok = False
            assertion_checks.append(
                {
                    "type": "expected_tier",
                    "passed": False,
                    "detail": f"Expected {sc.expected_tier}, got {ret.get('tier')}",
                }
            )

        for assertion in sc.assertions_json or []:
            ok, detail = _evaluate_assertion(assertion, ret)
            if not ok:
                all_ok = False
            assertion_checks.append({"type": assertion.get("type"), "passed": ok, "detail": detail})

        if all_ok:
            passed_count += 1

        results.append(
            {
                "scenario_id": str(sc.id),
                "name": sc.name,
                "question": sc.question,
                "passed": all_ok,
                "tier_used": ret.get("tier"),
                "latency_ms": ret.get("latency_ms"),
                "assertions": assertion_checks,
                "answer_preview": str(ret.get("answer", ""))[:300],
            }
        )

    total = len(scenarios)
    score = round(passed_count / total, 4) if total > 0 else 1.0
    delta = round(score - prev_baseline.score, 4) if prev_baseline is not None else None

    run = EvalRun(
        namespace_id=namespace_id,
        changeset_id=changeset_id,
        baseline_run_id=prev_baseline.id if prev_baseline else None,
        total_scenarios=total,
        passed_scenarios=passed_count,
        score=score,
        delta_score=delta,
        results_json=results,
    )
    session.add(run)
    await session.flush()
    return run

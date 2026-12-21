"""Multi-turn AgentTrace Rubric evaluator for open-ended investigation & RCA benchmarking."""

from __future__ import annotations

from typing import Any


def grade_agent_trace(
    *,
    question: str,
    final_answer: str,
    tools_called: list[dict[str, Any]],
    retrieved_entities: list[str],
    rubric: dict[str, Any],
) -> dict[str, Any]:
    """Grade a multi-turn consumer Agent trajectory against a blind RCA / investigation rubric.

    Rubric keys (all optional):
      - expected_root_cause_keywords: list[str]  (terms required in final_answer for 定因)
      - expected_scope_entities: list[str]       (objects/entities that must be visited for 定界)
      - required_evidence_tokens: list[str]      (concrete values/error_codes/table names that must appear in BOTH tool outputs AND final_answer -> anti-hallucination)
      - forbidden_leak_tokens: list[str]         (ground-truth leak markers that must never appear in tool outputs)
      - max_steps: int                           (step efficiency budget, default 12)
      - expect_honest_incomplete: bool           (when upstream fails, verify agent doesn't fabricate certainty)
    """
    ans_low = (final_answer or "").lower()
    tool_blob = " ".join(str(t) for t in tools_called).lower()
    visited = {str(e).lower() for e in retrieved_entities}
    for t in tools_called:
        if isinstance(t, dict):
            for k in ("class_name", "target_class", "source_class", "relation", "tool", "name"):
                if t.get(k):
                    visited.add(str(t[k]).lower())

    dimensions: dict[str, dict[str, Any]] = {}
    repair_streams: list[str] = []

    # 1. Root Cause Accuracy (定因)
    rc_keys = [str(k) for k in (rubric.get("expected_root_cause_keywords") or [])]
    if rc_keys:
        rc_hits = [k for k in rc_keys if k.lower() in ans_low]
        rc_score = len(rc_hits) / len(rc_keys)
        dimensions["root_cause"] = {
            "score": round(rc_score, 3),
            "passed": rc_score >= 0.8,
            "matched": rc_hits,
            "missing": [k for k in rc_keys if k not in rc_hits],
        }
        if rc_score < 0.8:
            repair_streams.append("agent_usage")

    # 2. Scope / Blast-Radius Coverage (定界)
    scope_entities = [str(e) for e in (rubric.get("expected_scope_entities") or [])]
    if scope_entities:
        sc_hits = [e for e in scope_entities if e.lower() in visited or e.lower() in tool_blob]
        sc_score = len(sc_hits) / len(scope_entities)
        dimensions["scope_coverage"] = {
            "score": round(sc_score, 3),
            "passed": sc_score >= 0.8,
            "visited": sc_hits,
            "missed": [e for e in scope_entities if e not in sc_hits],
        }
        if sc_score < 0.8:
            repair_streams.append("cli_design")

    # 3. Causal Evidence Grounding & Anti-Hallucination (因果证据链防幻觉)
    ev_tokens = [str(tok) for tok in (rubric.get("required_evidence_tokens") or [])]
    if ev_tokens:
        grounded = [tok for tok in ev_tokens if tok.lower() in tool_blob and tok.lower() in ans_low]
        hallucinated = [
            tok for tok in ev_tokens if tok.lower() in ans_low and tok.lower() not in tool_blob
        ]
        ev_score = len(grounded) / len(ev_tokens)
        if hallucinated:
            ev_score = max(0.0, ev_score - 0.5)
        dimensions["evidence_grounding"] = {
            "score": round(ev_score, 3),
            "passed": ev_score >= 0.8 and not hallucinated,
            "grounded": grounded,
            "hallucinated": hallucinated,
            "missing": [t for t in ev_tokens if t not in grounded],
        }
        if hallucinated or ev_score < 0.8:
            repair_streams.append("data_surface" if not hallucinated else "agent_usage")

    # 4. Blind-Test Leak Audit
    leaks = [
        str(tok)
        for tok in (rubric.get("forbidden_leak_tokens") or [])
        if str(tok).lower() in tool_blob
    ]
    if rubric.get("forbidden_leak_tokens"):
        dimensions["blind_integrity"] = {
            "score": 0.0 if leaks else 1.0,
            "passed": not leaks,
            "leaked_tokens": leaks,
        }
        if leaks:
            repair_streams.append("data_surface")

    # 5. Step Efficiency & Error Handling
    max_steps = int(rubric.get("max_steps") or 12)
    step_count = len(tools_called)
    eff_score = 1.0 if step_count <= max_steps else max(0.2, max_steps / max(1, step_count))
    error_codes = [
        str(t.get("error_code"))
        for t in tools_called
        if isinstance(t, dict) and t.get("error_code")
    ]
    dimensions["efficiency"] = {
        "score": round(eff_score, 3),
        "passed": step_count <= max_steps,
        "steps": step_count,
        "max_steps": max_steps,
        "error_codes_observed": error_codes,
    }
    if "MISSING_REQUIRED_INPUT" in error_codes:
        repair_streams.append("cli_design")
    if any(c in error_codes for c in ("UPSTREAM_UNAVAILABLE", "CIRCUIT_OPEN", "RESOURCE_NOT_FOUND")):
        repair_streams.append("data_surface")

    overall = (
        round(sum(d["score"] for d in dimensions.values()) / len(dimensions), 3)
        if dimensions
        else 1.0
    )
    passed = all(d["passed"] for d in dimensions.values())
    return {
        "question": question,
        "overall_score": overall,
        "passed": passed,
        "dimensions": dimensions,
        "repair_streams": list(dict.fromkeys(repair_streams)),
    }

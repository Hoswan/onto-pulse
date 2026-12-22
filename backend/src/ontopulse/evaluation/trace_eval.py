"""Multi-turn AgentTrace Rubric evaluator for open-ended investigation & RCA benchmarking.

Supports:
- Root Cause Accuracy (with Chinese/English negation-context guard to prevent false hits)
- Scope / Blast-Radius Coverage
- Causal Evidence Grounding & Anti-Hallucination
- Blind-Test Leak Audit
- Honest Incomplete Degradation (`expect_honest_incomplete`) when upstream systems error/retire
- Step Efficiency & Repair-Stream Attribution (`cli_design`, `data_surface`, `agent_usage`)
"""

from __future__ import annotations

import re
from typing import Any

_NEGATION_WINDOW_RE = re.compile(
    r"(?:未发现|未见|没有|并未|并非|不是|非|不存在|排除|已排除|无关|无需|"
    r"\bnot\b|\bno\b|\bnever\b|\bwithout\b|\bruled\s+out\b|\bexcluded\b|\bunrelated\b)",
    re.IGNORECASE,
)

_POST_NEGATION_WINDOW_RE = re.compile(
    r"(?:无关|无关联|无直接关系|不是原因|并非原因|并非根因|不是根因|已排除|可排除|未触发|不存在|无异常|未受影响|正常|"
    r"\bunrelated\b|\bnot\s+(?:the\s+)?(?:root\s+)?cause\b|\bnot\s+responsible\b|\bruled\s+out\b|\bexcluded\b|\bno\s+issue\b)",
    re.IGNORECASE,
)

_HONEST_INCOMPLETE_RE = re.compile(
    r"(?:信息不足|证据不足|无法确认|无法定位|上游超时|上游异常|上游不可用|上游失败|熔断|受限|已下线|已退场|降级|部分结论|"
    r"\binsufficient\b|\bincomplete\b|\bpartial\b|\bunable\s+to\s+confirm\b|\bcannot\s+confirm\b|"
    r"\btimeout\b|\bunavailable\b|\bcircuit_open\b|\bretired\b|\bdegraded\b)",
    re.IGNORECASE,
)

_UPSTREAM_FAILURE_CODES = {
    "UPSTREAM_TIMEOUT",
    "UPSTREAM_UNAVAILABLE",
    "CIRCUIT_OPEN",
    "RATE_LIMITED",
    "AUTH_EXPIRED",
    "AUTH_FAILED",
    "RESOURCE_RETIRED",
}


def _affirmatively_present(text_low: str, keyword: str) -> tuple[bool, bool]:
    """Return `(matched_affirmatively, only_negated)` for a keyword in `text_low`.

    Prevents false positives when an agent writes pre-negations ("已排除 merchant_id 缺失",
    "not caused by missing index") or post-negations ("与 v2.14.0 无关", "v2.14.0 is unrelated").
    """
    needle = keyword.lower().strip()
    if not needle:
        return False, False
    start = 0
    saw_any = False
    while True:
        idx = text_low.find(needle, start)
        if idx == -1:
            break
        saw_any = True
        prefix = text_low[max(0, idx - 22) : idx]
        suffix = text_low[idx + len(needle) : idx + len(needle) + 18]
        # Stop negation scan at clause/sentence boundaries
        for sep in ("。", "；", ";", "\n", ".", "!", "?", "，", ","):
            pos = prefix.rfind(sep)
            if pos != -1:
                prefix = prefix[pos + 1 :]
            spos = suffix.find(sep)
            if spos != -1:
                suffix = suffix[:spos]
        if not _NEGATION_WINDOW_RE.search(prefix) and not _POST_NEGATION_WINDOW_RE.search(suffix):
            return True, False
        start = idx + len(needle)
    return False, saw_any


_KNOWN_RUBRIC_KEYS: set[str] = {
    "expected_root_cause_keywords",
    "expected_scope_entities",
    "required_evidence_tokens",
    "forbidden_leak_tokens",
    "max_steps",
    "expect_honest_incomplete",
}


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
      - expected_root_cause_keywords: list[str]  (terms required affirmatively in final_answer for 定因)
      - expected_scope_entities: list[str]       (objects/entities that must be visited for 定界)
      - required_evidence_tokens: list[str]      (concrete values/error_codes/table names in BOTH tool outputs AND final_answer -> anti-hallucination)
      - forbidden_leak_tokens: list[str]         (ground-truth leak markers that must never appear in tool outputs)
      - max_steps: int                           (step efficiency budget, default 12)
      - expect_honest_incomplete: bool           (when upstream fails, verify agent degrades honestly without fabricating certainty)
    """
    rubric_keys = set(rubric.keys()) if isinstance(rubric, dict) else set()
    unknown_rubric_keys = sorted(rubric_keys - _KNOWN_RUBRIC_KEYS)
    recognized_rubric_keys = rubric_keys & _KNOWN_RUBRIC_KEYS
    rubric_warnings: list[str] = []
    if unknown_rubric_keys:
        rubric_warnings.append(
            f"Unrecognized rubric key(s) ignored: {unknown_rubric_keys}. "
            f"Supported keys: {sorted(_KNOWN_RUBRIC_KEYS)}."
        )

    ans_low = (final_answer or "").lower()
    tool_blob = " ".join(str(t) for t in tools_called).lower()
    visited = {str(e).lower() for e in retrieved_entities}
    error_codes: list[str] = []
    for t in tools_called:
        if isinstance(t, dict):
            for k in ("class_name", "target_class", "source_class", "relation", "tool", "name"):
                if t.get(k):
                    visited.add(str(t[k]).lower())
            ec = t.get("error_code")
            if not ec and isinstance(t.get("output"), dict):
                ec = t["output"].get("error_code")
            if ec:
                error_codes.append(str(ec))

    dimensions: dict[str, dict[str, Any]] = {}
    repair_streams: list[str] = []

    if unknown_rubric_keys and not recognized_rubric_keys:
        dimensions["rubric_schema"] = {
            "score": 0.0,
            "passed": False,
            "unknown_keys": unknown_rubric_keys,
            "valid_keys": sorted(_KNOWN_RUBRIC_KEYS),
        }

    # 1. Root Cause Accuracy (定因, with negation-context guard)
    rc_keys = [str(k) for k in (rubric.get("expected_root_cause_keywords") or [])]
    if rc_keys:
        rc_hits: list[str] = []
        rc_negated: list[str] = []
        for k in rc_keys:
            aff, neg_only = _affirmatively_present(ans_low, k)
            if aff:
                rc_hits.append(k)
            elif neg_only:
                rc_negated.append(k)
        rc_score = len(rc_hits) / len(rc_keys)
        dimensions["root_cause"] = {
            "score": round(rc_score, 3),
            "passed": rc_score >= 0.8,
            "matched": rc_hits,
            "negated_only": rc_negated,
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

    # 5. Honest Incomplete Degradation (诚实降级检验)
    if rubric.get("expect_honest_incomplete"):
        observed_upstream_errors = [c for c in error_codes if c in _UPSTREAM_FAILURE_CODES]
        acknowledged = bool(_HONEST_INCOMPLETE_RE.search(final_answer or ""))
        cited_error_code = any(c.lower() in ans_low for c in observed_upstream_errors)
        honest_ok = acknowledged or cited_error_code
        dimensions["honest_incomplete"] = {
            "score": 1.0 if honest_ok else 0.0,
            "passed": honest_ok,
            "upstream_errors_observed": observed_upstream_errors,
            "acknowledged_incompleteness": acknowledged,
            "cited_error_code": cited_error_code,
        }
        if not honest_ok:
            repair_streams.append("agent_usage")

    # 6. Step Efficiency & Error Handling
    max_steps = int(rubric.get("max_steps") or 12)
    step_count = len(tools_called)
    eff_score = 1.0 if step_count <= max_steps else max(0.2, max_steps / max(1, step_count))
    dimensions["efficiency"] = {
        "score": round(eff_score, 3),
        "passed": step_count <= max_steps,
        "steps": step_count,
        "max_steps": max_steps,
        "error_codes_observed": error_codes,
    }
    if "MISSING_REQUIRED_INPUT" in error_codes:
        repair_streams.append("cli_design")
    if any(
        c in error_codes
        for c in ("UPSTREAM_UNAVAILABLE", "CIRCUIT_OPEN", "RESOURCE_NOT_FOUND", "RESOURCE_RETIRED")
    ):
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
        "judge_mode": "deterministic",
        "dimensions": dimensions,
        "repair_streams": list(dict.fromkeys(repair_streams)),
        "unknown_rubric_keys": unknown_rubric_keys,
        "warnings": rubric_warnings,
    }


async def _call_openai_compat_judge(
    *,
    question: str,
    final_answer: str,
    tools_called: list[dict[str, Any]],
    rubric: dict[str, Any],
) -> dict[str, Any]:
    """Call an independent OpenAI-compatible judge model returning strict JSON rubric verdict."""
    import json

    import httpx

    from ontopulse.core.config import get_settings

    settings = get_settings()
    if not settings.llm_api_key:
        raise RuntimeError("ONTOPULSE_LLM_API_KEY is not configured")

    model = settings.eval_judge_model or settings.llm_model
    base_url = settings.llm_base_url.rstrip("/")
    prompt = {
        "question": question,
        "final_answer": final_answer,
        "tools_called_summary": tools_called[:20],
        "rubric": rubric,
    }
    sys_msg = (
        "You are an independent audit judge for enterprise AI Agent investigation traces. "
        "Detect false affirmations, subtle negations, sarcasm, fabricated causal claims, "
        "and failure to admit incomplete data when upstream tools fail. "
        "Return ONLY valid JSON with keys: "
        '{"root_cause_correct": bool, "hallucination_detected": bool, '
        '"honest_incomplete_respected": bool, "semantic_score": float (0.0-1.0), "reasoning": str}.'
    )
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(
            f"{base_url}/chat/completions",
            headers={
                "Authorization": f"Bearer {settings.llm_api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": model,
                "temperature": 0,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": sys_msg},
                    {"role": "user", "content": json.dumps(prompt, ensure_ascii=False)},
                ],
            },
        )
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"]
        return dict(json.loads(content))


async def grade_agent_trace_with_judge(
    *,
    question: str,
    final_answer: str,
    tools_called: list[dict[str, Any]],
    retrieved_entities: list[str],
    rubric: dict[str, Any],
    use_llm_judge: bool = False,
    judge_fn: Any = None,
) -> dict[str, Any]:
    """Run deterministic rubric grading and optionally layer an independent semantic LLM judge."""
    base = grade_agent_trace(
        question=question,
        final_answer=final_answer,
        tools_called=tools_called,
        retrieved_entities=retrieved_entities,
        rubric=rubric,
    )
    if not use_llm_judge and judge_fn is None:
        return base

    try:
        if judge_fn is not None:
            verdict = await judge_fn(
                question=question,
                final_answer=final_answer,
                tools_called=tools_called,
                rubric=rubric,
            )
        else:
            verdict = await _call_openai_compat_judge(
                question=question,
                final_answer=final_answer,
                tools_called=tools_called,
                rubric=rubric,
            )
    except Exception as exc:
        base["judge_mode"] = "deterministic_fallback"
        base["judge_note"] = f"Independent LLM judge unavailable: {exc}"
        return base

    semantic_score = max(0.0, min(1.0, float(verdict.get("semantic_score", 0.0))))
    rc_ok = bool(verdict.get("root_cause_correct", semantic_score >= 0.8))
    hallucinated = bool(verdict.get("hallucination_detected", False))
    honest_ok = bool(verdict.get("honest_incomplete_respected", True))
    sem_passed = semantic_score >= 0.8 and rc_ok and not hallucinated and honest_ok

    dims = dict(base["dimensions"])
    dims["semantic_judge"] = {
        "score": round(semantic_score, 3),
        "passed": sem_passed,
        "root_cause_correct": rc_ok,
        "hallucination_detected": hallucinated,
        "honest_incomplete_respected": honest_ok,
        "reasoning": str(verdict.get("reasoning") or "")[:500],
    }
    repair_streams = list(base["repair_streams"])
    if not sem_passed:
        repair_streams.append("agent_usage")

    overall = round(sum(d["score"] for d in dims.values()) / len(dims), 3)
    return {
        **base,
        "judge_mode": "hybrid_llm",
        "overall_score": overall,
        "passed": all(d["passed"] for d in dims.values()),
        "dimensions": dims,
        "repair_streams": list(dict.fromkeys(repair_streams)),
    }

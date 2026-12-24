"""Assertion-Based Context Evaluation & Baseline Regression Gate."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ontopulse.models.enums import GroundingLinkType, GroundingTargetKind, LifecycleStatus
from ontopulse.models.orm import (
    EvalRun,
    EvalScenario,
    GovernedMetric,
    GroundingLink,
    Ontology,
    OntologyClass,
    OntologyRelation,
)
from ontopulse.retrieval.engine import agentic_retrieve

_TIER_LABELS: dict[str, str] = {
    "tier1_governed_metric": "治理指标直算",
    "tier2_recipe": "跨源计算方案",
    "tier2_ontology_sql": "本体联邦 SQL",
    "tier2_federated_api": "联邦 API 直连",
    "tier2_federated_mcp": "外部 MCP 直连",
    "tier3_agentic_graphrag": "图谱与文档检索",
}


def _tier_label(tier: Any) -> str:
    s = str(tier or "")
    return _TIER_LABELS.get(s, s or "未知")


BUSINESS_CHECKS = {
    "value_equals",
    "ids_equal",
    "row_count",
    "item_count",
    "unique",
    "nonnegative",
    "lte",
    "reconcile",
}


def _evaluate_assertion(
    assertion: dict[str, Any], retrieval_res: dict[str, Any]
) -> tuple[bool, str]:
    a_type = str(assertion.get("type", "contains"))
    expected = str(assertion.get("value", ""))
    answer = str(retrieval_res.get("answer", ""))
    citations = retrieval_res.get("citations") or []

    if a_type in {"unique", "nonnegative", "lte", "item_count"}:
        from decimal import Decimal, InvalidOperation

        rows = retrieval_res.get("data") or []
        if not rows or retrieval_res.get("incomplete") or retrieval_res.get("has_more"):
            return False, "没有完整数据"
        try:
            values = [r[assertion["field"]] for r in rows]
            if len(rows) == 1 and isinstance(values[0], list):
                values = values[0]
            if a_type == "unique":
                ok = len(values) == len(set(values)) and all(v is not None for v in values)
            elif a_type == "item_count":
                ok = len(values) == assertion["value"]
            elif a_type == "nonnegative":
                ok = all(Decimal(str(v)).is_finite() and Decimal(str(v)) >= 0 for v in values)
            else:
                ok = all(
                    Decimal(str(row[assertion["field"]])) <= Decimal(str(row[assertion["other"]]))
                    for row in rows
                )
            return ok, "符合规则" if ok else "不满足业务规则"
        except (KeyError, TypeError, InvalidOperation):
            return False, "规则字段不可用"
    if a_type in {"value_equals", "ids_equal", "row_count"}:
        rows = retrieval_res.get("data") or []
        if (
            not isinstance(rows, list)
            or retrieval_res.get("incomplete")
            or retrieval_res.get("has_more")
        ):
            return False, "数据未完整返回"
        field = assertion.get("field")
        wanted = assertion.get("value")
        if a_type == "row_count":
            actual = len(rows)
        elif (
            not rows
            or not field
            or any(not isinstance(row, dict) or field not in row for row in rows)
        ):
            return False, "缺少需要验证的数据字段"
        elif a_type == "value_equals":
            if len(rows) != 1:
                return False, "标量应仅有一行"
            actual = rows[0][field]
        else:
            actual = [r[field] for r in rows]
            if len(rows) == 1 and isinstance(actual[0], list):
                actual = actual[0]
            if not isinstance(wanted, list):
                return False, "需要 ID 数组"
            actual = sorted(actual, key=str)
            wanted = sorted(wanted, key=str)
        if (
            a_type == "value_equals"
            and isinstance(wanted, (int, float, str))
            and (
                isinstance(actual, (int, float))
                or "tolerance" in assertion
                or isinstance(wanted, (int, float))
            )
            and not isinstance(wanted, bool)
        ):
            from decimal import Decimal, InvalidOperation

            try:
                ok = abs(Decimal(str(actual)) - Decimal(str(wanted))) <= Decimal(
                    str(assertion.get("tolerance", 0))
                )
            except (InvalidOperation, ValueError):
                ok = False
        else:
            ok = actual == wanted
        return ok, f"预期 {str(wanted)[:100]}，实际 {str(actual)[:100]}"
    if a_type == "contains":
        ok = expected.lower() in answer.lower()
        return ok, f"回答包含「{expected}」" if ok else f"期望回答包含「{expected}」，实际未命中"
    if a_type == "not_contains":
        ok = expected.lower() not in answer.lower()
        return ok, f"回答已排除「{expected}」" if ok else f"回答中出现禁止词「{expected}」"
    if a_type == "tier_equals":
        actual_tier = str(retrieval_res.get("tier", ""))
        ok = actual_tier == expected
        return (
            ok,
            f"路由命中「{_tier_label(expected)}」"
            if ok
            else f"期望路由「{_tier_label(expected)}」，实际为「{_tier_label(actual_tier)}」",
        )
    if a_type == "cites_anchor":
        cite_blob = " ".join(
            f"{c.get('ref', '')} {c.get('summary', '')}" for c in citations
        ).lower()
        ok = expected.lower() in cite_blob
        return ok, f"引用锚点包含「{expected}」" if ok else f"期望引用锚点包含「{expected}」"
    if a_type == "has_data":
        rows = retrieval_res.get("data") or []
        ok = len(rows) > 0
        return ok, f"返回 {len(rows)} 行实时数据" if ok else "期望返回非空结构化数据，实际为空"

    return False, f"未知断言类型: {a_type}"


async def auto_generate_eval_scenarios(
    session: AsyncSession,
    namespace_id: uuid.UUID,
) -> list[EvalScenario]:
    """Derive concrete, verifiable EvalScenarios from PUBLISHED metrics, mapped classes, and relations."""
    existing_names = {
        s.name
        for s in (
            await session.scalars(
                select(EvalScenario).where(EvalScenario.namespace_id == namespace_id)
            )
        ).all()
    }
    created: list[EvalScenario] = []

    # 1. Up to 2 published Governed Metrics -> deterministic metric calculation scenarios
    metrics = list(
        (
            await session.scalars(
                select(GovernedMetric)
                .where(
                    GovernedMetric.namespace_id == namespace_id,
                    GovernedMetric.status == LifecycleStatus.PUBLISHED,
                )
                .order_by(GovernedMetric.name.asc())
            )
        ).all()
    )
    for m in metrics[:2]:
        sc_name = f"metric_{m.name}"
        if sc_name in existing_names:
            continue
        label = m.synonyms[0] if m.synonyms else m.name
        sc = EvalScenario(
            namespace_id=namespace_id,
            name=sc_name,
            suite="auto_baseline",
            eval_kind="qa_assertion",
            tags_json=["auto", "metric"],
            question=f"帮我查一下当前{label}是多少？",
            expected_tier="tier1_governed_metric",
            assertions_json=[
                {"type": "has_data", "value": "true"},
                {"type": "cites_anchor", "value": f"metric:{m.name}"},
            ],
        )
        session.add(sc)
        created.append(sc)
        existing_names.add(sc_name)

    # 2. Up to 2 published mapped OntologyClasses with physical table grounding
    mapped_classes = list(
        (
            await session.scalars(
                select(OntologyClass)
                .where(
                    OntologyClass.namespace_id == namespace_id,
                    OntologyClass.status == LifecycleStatus.PUBLISHED,
                    OntologyClass.is_mapped.is_(True),
                )
                .options(selectinload(OntologyClass.properties))
                .order_by(OntologyClass.name.asc())
            )
        ).all()
    )
    cls_by_id = {c.id: c for c in mapped_classes}
    table_by_cls: dict[uuid.UUID, str] = {}
    if mapped_classes:
        g_links = list(
            (
                await session.scalars(
                    select(GroundingLink).where(
                        GroundingLink.namespace_id == namespace_id,
                        GroundingLink.target_kind == GroundingTargetKind.CLASS,
                        GroundingLink.target_id.in_(list(cls_by_id.keys())),
                        GroundingLink.link_type == GroundingLinkType.R2RML_TABLE,
                        GroundingLink.status == LifecycleStatus.PUBLISHED,
                    )
                )
            ).all()
        )
        for gl in g_links:
            tbl = str((gl.mapping_spec or {}).get("table") or "")
            if tbl and gl.target_id not in table_by_cls:
                table_by_cls[gl.target_id] = tbl

    sql_scenarios_added = 0
    for cls in mapped_classes:
        if sql_scenarios_added >= 2:
            break
        tbl = table_by_cls.get(cls.id)
        if not tbl:
            continue
        sc_name = f"class_{cls.name.lower()}_sql"
        if sc_name in existing_names:
            continue
        prop_names = {p.name.lower() for p in cls.properties}
        if "status" in prop_names:
            q_text = f"统计 {cls.name} 的 status 分布"
        else:
            q_text = f"查询 {cls.name} 的总数有多少"
        sc = EvalScenario(
            namespace_id=namespace_id,
            name=sc_name,
            suite="auto_baseline",
            eval_kind="qa_assertion",
            tags_json=["auto", "sql"],
            question=q_text,
            expected_tier="tier2_ontology_sql",
            assertions_json=[
                {"type": "has_data", "value": "true"},
                {"type": "cites_anchor", "value": tbl},
            ],
        )
        session.add(sc)
        created.append(sc)
        existing_names.add(sc_name)
        sql_scenarios_added += 1

    # 3. Up to 1 published Relation connecting mapped classes -> GraphRAG scenario
    if cls_by_id:
        rels = list(
            (
                await session.scalars(
                    select(OntologyRelation)
                    .where(
                        OntologyRelation.namespace_id == namespace_id,
                        OntologyRelation.status == LifecycleStatus.PUBLISHED,
                        OntologyRelation.source_class_id.in_(list(cls_by_id.keys())),
                        OntologyRelation.target_class_id.in_(list(cls_by_id.keys())),
                    )
                    .order_by(OntologyRelation.name.asc())
                )
            ).all()
        )
        for rel in rels[:1]:
            src_c = cls_by_id[rel.source_class_id]
            tgt_c = cls_by_id[rel.target_class_id]
            sc_name = f"graph_rel_{src_c.name.lower()}_{tgt_c.name.lower()}"
            if sc_name in existing_names:
                continue
            sc = EvalScenario(
                namespace_id=namespace_id,
                name=sc_name,
                suite="auto_baseline",
                eval_kind="qa_assertion",
                tags_json=["auto", "graph"],
                question=f"{src_c.name} 和 {tgt_c.name} 之间的业务关系是什么？",
                expected_tier="tier3_agentic_graphrag",
                assertions_json=[
                    {"type": "contains", "value": src_c.name},
                    {"type": "contains", "value": rel.name},
                    {
                        "type": "relation_exists",
                        "source": src_c.name,
                        "target": tgt_c.name,
                        "relation": rel.name,
                    },
                ],
            )
            session.add(sc)
            created.append(sc)
            existing_names.add(sc_name)

    if created:
        await session.flush()
    return created


async def evaluate_single_scenario(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    sc: EvalScenario,
) -> dict[str, Any]:
    """Execute one EvalScenario against the live ontology and return its verdict payload."""
    scope = sc.scope_json or {}
    if sc.eval_kind == "trace_rubric":
        return {
            "scenario_id": str(sc.id),
            "name": sc.name,
            "suite": sc.suite,
            "eval_kind": sc.eval_kind,
            "question": sc.question,
            "expected_tier": sc.expected_tier,
            "passed": False,
            "skipped": True,
            "tier_used": "trace_rubric",
            "execution_mode": "trace_rubric",
            "row_count": 0,
            "complete": True,
            "latency_ms": 0,
            "assertions": [
                {
                    "type": "trace_rubric",
                    "passed": False,
                    "detail": "多跳排障 Rubric 用例需结合完整 Agent 轨迹评分（ontopulse eval grade-trace）",
                }
            ],
            "answer_preview": "",
            "rubric": sc.rubric_json or {},
        }

    ret = await agentic_retrieve(
        session,
        namespace_id,
        sc.question,
        params=scope.get("params"),
        domain=scope.get("domain"),
    )
    assertion_checks: list[dict[str, Any]] = []

    all_ok = bool(sc.expected_tier or sc.assertions_json) and not (
        ret.get("incomplete")
        or ret.get("has_more")
        or ret.get("blocked_by_firewall")
        or ret.get("ok") is False
    )
    if sc.expected_tier:
        tier_ok = ret.get("tier") == sc.expected_tier
        if not tier_ok:
            all_ok = False
        assertion_checks.append(
            {
                "type": "expected_tier",
                "passed": tier_ok,
                "detail": (
                    f"路由命中「{_tier_label(sc.expected_tier)}」"
                    if tier_ok
                    else f"期望路由「{_tier_label(sc.expected_tier)}」，实际为「{_tier_label(ret.get('tier'))}」"
                ),
            }
        )

    relation_index = []
    if any(a.get("type") == "relation_exists" for a in sc.assertions_json or []):
        from sqlalchemy.orm import aliased

        src, dst = aliased(OntologyClass), aliased(OntologyClass)
        records = (
            await session.execute(
                select(OntologyRelation, src.name, dst.name, Ontology.slug)
                .join_from(OntologyRelation, src, OntologyRelation.source_class_id == src.id)
                .join_from(OntologyRelation, dst, OntologyRelation.target_class_id == dst.id)
                .join_from(OntologyRelation, Ontology, OntologyRelation.ontology_id == Ontology.id)
                .where(
                    OntologyRelation.namespace_id == namespace_id,
                    OntologyRelation.status == "published",
                    src.status == "published",
                    dst.status == "published",
                    Ontology.status == "published",
                )
            )
        ).all()
        for rel, source, target, ontology in records:
            spec = rel.resolution_spec_json or {}
            relation_index.append(
                dict(
                    source=source,
                    target=target,
                    relation=rel.name,
                    ontology=ontology,
                    source_field=spec.get("source_field"),
                    target_field=spec.get("target_field"),
                )
            )
    for assertion in sc.assertions_json or []:
        if assertion.get("type")=="relation_exists":
            keys=("source","target","source_field","target_field","relation","ontology")
            matches=sum(1 for row in relation_index if all(row[k]==assertion[k] for k in keys if k in assertion))
            ok=bool(assertion.get("source") and assertion.get("target") and matches==1)
            detail=f"{assertion.get('source')} · {assertion.get('source_field') or assertion.get('relation')} → {assertion.get('target')}，匹配 {matches} 条"
        elif assertion.get("type") == "reconcile":
            reference = await agentic_retrieve(
                session,
                namespace_id,
                str(assertion.get("question", "")),
                params=scope.get("params"),
                domain=assertion.get("domain"),
            )
            ok, detail = False, "对账需要来自不同来源的完整标量"
            data = reference.get("data") or []
            key = assertion.get("reference_field") or assertion.get("field")
            if (
                reference.get("source_ids")
                and ret.get("source_ids")
                and set(reference["source_ids"]).isdisjoint(ret["source_ids"])
                and reference.get("tier") == "tier1_governed_metric"
                and not reference.get("incomplete")
                and not reference.get("has_more")
                and len(data) == 1
                and data[0].get(key) is not None
            ):
                ok, detail = _evaluate_assertion(
                    {
                        **assertion,
                        "type": "value_equals",
                        "tolerance": assertion.get("tolerance", 0),
                        "value": data[0][key],
                    },
                    ret,
                )
        else:
            ok, detail = _evaluate_assertion(assertion, ret)
        if not ok:
            all_ok = False
        assertion_checks.append({"type": assertion.get("type"), "passed": ok, "detail": detail})

    data_rows = ret.get("data")
    row_count = len(data_rows) if isinstance(data_rows, list) else 0
    return {
        "scenario_id": str(sc.id),
        "suite": sc.suite,
        "eval_kind": sc.eval_kind,
        "target": ret.get("metric_name") or (ret.get("recipe") or {}).get("name"),
        "mode": scope.get("mode", "fixed"),
        "params": scope.get("params", {}),
        "name": sc.name,
        "question": sc.question,
        "expected_tier": sc.expected_tier,
        "passed": all_ok,
        "tier_used": ret.get("tier"),
        "execution_mode": ret.get("execution_mode"),
        "data_source_name": ret.get("data_source_name"),
        "sql": ret.get("sql"),
        "row_count": row_count,
        "complete": not bool(ret.get("incomplete") or ret.get("has_more")),
        "steps": ret.get("steps_executed", []),
        "ontology_version": ret.get("ontology_version"),
        "llm_calls": ret.get("llm_calls", 0),
        "latency_ms": ret.get("latency_ms", 0),
        "citations_count": len(ret.get("citations") or []),
        "assertions": assertion_checks,
        "answer_preview": str(ret.get("answer", ""))[:360],
    }


async def run_evaluation_suite(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    changeset_id: uuid.UUID | None = None,
    auto_generate_if_empty: bool = True,
    *,
    staged: bool = False,
    suite: str | None = None,
) -> EvalRun:
    """Run active EvalScenarios (optionally filtered by suite) and compute score delta vs baseline."""
    if changeset_id and not staged:
        from fastapi import HTTPException

        from ontopulse.curation.publisher import publish_changeset
        from ontopulse.models.orm import Changeset

        cs = await session.get(Changeset, changeset_id)
        if cs is None or cs.namespace_id != namespace_id:
            raise HTTPException(404, "找不到本空间的提案")
        result = await publish_changeset(
            session, changeset_id, approve_all_pending=True, preview=True
        )
        return (
            await session.scalars(
                select(EvalRun).where(EvalRun.id == uuid.UUID(result["eval_run_id"]))
            )
        ).one()

    stmt = select(EvalScenario).where(
        EvalScenario.namespace_id == namespace_id,
        EvalScenario.is_active.is_(True),
        EvalScenario.eval_kind != "trace_rubric",
    )
    if suite:
        stmt = stmt.where(EvalScenario.suite == suite)
    scenarios = list((await session.scalars(stmt.order_by(EvalScenario.name.asc()))).all())

    if not scenarios and auto_generate_if_empty and not suite:
        await auto_generate_eval_scenarios(session, namespace_id)
        scenarios = list(
            (
                await session.scalars(
                    select(EvalScenario)
                    .where(
                        EvalScenario.namespace_id == namespace_id,
                        EvalScenario.is_active.is_(True),
                        EvalScenario.eval_kind != "trace_rubric",
                    )
                    .order_by(EvalScenario.name.asc())
                )
            ).all()
        )

    from datetime import UTC, datetime

    retired_cls_names = {
        c.lower()
        for c in (
            await session.scalars(
                select(OntologyClass.name).where(
                    OntologyClass.namespace_id == namespace_id,
                    OntologyClass.retire_at.is_not(None),
                    OntologyClass.retire_at <= datetime.now(UTC),
                )
            )
        ).all()
    }
    if retired_cls_names:
        scenarios = [
            s
            for s in scenarios
            if not any(s.name.lower() == f"class_{rn}_sql" for rn in retired_cls_names)
        ]

    from ontopulse.core.security import sha256_json

    suite_hash = sha256_json(
        [(s.name, s.question, s.expected_tier, s.assertions_json, s.scope_json) for s in scenarios]
    )
    prev_baseline = await session.scalar(
        select(EvalRun)
        .where(
            EvalRun.namespace_id == namespace_id,
            EvalRun.is_preview.is_(False),
            EvalRun.suite_hash == suite_hash,
        )
        .order_by(EvalRun.created_at.desc())
        .limit(1)
    )

    results: list[dict[str, Any]] = []
    passed_count = 0

    for sc in scenarios:
        item = await evaluate_single_scenario(session, namespace_id, sc)
        if item.get("passed"):
            passed_count += 1
        results.append(item)

    total = len(scenarios)
    # Never report fake 100% when zero scenarios ran
    score = round(passed_count / total, 4) if total > 0 else 0.0
    delta = (
        round(score - prev_baseline.score, 4)
        if (prev_baseline is not None and total > 0 and prev_baseline.total_scenarios > 0)
        else None
    )

    run = EvalRun(
        namespace_id=namespace_id,
        changeset_id=changeset_id,
        suite_hash=suite_hash,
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

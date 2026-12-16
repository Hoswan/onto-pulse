"""Bounded, read-only set plans. Missing inputs must never look like empty results."""

import json
import re
import time
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.core.security import sha256_json
from ontopulse.models.orm import (
    ExecutionRecipe,
    GrantProfile,
    GroundingLink,
    Ontology,
    OntologyClass,
)
from ontopulse.retrieval.intent import clarify, plan_match

OPERATORS = {
    "group_sum",
    "semi_join",
    "anti_join",
    "summarize",
    "group_by",
    "left_join",
    "ratio",
    "period_change",
}
MAX_ROWS = 10000
Row = dict[str, Any]


def number(value: Any) -> Decimal:
    amount = Decimal(str(value))
    if not amount.is_finite():
        raise ValueError("数值不可用")
    return amount


def scalar(value: Any) -> str | int:
    if type(value) not in (int, str) or value == "":
        raise ValueError("关联键缺失或类型不支持")
    return value


def aggregate(step: Row, outputs: dict[str, Any]) -> list[Row]:
    kind = step["kind"]
    rows = outputs[step["input"]]
    if kind in {"group_by", "ratio", "left_join", "period_change"}:
        from ontopulse.retrieval.operators import transform

        return transform(step, outputs)
    if kind in {"semi_join", "anti_join"}:
        members = set()
        for other in outputs[step["right"]]:
            group = other[step["right_key"]]
            for x in group if isinstance(group, list) else [group]:
                members.add(scalar(x))
        keys = [scalar(row[step["key"]]) for row in rows]
        if len({type(key) for key in (*members, *keys)}) > 1:
            raise ValueError("关联键类型不一致")
        return [
            row
            for row, k in zip(rows, keys, strict=True)
            if (k in members) == (kind == "semi_join")
        ]
    values: dict[Any, Decimal] = {}
    key, field = step["key"], step["field"]
    for row in rows:
        k = scalar(row[key])
        value = number(row[field])
        if kind == "group_sum":
            values[k] = values.get(k, Decimal(0)) + value
        else:
            if k in values and values[k] != value:
                raise ValueError("同一对象有多个不同金额")
            values[k] = value
    if kind == "group_sum":
        return [
            {key: k, field: v}
            for k, v in values.items()
            if "min" not in step or v >= number(step["min"])
        ]
    if kind != "summarize":
        raise ValueError("未知运算")
    total = sum(values.values(), Decimal(0))
    return [
        {
            "ids": sorted(values),
            "count": len(values),
            "amount": int(total) if total == total.to_integral() else format(total, "f"),
        }
    ]


def explain_rows(steps: list[Row], outputs: dict[str, Any]) -> list[Row]:
    """Explain only the final visible rows. Never expose a joined list or raw event stream."""
    final = steps[-1]
    if final.get("kind") != "summarize":
        return []
    indexed = {s.get("id", f"s{i + 1}"): s for i, s in enumerate(steps)}
    rows = outputs[final["input"]]
    facts: list[Row] = [{"id": row[final["key"]], "checks": []} for row in rows]
    step = indexed[final["input"]]
    while step.get("kind") in ("semi_join", "anti_join"):
        right = indexed[step["right"]]
        sums = {}
        key = step["key"]
        if right.get("kind") == "group_sum" and right["key"] == step["right_key"]:
            sums = {item[right["key"]]: item[right["field"]] for item in outputs[step["right"]]}
        for row, fact in zip(rows, facts, strict=True):
            label = right.get("class_name") or step["right"]
            check = {
                "source": label,
                "field": key,
                "value": row[key],
                "test": "included" if step["kind"] == "semi_join" else "excluded_from_list",
            }
            if row[key] in sums:
                check.update(
                    total=format(sums[row[key]], "f"),
                    measure=right["field"],
                    minimum=right.get("min"),
                    source=indexed[right["input"]].get("class_name", label),
                )
            fact["checks"].insert(0, check)
        step = indexed[step["input"]]
    if step.get("kind", "object_query") == "object_query":
        for row, fact in zip(rows, facts, strict=True):
            # Only substantiate filters using values already present in the visible projection.
            for field in step.get("filters", {}):
                if field in row:
                    fact["checks"].append(
                        dict(
                            source=step["class_name"],
                            field=field,
                            value=row[field],
                            test="filter_passed",
                        )
                    )
    return facts if facts and facts[0]["checks"] else []


def validate_graph(steps: list[Row]) -> None:
    if not 1 <= len(steps) <= 24:
        raise ValueError("查询需要 1 到 24 步")
    pending: set[str] = set()
    seen: set[str] = set()
    for i, step in enumerate(steps):
        sid = str(step.get("id") or f"s{i + 1}")
        kind = step.get("kind", "object_query")
        if not re.fullmatch(r"[A-Za-z0-9_]+", sid) or sid in seen or sid == "params":
            raise ValueError("步骤名称重复或无效")
        deps = set()
        if kind in OPERATORS:
            deps.add(step["input"])
            if kind in {"semi_join", "anti_join", "left_join"}:
                deps.add(step["right"])
        elif kind not in {"object_query", "metric", "sql"}:
            raise ValueError("请通过只读业务对象接入 API 或 MCP")
        if "{{" in json.dumps(step):
            if kind != "object_query":
                raise ValueError("仅对象过滤条件允许参数")
            deps.update(
                x
                for x in re.findall(r"\{\{\s*(\w+)\.", json.dumps(step.get("filters", {})))
                if x != "params"
            )
            if "{{" in json.dumps({k: v for k, v in step.items() if k != "filters"}):
                raise ValueError("仅过滤条件允许参数")
        if not deps <= seen:
            raise ValueError("引用的前置步骤不存在")
        pending.difference_update(deps)
        pending.add(sid)
        seen.add(sid)
    if len(pending) != 1:
        raise ValueError("存在未参与最终计算的取数步骤")


async def verify_plan(session: AsyncSession, r: ExecutionRecipe) -> tuple[str, str]:
    from ontopulse.retrieval.resolver import execute_recipe

    spec = getattr(r, "parameters", {}) or {}
    if not isinstance(spec, dict) or any(not isinstance(info, dict) for info in spec.values()):
        raise HTTPException(422, "参数定义无效")
    samples = {
        k: v["sample"] for k, v in (getattr(r, "parameters", {}) or {}).items() if "sample" in v
    }
    result = await execute_recipe(session, r.namespace_id, r, samples)
    if not result.get("ok"):
        raise HTTPException(422, result.get("error", "无法复算"))
    names = sorted(
        {s["class_name"] for s in r.steps_json if s.get("kind", "object_query") == "object_query"}
    )
    links = await session.scalars(
        select(GroundingLink.asset_id)
        .join(OntologyClass, OntologyClass.id == GroundingLink.target_id)
        .where(
            OntologyClass.namespace_id == r.namespace_id,
            OntologyClass.name.in_(names),
            OntologyClass.status == "published",
            GroundingLink.status == "published",
        )
    )
    r.involved_class_names = names
    r.involved_asset_ids = sorted(set(r.involved_asset_ids or []) | {str(i) for i in links})
    r.trust_status = "verified"
    r.stale_reason = ""
    await session.flush()
    rows = result["data"]
    checksum = sha256_json(json.loads(json.dumps(rows, default=str)))
    if len(rows) == 1 and all(k in rows[0] for k in ("amount", "count", "ids")):
        label = r.steps_json[-1].get("label", "")
        unit = r.steps_json[-1].get("unit", "")
        return f"{label}共 {rows[0]['count']} 项，合计 {rows[0]['amount']}{unit}", checksum
    return f"共 {len(rows)} 条记录", checksum


async def publish_plan(session: AsyncSession, onto: Ontology, p: Row) -> tuple[uuid.UUID, str, str]:
    steps = p.get("steps")
    patterns = p.get("question_patterns")
    if (
        not isinstance(steps, list)
        or not steps
        or not all(
            isinstance(s, dict)
            and s.get("kind") in OPERATORS | {"object_query"}
            and (s["kind"] != "object_query" or s.get("class_name"))
            for s in steps
        )
    ):
        raise HTTPException(422, "请使用业务对象和集合运算定义只读方案")
    if (
        not isinstance(patterns, list)
        or not patterns
        or not all(isinstance(x, str) and x.strip() for x in patterns)
    ):
        raise HTTPException(422, "请提供方案可回答的完整问题")
    rec = await session.scalar(
        select(ExecutionRecipe).where(
            ExecutionRecipe.namespace_id == onto.namespace_id, ExecutionRecipe.name == p["name"]
        )
    )
    if rec is None:
        rec = ExecutionRecipe(
            namespace_id=onto.namespace_id, ontology_id=onto.id, name=p["name"], success_count=0
        )
        session.add(rec)
    elif rec.ontology_id is None and rec.trust_status == "candidate":
        rec.ontology_id = onto.id
    elif rec.ontology_id != onto.id:
        raise HTTPException(409, "同名方案已被占用")
    rec.summary = str(p.get("summary") or "")
    rec.question_patterns = patterns
    rec.steps_json = steps
    rec.parameters = p.get("parameters", {})
    rec.involved_asset_ids = list(p.get("involved_asset_ids") or [])
    rec.protocol_kinds = sorted({s["kind"] for s in steps})
    answer, checksum = await verify_plan(session, rec)
    return rec.id, answer, checksum


async def answer_plan(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    question: str,
    grant: GrantProfile | None,
    params: Row | None = None,
    domain: Any = None,
) -> Row | None:
    from ontopulse.retrieval.intent import outcome_intent
    from ontopulse.retrieval.resolver import execute_recipe

    routing_question, bucket = outcome_intent(question)
    t = time.monotonic()
    recipes = await session.scalars(
        select(ExecutionRecipe).where(
            ExecutionRecipe.namespace_id == namespace_id,
            ExecutionRecipe.trust_status.in_(["verified", "stale"]),
        )
    )
    try:
        options = [
            (*plan_match(r, routing_question, params), r)
            for r in recipes
            if not domain or r.ontology_id == domain
        ]
    except ValueError as exc:
        return clarify(str(exc))
    best = max((v[0] for v in options), default=0)
    if not best:
        from ontopulse.retrieval.intent import parse, phrasing

        try:
            remaining, conditions = parse(question, params)
        except ValueError as exc:
            return clarify(str(exc))
        # Do not silently downgrade a scoped decision to unrelated object retrieval.
        candidates = [
            r.name
            for _, _, r in options
            if any(
                len(phrasing(p)) >= 3 and phrasing(p) in phrasing(remaining)
                for p in r.question_patterns
            )
        ]
        if (
            bucket
            or candidates
            and (
                conditions
                or re.search("不含|排除|只看|仅|昨天|上月|去年|今天|上周|未签收|以外", remaining)
            )
        ):
            return clarify("无法确认全部条件，请核对查询范围", candidates)
        return None
    matches = [v for v in options if v[0] == best]
    if len(matches) > 1:
        return clarify("多个口径同时匹配，请选择方案", [v[2].name for v in matches])
    _, params, rec = matches[0]
    from ontopulse.core.auth import record_object

    record_object(rec.name)
    result: Row = {}
    if rec.trust_status == "stale":
        result["error"] = "数据源结构已变化，请重新验证"
    else:
        result = await execute_recipe(session, namespace_id, rec, params, grant)
    ok = bool(result.get("ok"))
    if ok:
        rec.success_count += 1
        rec.last_used_at = datetime.now(UTC)
    else:
        rec.failure_count += 1
        if not grant:
            from ontopulse.worker.alerts import enqueue

            await enqueue(session, namespace_id, "计算未完成", rec.name)
    await session.flush()
    rows = result.get("data", [])
    unit = ""
    summary = f"共 {len(rows)} 条记录"
    if rows and isinstance(rows[0], dict) and set(rows[0]) == {"ids", "count", "amount"}:
        row = rows[0]
        final = rec.steps_json[-1]
        label = final.get("label", "")
        unit = final.get("unit", "")
        summary = f"{label}共 {row['count']} 项，合计 {row['amount']}{unit}。" + (
            "编号 " + "、".join(map(str, row["ids"][:30])) if row["ids"] else ""
        )
        if len(row["ids"]) > 30:
            summary += " 等，完整清单见结果"
    steps = result.get("steps_executed", [])
    from ontopulse.curation.action_policy import offers

    version = (
        await session.scalar(select(Ontology.version).where(Ontology.id == rec.ontology_id))
        if rec.ontology_id
        else None
    )
    actions = await offers(session, rec, result, question, params or {}, grant, version)
    if bucket and ok:
        factual = [a["outcomes"][bucket] for a in actions if "outcomes" in a]
        if len(factual) != 1:
            return clarify("当前范围未找到唯一可查的动作记录，请指定计算方案或核对授权")
        rows = factual
        result["details"] = []
        actions = []
        label = {"completed": "已确认执行", "outstanding": "尚未发送", "uncertain": "待核实"}[
            bucket
        ]
        summary = f"当前匹配范围内{label} {rows[0]['count']} 项，合计 {rows[0]['amount']}{unit}。"
    for offer in actions:
        if (balance := offer.get("outcomes")) and (
            balance["completed"]["count"] or balance["uncertain"]["count"]
        ):
            summary += f"。{offer['label']}已确认 {balance['completed']['amount']}{unit}，待核实 {balance['uncertain']['amount']}{unit}，尚未发送 {balance['outstanding']['amount']}{unit}。"
    return {
        "ok": ok,
        "incomplete": not ok,
        "tier": "tier2_recipe",
        "resolution": "recipe_hit",
        **({"outcome": bucket} if bucket else {}),
        "ontology_version": version,
        **({"actions": actions} if actions else {}),
        "fast_path": True,
        "execution_mode": "recipe",
        "recipe": {
            "id": str(rec.id),
            "name": rec.name,
            "summary": rec.summary,
            "success_count": rec.success_count,
        },
        "answer": summary if ok else "暂不能给出完整结论。" + result.get("error", "依赖不可用"),
        "data": rows,
        "details": result.get("details", []),
        "evidence": result.get("evidence", []) if not bucket else [],
        "scope": params or {},
        "watermarks": result.get("watermarks", []),
        "source_ids": result.get("source_ids", []),
        "unit": rec.steps_json[-1].get("unit", "") if rec.steps_json else "",
        "steps_executed": steps,
        "trace": steps,
        "latency_ms": int((time.monotonic() - t) * 1000),
        "llm_calls": 0,
        "citations": [
            {
                "type": "ontology_class",
                "kind": "class",
                "name": x,
                "ref": "class:" + x,
                "summary": x,
            }
            for x in rec.involved_class_names
        ],
    }

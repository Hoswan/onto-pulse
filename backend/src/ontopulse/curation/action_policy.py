"""Declarative predicates and projections over verified, permission-scoped plan results."""

import json
import uuid
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.core.auth import actor
from ontopulse.core.security import encrypt_config, sha256_json
from ontopulse.models.orm import (
    ActionClaim,
    ActionRequest,
    ExecutionRecipe,
    GrantProfile,
    Ontology,
    OntologyAction,
)
from ontopulse.retrieval.plans import number

Row = dict[str, Any]


class Condition(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    label: str = Field(min_length=1, max_length=120)
    scope: Literal["summary", "each", "params"]
    field: str = Field(pattern=r"^\w{1,128}$")
    op: Literal["eq", "ne", "in", "contains", "gt", "gte", "lt", "lte"]
    value: str | int | float | list[str | int]
    failure_policy: Literal["block", "warn"] = "block"

    @model_validator(mode="after")
    def validate_operand(self) -> "Condition":
        if self.scope == "summary" and self.field not in {"amount", "count"}:
            raise ValueError("汇总条件只支持金额或数量")
        if (self.op == "in") != isinstance(self.value, list) or self.value == []:
            raise ValueError("范围条件需要非空列表")
        if self.op not in ("eq", "ne", "in", "contains"):
            try:
                number(self.value)
            except InvalidOperation as exc:
                raise ValueError("比较条件需要数值") from exc
        return self

    def matches(self, row: Row) -> bool:
        left = row.get(self.field)
        if left is None or isinstance(left, (bool, list, dict)):
            return False
        if self.op == "in" and isinstance(self.value, list):
            return left in self.value
        if self.op == "eq":
            return left == self.value
        if self.op == "ne":
            return left != self.value
        if self.op == "contains":
            return str(self.value).lower() in str(left).lower()
        try:
            a, b = number(left), number(self.value)
        except (InvalidOperation, ValueError):
            return False
        return {"gt": a > b, "gte": a >= b, "lt": a < b, "lte": a <= b}[self.op]


class FactCheck(BaseModel):
    """Declarative cross-ontology real-time fact guardrail evaluated before submit/approve/execute."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    label: str = Field(min_length=1, max_length=160)
    target_class: str = Field(min_length=1, max_length=128)
    filters: dict[str, Any] = Field(default_factory=dict)
    op: Literal[
        "count_eq",
        "count_gt",
        "count_gte",
        "count_lt",
        "count_lte",
        "any_field_eq",
        "no_field_eq",
        "all_field_eq",
    ] = "count_eq"
    field: str = Field(default="", max_length=128)
    value: str | int | float | bool = 0
    failure_policy: Literal["block", "warn"] = "block"

    @model_validator(mode="after")
    def validate_fact_check(self) -> "FactCheck":
        if self.op.endswith("_field_eq") and not self.field:
            raise ValueError("字段类跨本体护栏必须指定 field")
        if self.op.startswith("count_"):
            try:
                number(self.value)
            except (InvalidOperation, ValueError) as exc:
                raise ValueError("计数类跨本体护栏需要数值阈值") from exc
        return self

    def resolve_filters(self, params: Row) -> dict[str, Any]:
        resolved: dict[str, Any] = {}
        for k, raw in self.filters.items():
            if isinstance(raw, str) and raw.startswith("{{params.") and raw.endswith("}}"):
                param_key = raw[len("{{params.") : -2].strip()
                if param_key not in params or params[param_key] in (None, ""):
                    raise ValueError(f"缺少跨本体护栏所需参数：{param_key}")
                resolved[k] = params[param_key]
            else:
                resolved[k] = raw
        return resolved

    def matches_rows(self, rows: list[Row]) -> bool:
        cnt = len(rows)
        if self.op.startswith("count_"):
            target = number(self.value)
            actual = Decimal(cnt)
            return {
                "count_eq": actual == target,
                "count_gt": actual > target,
                "count_gte": actual >= target,
                "count_lt": actual < target,
                "count_lte": actual <= target,
            }[self.op]
        if self.op == "any_field_eq":
            return any(r.get(self.field) == self.value for r in rows)
        if self.op == "no_field_eq":
            return all(r.get(self.field) != self.value for r in rows)
        if self.op == "all_field_eq":
            return bool(rows) and all(r.get(self.field) == self.value for r in rows)
        return False


class ActionPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["decision_batch", "generic"] = "decision_batch"
    recipe: str = Field(default="", max_length=128)
    bindings: dict[str, Literal["ids", "amount", "count", "items"]] = Field(default_factory=dict)
    conditions: list[Condition] = Field(default_factory=list, max_length=24)
    fact_checks: list[FactCheck] = Field(default_factory=list, max_length=12)
    submit_roles: list[Literal["admin", "steward", "data_engineer", "consumer"]] = Field(
        default=["admin", "steward", "data_engineer"], min_length=1
    )
    review_roles: list[Literal["admin", "steward"]] = Field(
        default=["admin", "steward"], min_length=1
    )
    submit_grants: list[uuid.UUID] = Field(default_factory=list)
    review_grants: list[uuid.UUID] = Field(default_factory=list)
    # Empty thresholds preserve the default, one independent reviewer.
    auto_approve_up_to: Decimal | None = Field(default=None, gt=0, allow_inf_nan=False)
    second_review_above: Decimal | None = Field(default=None, ge=0, allow_inf_nan=False)
    second_review_grants: list[uuid.UUID] = Field(default_factory=list)
    receipt_path: str = Field(default="", pattern=r"^(?:/[a-zA-Z0-9_/-]+/\{request_id\})?$")
    once_per_object: bool = False
    ttl_minutes: int = Field(default=30, ge=1, le=1440)
    receipt_field: str = Field(default="", pattern=r"^\w{0,80}$")

    @model_validator(mode="after")
    def check(self) -> "ActionPolicy":
        if set(self.submit_grants) == set(self.review_grants) and len(set(self.submit_grants)) == 1:
            raise ValueError("请指定不同的申请与审批凭据")
        if self.receipt_path and not self.receipt_field:
            raise ValueError("配置对账路径时必须指定回执字段")
        if self.auto_approve_up_to is not None:
            if (
                not self.recipe
                or not self.once_per_object
                or not self.submit_grants
                or not self.receipt_field
            ):
                raise ValueError("自动审批需要方案、指定申请人、逐对象防重和回执")
            if (
                self.second_review_above is not None
                and self.auto_approve_up_to > self.second_review_above
            ):
                raise ValueError("自动审批不得覆盖复审范围")
        if self.second_review_above is not None:
            if (
                not self.recipe
                or not self.second_review_grants
                or not self.review_grants
                or set(self.second_review_grants) & set(self.review_grants)
            ):
                raise ValueError("分级审批需要方案和两组不同的审批人")
        elif self.second_review_grants:
            raise ValueError("请指定复审阈值")
        if self.recipe:
            if not {"ids", "items"}.intersection(self.bindings.values()) or not all(self.bindings):
                raise ValueError("必须绑定对象编号或明细")
        else:
            if self.bindings or self.once_per_object:
                raise ValueError("业务查询角色与对象约束必须绑定已验证的计算方案")
            if "consumer" in self.submit_roles and not (
                self.mode == "generic"
                and (self.submit_grants or self.conditions or self.fact_checks)
            ):
                raise ValueError("业务查询角色与对象约束必须绑定已验证的计算方案")
            if any(c.scope != "params" for c in self.conditions):
                raise ValueError("未绑定计算方案时，护栏条件仅支持 params 作用域")
        return self

    def evaluate_param_guardrails(self, params: Row) -> tuple[list[str], list[str]]:
        """Evaluate stateless parameter guardrails (mode='generic' or any action with scope='params')."""
        passed: list[str] = []
        warnings: list[str] = []
        for rule in self.conditions:
            if rule.scope != "params":
                continue
            if rule.matches(params):
                passed.append(rule.label)
            elif rule.failure_policy == "warn":
                warnings.append(rule.label)
            else:
                raise ValueError("未满足护栏条件：" + rule.label)
        return passed, warnings

    def levels(self, proof: Row) -> int:
        if not self.recipe:
            return 1
        amount = number(proof["summary"]["amount"])
        if self.second_review_above is not None and amount > self.second_review_above:
            return 2
        if (
            self.auto_approve_up_to is not None
            and 0 < amount <= self.auto_approve_up_to
            and all(number(i["amount"]) > 0 for i in proof["items"])
        ):
            return 0
        return 1

    def allows(
        self, grant: GrantProfile | None, *, review: bool = False, second: bool = False
    ) -> bool:
        role = grant.role if grant else "admin"
        allow = (
            (self.second_review_grants if second else self.review_grants)
            if review
            else self.submit_grants
        )
        return role in (self.review_roles if review else self.submit_roles) and (
            not allow or (grant is not None and grant.id in allow)
        )


async def evaluate_fact_guardrails(
    db: AsyncSession,
    namespace_id: uuid.UUID,
    policy: ActionPolicy,
    params: Row,
    grant: GrantProfile | None = None,
) -> tuple[list[str], list[str], list[Row]]:
    """Query live published ontology facts before action submit/approve/execute."""
    if not policy.fact_checks:
        return [], [], []

    from ontopulse.retrieval.resolver import query_ontology_object

    passed: list[str] = []
    warnings: list[str] = []
    evidences: list[Row] = []

    for fc in policy.fact_checks:
        try:
            resolved_filters = fc.resolve_filters(params)
        except ValueError as exc:
            if fc.failure_policy == "warn":
                warnings.append(f"{fc.label}（{exc}）")
                continue
            raise ValueError(f"未满足跨本体事实护栏：{fc.label}（{exc}）") from exc

        res = await query_ontology_object(
            db,
            namespace_id=namespace_id,
            class_name=fc.target_class,
            filters=resolved_filters,
            limit=100,
            grant=grant,
        )
        if not res.get("ok") or res.get("incomplete"):
            reason = str(res.get("error") or "目标本体数据不可用或返回不完整")
            evidences.append(
                {
                    "label": fc.label,
                    "target_class": fc.target_class,
                    "filters": resolved_filters,
                    "passed": False,
                    "error": reason,
                }
            )
            if fc.failure_policy == "warn":
                warnings.append(f"{fc.label}（核验降级：{reason}）")
                continue
            raise ValueError(f"无法核验跨本体事实护栏：{fc.label}（{reason}）")

        rows = list(res.get("rows") or [])
        ok = fc.matches_rows(rows)
        evidences.append(
            {
                "label": fc.label,
                "target_class": fc.target_class,
                "filters": resolved_filters,
                "row_count": len(rows),
                "op": fc.op,
                "passed": ok,
                "failure_policy": fc.failure_policy,
            }
        )
        if ok:
            passed.append(fc.label)
        elif fc.failure_policy == "warn":
            warnings.append(fc.label)
        else:
            raise ValueError(f"未满足跨本体事实护栏：{fc.label}")

    return passed, warnings, evidences


def policy_for(action: OntologyAction) -> ActionPolicy:
    return ActionPolicy.model_validate(action.policy_json.get("policy", {}))


def plan_digest(recipe: ExecutionRecipe) -> str:
    return sha256_json([recipe.id, recipe.steps_json, recipe.parameters, recipe.involved_asset_ids])


async def pin_policy(
    db: AsyncSession, onto: Ontology, policy: ActionPolicy, source: str | None
) -> Row:
    config: Row = {"policy": policy.model_dump(mode="json")}
    if source:
        config["destination"] = sha256_json(source)
    for review, ids in [
        (False, policy.submit_grants),
        (True, policy.review_grants + policy.second_review_grants),
    ]:
        for gid in ids:
            grant = await db.get(GrantProfile, gid)
            if (
                not grant
                or not grant.is_active
                or grant.namespace_id != onto.namespace_id
                or not policy.allows(
                    grant, review=review, second=review and gid in policy.second_review_grants
                )
            ):
                raise HTTPException(422, "指定凭据的工作空间、状态或岗位与规则不符")
    if policy.recipe:
        rec = await db.scalar(
            select(ExecutionRecipe).where(
                ExecutionRecipe.namespace_id == onto.namespace_id,
                ExecutionRecipe.ontology_id == onto.id,
                ExecutionRecipe.name == policy.recipe,
                ExecutionRecipe.trust_status == "verified",
            )
        )
        if (
            not rec
            or not rec.steps_json
            or rec.steps_json[-1].get("kind") != "summarize"
            or not source
        ):
            raise HTTPException(422, "请选择同一业务域的已验证汇总方案及可用动作来源")
        config["plan"] = plan_digest(rec)
    return config


def project(policy: ActionPolicy, recipe: ExecutionRecipe, result: Row) -> tuple[Row, Row]:
    """Only selected output fields leave the system, never the full query result."""
    data = result.get("data", [])
    rows = result.get("details", [])
    if not result.get("ok") or result.get("incomplete") or len(data) != 1 or not rows:
        raise ValueError("没有完整、可执行的业务明细")
    summary = data[0]
    step = recipe.steps_json[-1]
    if not summary.get("ids") or len(rows) != len(summary["ids"]) or len(rows) != summary["count"]:
        raise ValueError("对象编号重复或明细不完整")
    rows = sorted(rows, key=lambda r: r[step["key"]])
    if [r[step["key"]] for r in rows] != summary["ids"]:
        raise ValueError("明细编号与汇总结果不一致")
    if sum((number(r[step["field"]]) for r in rows), Decimal(0)) != number(summary["amount"]):
        raise ValueError("明细金额与合计不符")
    for rule in policy.conditions:
        if not all(rule.matches(r) for r in ([summary] if rule.scope == "summary" else rows)):
            raise ValueError("未满足条件：" + rule.label)
    items = [{"id": r[step["key"]], "amount": r[step["field"]]} for r in rows]
    facts = {**summary, "items": items}
    params = {name: facts[key] for name, key in policy.bindings.items()}
    proof = {
        "summary": summary,
        "evidence": result.get("evidence", []),
        "items": items,
        "unit": step.get("unit", ""),
        "recipe": recipe.name,
        "basis": recipe.summary,
        "fingerprint": sha256_json(
            [
                rows,
                summary,
                sorted(result.get("source_ids", [])),
                sorted(result.get("evidence", []), key=lambda x: str(x["id"])),
            ]
        ),
        "checks": ["对象编号唯一，明细与汇总一致", *[r.label for r in policy.conditions]],
    }
    return json.loads(json.dumps(params, default=str)), json.loads(json.dumps(proof, default=str))


def claim_keys(action: OntologyAction, proof: Row) -> list[str]:
    if not policy_for(action).once_per_object:
        return []
    return sorted(
        {sha256_json([action.namespace_id, action.name, str(k)]) for k in proof["summary"]["ids"]}
    )


async def unclaimed(db: AsyncSession, keys: list[str]) -> None:
    if keys and await db.scalar(select(ActionClaim.key).where(ActionClaim.key.in_(keys)).limit(1)):
        raise ValueError("包含已提交或待核实的对象，请先核对执行记录")


async def outcomes(
    db: AsyncSession, action: OntologyAction, recipe: ExecutionRecipe, result: Row
) -> Row:
    """Intersect claims with this authorized result. Never expose other rows in a batch."""
    from ontopulse.curation.approval import evidence

    final = recipe.steps_json[-1]
    visible = {
        sha256_json([action.namespace_id, action.name, str(r[final["key"]])]): r
        for r in result["details"]
    }
    claims = await db.execute(
        select(ActionClaim.key, ActionRequest)
        .join(ActionRequest, ActionClaim.request_id == ActionRequest.id)
        .where(
            ActionClaim.key.in_(list(visible)), ActionRequest.namespace_id == action.namespace_id
        )
    )
    claimed = dict(claims.tuples().all())
    original: dict[uuid.UUID, dict[str, Any]] = {}
    totals: Row = {}
    for key, r in visible.items():
        item = r[final["key"]]
        amount = r[final["field"]]
        state = "outstanding"
        if row := claimed.get(key):
            state = "completed" if row.state == "succeeded" else "uncertain"
            if row.id not in original:
                original[row.id] = {
                    str(i["id"]): i["amount"] for i in evidence(row).get("items", [])
                }
            amount = original[row.id].get(str(item), amount)
        bucket = totals.setdefault(state, {"ids": [], "amount": Decimal(0)})
        bucket["ids"].append(item)
        bucket["amount"] += number(amount)
    for state in ("outstanding", "completed", "uncertain"):
        bucket = totals.setdefault(state, {"ids": [], "amount": Decimal(0)})
        bucket["ids"].sort()
        bucket["count"] = len(bucket["ids"])
        amount = bucket["amount"]
        bucket["amount"] = int(amount) if amount == amount.to_integral() else format(amount, "f")
    return totals


async def offers(
    db: AsyncSession,
    recipe: ExecutionRecipe,
    result: Row,
    question: str,
    scope: Row,
    grant: GrantProfile | None,
    version: int | None,
) -> list[Row]:
    if not version or not result.get("ok") or actor.get().startswith("task:"):
        return []
    actions = await db.scalars(
        select(OntologyAction).where(
            OntologyAction.namespace_id == recipe.namespace_id,
            OntologyAction.ontology_id == recipe.ontology_id,
            OntologyAction.status == "published",
            OntologyAction.policy_json["policy"]["recipe"].astext == recipe.name,
        )
    )
    found = []
    for action in actions:
        policy = policy_for(action)
        if not policy.allows(grant):
            continue
        offer: Row = {
            "name": action.name,
            "label": action.display_name,
            "description": action.description,
            "ttl_minutes": policy.ttl_minutes,
            "once_per_object": policy.once_per_object,
        }
        try:
            if plan_digest(recipe) != action.policy_json.get("plan"):
                raise ValueError("计算方案已变更，请重新评审动作定义")
            if policy.once_per_object and result.get("details"):
                offer["outcomes"] = await outcomes(db, action, recipe, result)
            params, proof = project(policy, recipe, result)
            offer["required_levels"] = policy.levels(proof)
            offer["can_resume"] = policy.once_per_object and bool(policy.receipt_field)
            await unclaimed(db, claim_keys(action, proof))
            from ontopulse.curation.approval import validate_params

            validate_params(action, params)
            offer["checks"] = proof["checks"]
            offer["token"] = encrypt_config(
                {
                    "issued": datetime.now(UTC).timestamp(),
                    "actor": actor.get(),
                    "action": str(action.id),
                    "grant": str(grant.id) if grant else None,
                    "version": version,
                    "scope": scope,
                    "question": question,
                    "fingerprint": proof["fingerprint"],
                    "params": sha256_json(params),
                    "policy": sha256_json(action.policy_json),
                }
            )
        except ValueError as exc:
            offer["blocked"] = str(exc)
        offer["available"] = "token" in offer
        found.append(offer)
    return found

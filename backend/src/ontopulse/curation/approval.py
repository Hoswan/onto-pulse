"""One approved decision, one dispatch. Commit the reservation before any external I/O."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jsonschema
from cryptography.fernet import InvalidToken
from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.core.auth import actor, profile_id, record_object
from ontopulse.core.security import decrypt_config, encrypt_config, sha256_json
from ontopulse.curation.action_policy import (
    claim_keys,
    plan_digest,
    policy_for,
    project,
    unclaimed,
)
from ontopulse.models.orm import (
    ActionClaim,
    ActionRequest,
    DataSource,
    ExecutionRecipe,
    GrantProfile,
    Ontology,
    OntologyAction,
)
from ontopulse.retrieval.intent import scope_labels

Row = dict[str, Any]


def event(row: ActionRequest, state: str, note: str = "", *, identity: str | None = None) -> None:
    row.state = state
    row.history = [
        *(row.history or []),
        {
            "at": datetime.now(UTC).isoformat(),
            "actor": identity or actor.get(),
            "state": state,
            "note": note[:500],
        },
    ]


def evidence(row: ActionRequest) -> Row:
    return decrypt_config(row.evidence) if row.evidence else {}


async def participant(
    db: AsyncSession, ns: uuid.UUID, identity: str, gid: str | None
) -> GrantProfile | None:
    if not gid:
        if identity not in ("admin", "local"):
            raise ValueError("该身份无权参与业务动作")
        return None
    profile = await db.get(
        GrantProfile, uuid.UUID(gid), with_for_update={"read": True}, populate_existing=True
    )
    if not profile or not profile.is_active or profile.namespace_id != ns:
        raise ValueError("岗位授权已失效")
    return profile


def current_grant() -> str | None:
    return str(profile_id.get()) if profile_id.get() else None


async def current_action(db: AsyncSession, ns: uuid.UUID, name: str) -> OntologyAction:
    action = await db.scalar(
        select(OntologyAction)
        .where(
            OntologyAction.namespace_id == ns,
            OntologyAction.name == name,
            OntologyAction.status == "published",
        )
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    )
    if not action:
        raise ValueError("该业务动作未发布或已停用")
    record_object(action.name)
    return action


def validate_params(action: OntologyAction, params: Row) -> None:
    schema = action.input_schema_json or {}
    if any(key in str(schema) for key in ("$ref", "$dynamicRef")):
        raise ValueError("参数结构须内联")
    if any(params.get(p) in (None, "") for p in schema.get("required", [])):
        raise ValueError("缺少必填业务参数")
    try:
        jsonschema.Draft202012Validator(schema).validate(params)
    except jsonschema.ValidationError as exc:
        raise ValueError("请核对动作参数类型和取值") from exc


async def verify(
    db: AsyncSession, action: OntologyAction, ctx: Row, params: Row
) -> tuple[Row, str]:
    """Rebuild each decision with the original actor's *current* grant, including row filters."""
    from ontopulse.retrieval.resolver import execute_recipe

    policy = policy_for(action)
    grant = await participant(db, action.namespace_id, ctx["applicant"], ctx["grant"])
    ctx.setdefault("applicant_name", grant.name if grant else "管理员")
    if not policy.allows(grant):
        raise ValueError("当前岗位无权申请或执行这个动作")
    src = (
        await db.get(
            DataSource,
            action.data_source_id,
            with_for_update={"read": True},
            populate_existing=True,
        )
        if action.data_source_id
        else None
    )
    if src:
        ctx.setdefault("target_name", src.name)
    if src and src.namespace_id != action.namespace_id:
        raise ValueError("来源不可用")
    if "destination" in action.policy_json and (
        not src or sha256_json(src.encrypted_config) != action.policy_json["destination"]
    ):
        raise ValueError("目标系统配置已变更，请重新评审动作")
    if ctx["action"] != str(action.id) or ctx["policy"] != sha256_json(action.policy_json):
        raise ValueError("动作定义已更新，请重新查询")
    if policy.recipe:
        record_object(policy.recipe)
        version = await db.scalar(
            select(Ontology.version)
            .where(Ontology.id == action.ontology_id, Ontology.status == "published")
            .with_for_update(read=True)
        )
        recipe = await db.scalar(
            select(ExecutionRecipe)
            .where(
                ExecutionRecipe.namespace_id == action.namespace_id,
                ExecutionRecipe.ontology_id == action.ontology_id,
                ExecutionRecipe.name == policy.recipe,
                ExecutionRecipe.trust_status == "verified",
            )
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )
        if (
            not version
            or ctx["version"] != version
            or not recipe
            or plan_digest(recipe) != action.policy_json["plan"]
        ):
            raise ValueError("业务口径已变更或失效，请重新查询")
        result = await execute_recipe(db, action.namespace_id, recipe, ctx["scope"], grant)
        generated, proof = project(policy, recipe, result)
        if ctx["fingerprint"] != proof["fingerprint"] or ctx["params"] != sha256_json(generated):
            raise ValueError("对象、金额或依据已变化，请重新查询并申请")
        ctx.update(proof)
        ctx["scope_labels"] = scope_labels(recipe.parameters, ctx["scope"])
        ctx["sources"] = sorted(result.get("source_ids", []))
        ctx.setdefault(
            "steps",
            [
                {
                    key: s[key]
                    for key in ("step", "class_name", "kind", "row_count", "started_at")
                    if key in s
                }
                for s in result.get("steps_executed", [])
            ],
        )
        params = generated
        await unclaimed(db, claim_keys(action, ctx))
    validate_params(action, params)
    passed_param_checks, param_warnings = policy.evaluate_param_guardrails(params)
    if passed_param_checks:
        ctx["checks"] = [*list(ctx.get("checks") or []), *passed_param_checks]
    if param_warnings:
        ctx["warnings"] = [*list(ctx.get("warnings") or []), *param_warnings]
    if policy.fact_checks:
        from ontopulse.curation.action_policy import evaluate_fact_guardrails

        fact_passed, fact_warnings, fact_evidence = await evaluate_fact_guardrails(
            db, action.namespace_id, policy, params, grant
        )
        if fact_passed:
            ctx["checks"] = [*list(ctx.get("checks") or []), *fact_passed]
        if fact_warnings:
            ctx["warnings"] = [*list(ctx.get("warnings") or []), *fact_warnings]
        ctx["fact_evidence"] = fact_evidence
    return params, sha256_json(
        [
            ctx["action"],
            action.binding_kind,
            action.binding_spec_json,
            action.input_schema_json,
            params,
            ctx["policy"],
            ctx.get("fingerprint"),
            ctx.get("scope"),
            action.data_source_id,
            src.encrypted_config if src else None,
        ]
    )


async def wake_on_approval(db: AsyncSession, row: ActionRequest) -> None:
    if row.state == "approved" and row.resume:
        await db.execute(text("SELECT pg_notify('ontopulse_approval', '')"))


async def submit(
    db: AsyncSession,
    action: OntologyAction,
    params: Row,
    token: str | None,
    note: str,
    *,
    preview: bool = False,
    resume: bool = False,
) -> tuple[ActionRequest, Row]:
    now = datetime.now(UTC)
    policy = policy_for(action)
    ctx: Row = {
        "action": str(action.id),
        "policy": sha256_json(action.policy_json),
        "grant": current_grant(),
    }
    if policy.recipe:
        if params or not token:
            raise ValueError("请从查询结果申请，不能手填或修改业务参数")
        try:
            ctx = decrypt_config(token)
            if (
                ctx["actor"] != actor.get()
                or ctx["grant"] != current_grant()
                or not 0 <= now.timestamp() - ctx["issued"] <= policy.ttl_minutes * 60
            ):
                raise ValueError("决策已过期或不属于当前用户，请重新查询")
        except (InvalidToken, KeyError, TypeError) as exc:
            raise ValueError("无效的决策凭证") from exc
    elif token:
        raise ValueError("该动作未绑定计算方案")
    ctx.update(
        applicant=actor.get(),
        label=action.display_name,
        action_name=action.name,
        reviewers=[str(g) for g in policy.review_grants],
        second_reviewers=[str(g) for g in policy.second_review_grants],
        approvals=[],
        receipt_path=policy.receipt_path,
        receipt_field=policy.receipt_field,
        destination_digest=action.policy_json.get("destination"),
        review_roles=policy.review_roles,
        destination=str(action.data_source_id),
        impact=action.description,
    )

    params, digest = await verify(db, action, ctx, params)
    ctx["levels"] = policy.levels(ctx)
    ctx["resume"] = resume
    if resume and (not policy.recipe or not policy.once_per_object or not policy.receipt_field):
        raise ValueError("自动续办需要受控方案、防重和回执")
    uid = uuid.uuid4()
    row = ActionRequest(
        id=uid,
        resume=resume,
        namespace_id=action.namespace_id,
        action_name=action.name,
        actor=actor.get(),
        digest=sha256_json([uid, digest]),
        payload=encrypt_config(params),
        evidence=encrypt_config(ctx),
        expires_at=now + timedelta(minutes=policy.ttl_minutes),
    )
    if preview:
        row.state = "preview"
        return row, params
    event(row, "pending", note)
    if ctx["levels"] == 0:
        row.reviewer = "policy:" + str(action.id)
        event(row, "approved", "符合已发布的低风险自动审批规则", identity=row.reviewer)
    db.add(row)
    await db.flush()
    await wake_on_approval(db, row)
    return row, params


async def locked(db: AsyncSession, ns: uuid.UUID, uid: uuid.UUID, state: str) -> ActionRequest:
    row = await db.scalar(
        select(ActionRequest)
        .where(ActionRequest.namespace_id == ns, ActionRequest.id == uid)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if not row or row.state != state or row.expires_at <= datetime.now(UTC) or not row.evidence:
        raise ValueError("申请已失效、已处理或尚未批准")
    return row


async def recheck(db: AsyncSession, action: OntologyAction, row: ActionRequest, ctx: Row) -> Row:
    params, digest = await verify(db, action, ctx, decrypt_config(row.payload))
    if row.digest != sha256_json([row.id, digest]) or row.expires_at <= datetime.now(UTC):
        raise ValueError("审批已过期或参数有变化，请重新申请")
    return params


def already_reviewed(ctx: Row) -> bool:
    return any(
        r["actor"] == actor.get() or (current_grant() and r["grant"] == current_grant())
        for r in ctx.get("approvals", [])
    )


async def validate_reviewers(
    db: AsyncSession, action: OntologyAction, row: ActionRequest, ctx: Row
) -> None:
    policy = policy_for(action)
    if ctx.get("levels") == 0:
        if row.reviewer != "policy:" + str(action.id) or policy.levels(ctx) != 0:
            raise ValueError("自动审批条件已变化")
        return
    chain = ctx.get("approvals")
    if chain is None:
        chain = [{"actor": row.reviewer, "grant": ctx.get("review_grant")}]
    if row.state == "approved" and len(chain) != ctx.get("levels", 1):
        raise ValueError("尚未完成全部审批")
    for index, item in enumerate(chain):
        reviewer = await participant(db, action.namespace_id, item["actor"], item["grant"])
        if not policy.allows(reviewer, review=True, second=index > 0):
            raise ValueError("审批人权限已失效")


async def review(
    db: AsyncSession, ns: uuid.UUID, uid: uuid.UUID, approve: bool, note: str = ""
) -> Row:
    try:
        row = await locked(db, ns, uid, "pending")
        ctx = evidence(row)
        action = await current_action(db, ns, row.action_name)
        reviewer = await participant(db, ns, actor.get(), current_grant())
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    if row.actor == actor.get() or (ctx["grant"] and ctx["grant"] == current_grant()):
        raise HTTPException(403, "需要另一位负责人审批")
    chain = ctx.setdefault("approvals", [])
    if (
        already_reviewed(ctx)
        or not policy_for(action).allows(reviewer, review=True, second=bool(chain))
        or ctx["action"] != str(action.id)
        or ctx["policy"] != sha256_json(action.policy_json)
    ):
        raise HTTPException(403, "当前岗位不符合该动作的审批条件")
    if approve:
        try:
            await validate_reviewers(db, action, row, ctx)
            await recheck(db, action, row, ctx)
        except ValueError as exc:
            event(row, "invalidated", str(exc))
            return {"ok": False, "state": row.state, "error": str(exc)}
    row.reviewer = actor.get()
    ctx["review_grant"] = current_grant()
    ctx["reviewer_name"] = reviewer.name if reviewer else "管理员"
    if approve:
        chain.append(dict(actor=actor.get(), grant=current_grant(), name=ctx["reviewer_name"]))
    row.evidence = encrypt_config(ctx)
    if approve and len(chain) < ctx.get("levels", 1):
        event(row, "first_approved", note)
        row.state = "pending"
    else:
        event(row, "approved" if approve else "rejected", note)
    await wake_on_approval(db, row)
    return {
        "ok": True,
        "state": row.state,
        "event": row.history[-1]["state"],
        "request_id": str(uid),
        "completed_levels": len(chain),
        "required_levels": ctx.get("levels", 1),
        "resume": row.resume,
    }


async def reserve(
    db: AsyncSession, action: OntologyAction, uid: uuid.UUID, params: Row
) -> tuple[ActionRequest, Row]:
    row = await locked(db, action.namespace_id, uid, "approved")
    ctx = evidence(row)
    if (
        row.actor != actor.get()
        or ctx["grant"] != current_grant()
        or not row.reviewer
        or row.reviewer == row.actor
        or action.name != row.action_name
    ):
        raise ValueError("必须由原申请人执行已批准的动作")
    if params and sha256_json(params) != sha256_json(decrypt_config(row.payload)):
        raise ValueError("执行参数与已批准内容不符")
    try:
        await validate_reviewers(db, action, row, ctx)
        validated = await recheck(db, action, row, ctx)
        keys = claim_keys(action, ctx)
        if keys:
            try:
                async with db.begin_nested():
                    db.add_all(ActionClaim(key=k, request_id=row.id) for k in keys)
                    await db.flush()
            except IntegrityError as exc:
                raise ValueError("已有相同业务对象提交，请核对执行记录") from exc
    except ValueError as exc:
        event(row, "invalidated", str(exc))
        raise
    event(row, "dispatching")
    await db.commit()
    return row, validated

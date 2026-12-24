"""Manual changes share the same evaluation and version boundary as mined ones."""

from typing import Any

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.curation.revisions import basis
from ontopulse.models.orm import (
    Changeset,
    ChangesetItem,
    DataSource,
    Namespace,
    Ontology,
    OntologyAction,
    OntologyClass,
    OntologyRelation,
)


async def propose(
    db: AsyncSession, ns: Namespace, kind: str, payload: dict[str, Any], domain: str = "manual"
) -> dict[str, Any]:
    onto = await db.scalar(
        select(Ontology).where(Ontology.namespace_id == ns.id, Ontology.slug == domain)
    )
    if not onto:
        onto = Ontology(
            namespace_id=ns.id,
            slug=domain,
            name="业务定义" if domain == "manual" else domain,
            base_iri=f"https://ontopulse.dev/{ns.slug}/{domain}#",
            kind="induced",
            version=1,
            status="draft",
        )
        db.add(onto)
        await db.flush()
    name = payload["name"]
    title = {
        "action": "业务动作",
        "metric": "业务指标",
        "recipe": "计算方案",
        "import": "导入本体",
        "retire_action": "停用动作",
    }[kind]
    cs = Changeset(
        namespace_id=ns.id,
        ontology_id=onto.id,
        title=f"{title} · {name}",
        origin="byoo_import" if kind == "import" else "manual",
        status="in_review",
        summary_json={**await basis(db, onto), "total_items": 1},
    )
    db.add(cs)
    await db.flush()
    item = ChangesetItem(
        changeset_id=cs.id,
        entity_kind=kind,
        payload_json=payload,
        decision_dossier={"rationale": f"{title}需经试算和评审后生效"},
    )
    db.add(item)
    await db.flush()
    return {
        "id": str(item.id),
        "changeset_id": str(cs.id),
        "name": name,
        "status": "in_review",
        "ontology_slug": domain,
    }


async def apply_manual(
    db: AsyncSession, onto: Ontology, cs: Changeset, item: ChangesetItem
) -> None:
    p = item.payload_json
    if item.entity_kind == "import":
        if cs.origin != "byoo_import" or onto.kind != "byoo" or onto.status != "draft":
            raise HTTPException(409, "导入范围不匹配")
        for model in (OntologyClass, OntologyRelation):
            await db.execute(
                update(model)
                .where(model.ontology_id == onto.id, model.status == "draft")
                .values(status="published")
            )
        return
    if cs.origin not in ("manual", "mining", "external_agent"):
        raise HTTPException(422, "业务动作须由工作空间或受控挖掘提案提交")
    if item.entity_kind == "retire_action":
        act = await db.scalar(
            select(OntologyAction).where(
                OntologyAction.ontology_id == onto.id, OntologyAction.name == p["name"]
            )
        )
        if not act:
            raise HTTPException(409, "动作不存在")
        act.status = "archived"
        return
    import jsonschema

    from ontopulse.api.governance import ActionCreate

    try:
        body = ActionCreate.model_validate(p)
    except ValueError as exc:
        raise HTTPException(422, "动作策略或配置格式无效，请检查角色、映射和条件") from exc
    try:
        jsonschema.Draft202012Validator.check_schema(body.input_schema)
    except jsonschema.SchemaError as exc:
        raise HTTPException(422, "请检查参数结构") from exc
    if body.binding_kind not in ("api_endpoint", "mcp_tool", "simulation"):
        raise HTTPException(422, "未知的动作绑定")
    if body.binding_kind == "simulation" and (
        not body.data_source_id
        or body.binding_spec
        or not body.requires_confirmation
        or not body.display_name.startswith("模拟")
    ):
        raise HTTPException(
            422, "模拟动作须明确标注模拟、指定只读来源且要求审批，不允许配置外部目标"
        )
    if body.policy.receipt_path and body.binding_kind != "api_endpoint":
        raise HTTPException(422, "对账路径仅支持已登记的 REST 接口")
    binding = body.binding_spec
    if body.binding_kind == "mcp_tool" and not binding.get("tool_name"):
        raise HTTPException(422, "请指定 MCP 工具名")
    if body.binding_kind == "api_endpoint" and (
        not str(binding.get("path", "")).startswith("/")
        or str(binding["path"]).startswith("//")
        or str(binding.get("method", "POST")).upper()
        not in ("POST", "PUT", "DELETE", "PATCH", "GET")
    ):
        raise HTTPException(422, "请输入有效的接口路径与方法")
    source = None
    if body.data_source_id:
        source = await db.get(DataSource, body.data_source_id)
        if (
            not source
            or source.namespace_id != onto.namespace_id
            or source.kind
            not in (
                {"mcp_server"}
                if body.binding_kind == "mcp_tool"
                else {"duckdb"}
                if body.binding_kind == "simulation"
                else {"rest_api", "sap_odata"}
            )
        ):
            raise HTTPException(422, "动作来源不存在")
    target = None
    if body.target_class_name:
        target = await db.scalar(
            select(OntologyClass.id).where(
                OntologyClass.namespace_id == onto.namespace_id,
                OntologyClass.name == body.target_class_name,
                OntologyClass.status == "published",
            )
        )
        if not target:
            raise HTTPException(422, "业务对象不存在")
    existing = await db.scalar(
        select(OntologyAction).where(
            OntologyAction.namespace_id == onto.namespace_id, OntologyAction.name == body.name
        )
    )
    if body.replace_id:
        if not existing or existing.id != body.replace_id or existing.ontology_id != onto.id:
            raise HTTPException(409, "原动作已变化，请刷新后重新提交")
    elif existing:
        raise HTTPException(409, "已存在同名动作")
    from ontopulse.curation.action_policy import pin_policy

    policy = await pin_policy(db, onto, body.policy, source.encrypted_config if source else None)
    if body.policy.recipe:
        required = set(body.input_schema.get("required", []))
        if not required.issubset(body.policy.bindings):
            raise HTTPException(422, "必须从推导结果映射所有必填字段")
    if existing:
        await db.delete(existing)
        await db.flush()
    action = OntologyAction(
        namespace_id=onto.namespace_id,
        ontology_id=onto.id,
        name=body.name,
        display_name=body.display_name or body.name,
        description=body.description,
        target_class_id=target,
        data_source_id=body.data_source_id,
        input_schema_json=body.input_schema,
        binding_kind=body.binding_kind,
        binding_spec_json=body.binding_spec,
        policy_json=policy,
        requires_confirmation=True,
        status="published",
    )
    db.add(action)
    await db.flush()
    item.entity_id = action.id

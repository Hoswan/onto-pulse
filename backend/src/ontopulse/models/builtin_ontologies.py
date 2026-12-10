"""Built-in starter system ontologies (core:data, core:enterprise, core:business-process).

Inspired by AWS Context's three built-in ontologies with shared bridge types
(BusinessConcept, Metric, ValidatedSQL) so Day-1 connected sources immediately
have a working semantic skeleton.
"""

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.models.enums import LifecycleStatus, OntologyKind, RelationCardinality
from ontopulse.models.orm import (
    Ontology,
    OntologyClass,
    OntologyProperty,
    OntologyRelation,
)

BUILTIN_BASE_IRI = "https://ontopulse.dev/core/"

_SHARED_BRIDGE_CLASSES: list[dict[str, Any]] = [
    {
        "name": "BusinessConcept",
        "display_name": "业务概念 (Business Concept)",
        "description": "跨数据源共享的标准化业务术语或核心概念，用于桥接结构化表列与非结构化文档/代码。",
        "domain_tag": "bridge",
        "properties": [
            ("canonicalName", "xsd:string", "标准业务名称"),
            ("definition", "xsd:string", "权威业务定义"),
        ],
    },
    {
        "name": "Metric",
        "display_name": "治理指标 (Metric)",
        "description": "具有明确计算口径、单位与时间粒度的企业级业务 KPI。",
        "domain_tag": "bridge",
        "properties": [
            ("formula", "xsd:string", "口径公式描述"),
            ("unit", "xsd:string", "度量单位"),
        ],
    },
    {
        "name": "ValidatedSQL",
        "display_name": "黄金查询 (Validated SQL)",
        "description": "经专家验证的自然语言与只读 SQL 示例，指导 Agent 准确查数。",
        "domain_tag": "bridge",
        "properties": [
            ("questionPattern", "xsd:string", "典型提问模式"),
            ("sqlTemplate", "xsd:string", "已验证的 SQL 模板"),
        ],
    },
]

BUILTIN_ONTOLOGY_SPECS: list[dict[str, Any]] = [
    {
        "slug": "core-data",
        "name": "Core Data Ontology",
        "base_iri": f"{BUILTIN_BASE_IRI}data#",
        "description": "内置数据资产本体：建模目录、数据库、数据表、字段、数据血缘与代码数据模型。",
        "classes": [
            {
                "name": "DataSource",
                "display_name": "数据源",
                "description": "企业级结构化、半结构化或非结构化数据存储系统。",
                "domain_tag": "data",
                "properties": [("engineType", "xsd:string", "引擎类型")],
            },
            {
                "name": "Database",
                "display_name": "数据库",
                "description": "逻辑或物理数据库实例。",
                "domain_tag": "data",
                "properties": [("qualifiedName", "xsd:string", "全限定名")],
            },
            {
                "name": "Dataset",
                "display_name": "数据集 / 数据表",
                "description": "关系表、视图或湖仓 Parquet/Iceberg 数据集。",
                "domain_tag": "data",
                "properties": [
                    ("qualifiedName", "xsd:string", "全限定表名"),
                    ("rowCount", "xsd:integer", "估算行数"),
                ],
            },
            {
                "name": "Column",
                "display_name": "数据字段",
                "description": "数据表中的具体列，携带类型与统计画像。",
                "domain_tag": "data",
                "properties": [
                    ("dataType", "xsd:string", "物理数据类型"),
                    ("isPrimaryKey", "xsd:boolean", "是否主键"),
                ],
            },
            *_SHARED_BRIDGE_CLASSES,
        ],
        "relations": [
            ("containsDatabase", "DataSource", "Database", RelationCardinality.ONE_TO_MANY, "数据源包含数据库"),
            ("containsDataset", "Database", "Dataset", RelationCardinality.ONE_TO_MANY, "数据库包含数据表/视图"),
            ("hasColumn", "Dataset", "Column", RelationCardinality.ONE_TO_MANY, "数据表包含字段"),
            ("referencesDataset", "Dataset", "Dataset", RelationCardinality.MANY_TO_ONE, "表间外键或隐式关联"),
            ("computesMetric", "Column", "Metric", RelationCardinality.MANY_TO_MANY, "字段参与指标计算"),
        ],
    },
    {
        "slug": "core-enterprise",
        "name": "Core Enterprise Ontology",
        "base_iri": f"{BUILTIN_BASE_IRI}enterprise#",
        "description": "内置企业组织本体：建模组织、团队、角色、负责人、业务系统与核心决策。",
        "classes": [
            {
                "name": "Organization",
                "display_name": "组织 / 部门",
                "description": "企业内部门、事业部或外部合作实体。",
                "domain_tag": "enterprise",
                "properties": [("orgCode", "xsd:string", "组织编码")],
            },
            {
                "name": "Person",
                "display_name": "人员",
                "description": "员工、数据管家、系统负责人或干系人。",
                "domain_tag": "enterprise",
                "properties": [("email", "xsd:string", "企业邮箱")],
            },
            {
                "name": "ApplicationSystem",
                "display_name": "业务系统 / 代码仓库",
                "description": "承载特定业务能力的应用服务或代码仓库。",
                "domain_tag": "enterprise",
                "properties": [("repoUrl", "xsd:string", "代码仓库地址")],
            },
            *_SHARED_BRIDGE_CLASSES,
        ],
        "relations": [
            ("worksFor", "Person", "Organization", RelationCardinality.MANY_TO_ONE, "人员归属组织"),
            ("ownsSystem", "Organization", "ApplicationSystem", RelationCardinality.ONE_TO_MANY, "组织负责业务系统"),
            ("stewardsConcept", "Person", "BusinessConcept", RelationCardinality.MANY_TO_MANY, "人员担任业务概念管家"),
        ],
    },
    {
        "slug": "core-business-process",
        "name": "Core Business Process Ontology",
        "base_iri": f"{BUILTIN_BASE_IRI}process#",
        "description": "内置业务流程本体：建模业务流程、活动任务、状态流转、政策规则与决策依据。",
        "classes": [
            {
                "name": "BusinessProcess",
                "display_name": "业务流程",
                "description": "端到端的业务作业流程或 SOP。",
                "domain_tag": "process",
                "properties": [("processCode", "xsd:string", "流程编号")],
            },
            {
                "name": "BusinessEvent",
                "display_name": "业务事件",
                "description": "触发状态变更或流程流转的关键事件。",
                "domain_tag": "process",
                "properties": [("occurredAt", "xsd:dateTime", "发生时间")],
            },
            {
                "name": "PolicyRule",
                "display_name": "业务规则 / 合规政策",
                "description": "约束业务行为、准入条件或计算口径的显式规则。",
                "domain_tag": "process",
                "properties": [("severity", "xsd:string", "规则级别")],
            },
            *_SHARED_BRIDGE_CLASSES,
        ],
        "relations": [
            ("triggeredBy", "BusinessProcess", "BusinessEvent", RelationCardinality.MANY_TO_MANY, "流程由事件触发"),
            ("governedBy", "BusinessProcess", "PolicyRule", RelationCardinality.MANY_TO_MANY, "流程受政策规则约束"),
            ("definesMetric", "PolicyRule", "Metric", RelationCardinality.MANY_TO_MANY, "规则定义指标口径"),
        ],
    },
]


async def seed_builtin_ontologies(session: AsyncSession, namespace_id: uuid.UUID) -> list[Ontology]:
    """Idempotently seed the 3 built-in starter ontologies for a namespace."""
    created: list[Ontology] = []
    for spec in BUILTIN_ONTOLOGY_SPECS:
        existing = await session.scalar(
            select(Ontology).where(
                Ontology.namespace_id == namespace_id,
                Ontology.slug == spec["slug"],
            )
        )
        if existing is not None:
            continue

        onto = Ontology(
            namespace_id=namespace_id,
            slug=spec["slug"],
            name=spec["name"],
            base_iri=spec["base_iri"],
            description=spec["description"],
            kind=OntologyKind.BUILTIN,
            status=LifecycleStatus.PUBLISHED,
            version=1,
        )
        session.add(onto)
        await session.flush()

        class_map: dict[str, OntologyClass] = {}
        for cls_spec in spec["classes"]:
            cls_iri = f"{spec['base_iri']}{cls_spec['name']}"
            cls = OntologyClass(
                namespace_id=namespace_id,
                ontology_id=onto.id,
                iri=cls_iri,
                name=cls_spec["name"],
                display_name=cls_spec["display_name"],
                description=cls_spec["description"],
                domain_tag=cls_spec["domain_tag"],
                synonyms=[],
                is_mapped=False,
                human_pinned=False,
                status=LifecycleStatus.PUBLISHED,
            )
            session.add(cls)
            await session.flush()
            class_map[cls_spec["name"]] = cls

            for prop_name, xsd_type, prop_desc in cls_spec.get("properties", []):
                session.add(
                    OntologyProperty(
                        class_id=cls.id,
                        iri=f"{spec['base_iri']}{cls_spec['name']}.{prop_name}",
                        name=prop_name,
                        xsd_type=xsd_type,
                        description=prop_desc,
                    )
                )

        for rel_name, src_name, dst_name, card, rel_desc in spec["relations"]:
            session.add(
                OntologyRelation(
                    namespace_id=namespace_id,
                    ontology_id=onto.id,
                    iri=f"{spec['base_iri']}{rel_name}",
                    name=rel_name,
                    source_class_id=class_map[src_name].id,
                    target_class_id=class_map[dst_name].id,
                    cardinality=card,
                    description=rel_desc,
                    status=LifecycleStatus.PUBLISHED,
                )
            )
        created.append(onto)

    await session.flush()
    return created

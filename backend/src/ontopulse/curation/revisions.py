"""Postgres-native version storage. Snapshots contain definitions, never the source records."""

import json
import uuid
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.core.security import sha256_json
from ontopulse.models.orm import DataSource, Ontology, OntologyRevision


async def basis(session: AsyncSession, onto: Ontology) -> dict[str, Any]:
    sources = (
        await session.execute(
            select(DataSource.id, DataSource.content_hash)
            .where(DataSource.namespace_id == onto.namespace_id)
            .order_by(DataSource.id)
        )
    ).all()
    return {
        "base_version": onto.version if onto.status == "published" else 0,
        "source_digest": sha256_json([(str(i), h) for i, h in sources]),
    }


# Only these fixed internal names are interpolated. Values are always bound parameters.
_CLASSES = "SELECT id FROM ontology_classes WHERE ontology_id=:oid"
_KDOCS = "SELECT id FROM knowledge_docs WHERE ontology_id=:oid"
_SCOPES = {
    "ontology_classes": "ontology_id=:oid",
    "ontology_properties": f"class_id IN ({_CLASSES})",
    "ontology_relations": "ontology_id=:oid",
    "business_rules": "ontology_id=:oid",
    "governed_metrics": "ontology_id=:oid",
    "ontology_query_operators": "ontology_id=:oid",
    "ontology_actions": "ontology_id=:oid",
    "execution_recipes": "ontology_id=:oid",
    "knowledge_docs": "ontology_id=:oid",
    "knowledge_bindings": f"doc_id IN ({_KDOCS})",
}
_SCOPES["grounding_links"] = (
    "target_id IN ("
    + " UNION ALL ".join(
        f"SELECT id FROM {table} WHERE {scope}" for table, scope in _SCOPES.items()
    )
    + ")"
)


async def snapshot(session: AsyncSession, onto: Ontology, title: str) -> None:
    await session.flush()
    if await session.scalar(
        select(OntologyRevision.id).where(
            OntologyRevision.ontology_id == onto.id, OntologyRevision.version == onto.version
        )
    ):
        return
    data = {}
    for table, scope in _SCOPES.items():
        data[table] = await session.scalar(
            text(
                f"SELECT coalesce(jsonb_agg(to_jsonb(t)), '[]'::jsonb) FROM {table} t WHERE {scope}"
            ),
            {"oid": onto.id},
        )
    session.add(
        OntologyRevision(ontology_id=onto.id, version=onto.version, title=title, payload=data)
    )
    await session.flush()


async def restore(session: AsyncSession, onto: Ontology, version: int) -> None:
    rev = await session.scalar(
        select(OntologyRevision).where(
            OntologyRevision.ontology_id == onto.id, OntologyRevision.version == version
        )
    )
    if not rev or version >= onto.version:
        raise HTTPException(409, "目标版本不可用")
    payload = dict(rev.payload)
    payload.setdefault("ontology_query_operators", [])
    payload.setdefault("ontology_actions", [])
    payload.setdefault("knowledge_docs", [])
    payload.setdefault("knowledge_bindings", [])
    for action in payload["ontology_actions"]:
        action.setdefault("policy_json", {})
    for row in payload["execution_recipes"] + payload["governed_metrics"]:
        row.setdefault("parameters", {})
    for row in payload["grounding_links"]:
        available = await session.scalar(
            text("SELECT is_active FROM physical_assets WHERE id=:aid AND namespace_id=:ns"),
            {"aid": uuid.UUID(row["asset_id"]), "ns": onto.namespace_id},
        )
        if not available:
            raise HTTPException(409, "历史映射依赖的来源已下线，请先恢复来源")
    # Preserve FK references to surviving class IDs. Never touch rows in a sibling ontology.
    for table, scope in reversed(_SCOPES.items()):
        if table == "ontology_classes":
            await session.execute(
                text(
                    "DELETE FROM ontology_classes WHERE ontology_id=:oid AND NOT (id=ANY(CAST(:ids AS uuid[])))"
                ),
                {"oid": onto.id, "ids": [uuid.UUID(r["id"]) for r in payload[table]]},
            )
        else:
            await session.execute(text(f"DELETE FROM {table} WHERE {scope}"), {"oid": onto.id})
    for table in _SCOPES:
        suffix = ""
        if table == "ontology_classes":
            from ontopulse.models.orm import OntologyClass

            suffix = " ON CONFLICT (id) DO UPDATE SET " + ",".join(
                f"{c.name}=EXCLUDED.{c.name}"
                for c in OntologyClass.__table__.columns
                if c.name != "id"
            )
        await session.execute(
            text(
                f"INSERT INTO {table} SELECT * FROM jsonb_populate_recordset(NULL::{table}, CAST(:rows AS jsonb)){suffix}"
            ),
            {"rows": json.dumps(payload[table])},
        )

"""Consistent, read-only business navigation for granted and unrestricted sessions."""

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.core.auth import profile_id
from ontopulse.models.orm import (
    GrantProfile,
    GroundingLink,
    OntologyClass,
    OntologyView,
    PhysicalAsset,
)


async def visible_classes(
    session: AsyncSession, namespace_id: uuid.UUID
) -> dict[uuid.UUID, str] | None:
    """None means unrestricted. An empty mapping must never expand into a wildcard."""
    gid = profile_id.get()
    if gid is None:
        return None
    grant = await session.get(GrantProfile, gid)
    if not grant or not grant.is_active or grant.namespace_id != namespace_id:
        return {}
    if not grant.table_allowlist and not grant.row_filters:
        return None
    allowed = {name.lower().split(".")[-1] for name in grant.table_allowlist}
    rows = await session.execute(
        select(
            OntologyClass.id,
            OntologyClass.name,
            GroundingLink.link_type,
            GroundingLink.mapping_spec,
            PhysicalAsset.name,
        )
        .join_from(OntologyClass, GroundingLink, GroundingLink.target_id == OntologyClass.id)
        .join(PhysicalAsset, PhysicalAsset.id == GroundingLink.asset_id)
        .where(
            OntologyClass.namespace_id == namespace_id,
            OntologyClass.status == "published",
            GroundingLink.namespace_id == namespace_id,
            GroundingLink.target_kind == "class",
            GroundingLink.status == "published",
            GroundingLink.link_type.in_(["r2rml_table", "api_endpoint", "mcp_tool"]),
            PhysicalAsset.namespace_id == namespace_id,
            PhysicalAsset.is_active.is_(True),
        )
    )
    visible = {}
    for cid, name, kind, spec, asset in rows:
        key = str((spec or {}).get("table") or asset) if kind == "r2rml_table" else name
        key = key.split(".")[-1].lower()
        if (not allowed or key in allowed) and (
            not grant.row_filters or grant.row_filters.get(key)
        ):
            visible[cid] = name
    return visible


async def view_catalog(session: AsyncSession, namespace_id: uuid.UUID) -> list[dict[str, Any]]:
    visible = await visible_classes(session, namespace_id)
    names = set(visible.values()) if visible is not None else None
    rows = await session.scalars(
        select(OntologyView)
        .where(OntologyView.namespace_id == namespace_id)
        .order_by(OntologyView.slug)
    )
    out = []
    for view in rows:
        members = view.class_names or []
        if names is not None:
            members = [name for name in members if name in names] if members else sorted(names)
            if not members:
                continue
        out.append(
            dict(
                id=str(view.id),
                slug=view.slug,
                name=view.name,
                created_at=view.created_at.isoformat(),
                description=view.description if names is None else "",
                class_names=members,
                relation_names=(view.relation_names or []) if names is None else [],
                metric_names=(view.metric_names or []) if names is None else [],
                action_names=(view.action_names or []) if names is None else [],
            )
        )
    return out


def overview_projection(
    graph: dict[str, Any], visible: dict[uuid.UUID, str] | None, delegated: bool
) -> dict[str, Any]:
    """Allowlist the fields that can leave the server. Never include SQL, mappings or samples."""

    def pick(row, fields):
        return {key: row[key] for key in fields.split() if key in row}

    ids = None if visible is None else {f"class:{key}" for key in visible}
    objects = [
        dict(
            **pick(
                c,
                "id class_id ontology_slug ontology_version name display_name domain_tag synonyms drift_status",
            ),
            description=c["description"] if ids is None else "",
            rules=[] if delegated else c["rules"],
            operators=[
                pick(op, "id name qualified_name display_name required_inputs")
                for op in c.get("operators", [])
            ],
        )
        for c in graph["classes"]
        if ids is None or c["id"] in ids
    ]
    metrics = [
        pick(
            m,
            "id metric_id name display_name description unit synonyms dependent_class_ids drift_status",
        )
        for m in graph["metrics"]
        if ids is None
    ]
    links = [
        pick(
            e,
            "id kind source target label display_name display_name_en source_display_name target_display_name cardinality",
        )
        for e in graph["edges"]
        if ids is None or (e["source"] in ids and e["target"] in ids)
    ]
    slugs = {c["ontology_slug"] for c in objects}
    return dict(
        compact=True,
        delegated=delegated,
        ontologies=[o for o in graph["ontologies"] if ids is None or o["slug"] in slugs],
        classes=objects,
        metrics=metrics,
        edges=links,
        stats=dict(
            pending_evolution_changesets=0
            if delegated
            else graph["stats"]["pending_evolution_changesets"],
            pending_changesets=0 if delegated else graph["stats"]["pending_changesets"],
            drifted_nodes=sum(n["drift_status"] == "drifted" for n in objects + metrics),
        ),
        drift_summary={} if delegated else graph["drift_summary"],
    )

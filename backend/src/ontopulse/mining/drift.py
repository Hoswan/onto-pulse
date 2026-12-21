"""Upstream Data/Code/Document/API/MCP Drift Detection comparing live PhysicalAssets to Published Groundings."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.models.enums import AssetKind, LifecycleStatus
from ontopulse.models.orm import DataSource, GroundingLink, PhysicalAsset


async def detect_namespace_drift(
    session: AsyncSession, namespace_id: uuid.UUID
) -> dict[str, Any]:
    """Detect removed/inactive grounded assets, newly discovered ungrounded assets, and source semantic diffs."""
    published_links = list(
        (
            await session.scalars(
                select(GroundingLink).where(
                    GroundingLink.namespace_id == namespace_id,
                    GroundingLink.status == LifecycleStatus.PUBLISHED,
                )
            )
        ).all()
    )
    grounded_asset_ids = {g.asset_id for g in published_links}

    all_assets = list(
        (
            await session.scalars(
                select(PhysicalAsset).where(PhysicalAsset.namespace_id == namespace_id)
            )
        ).all()
    )
    asset_by_id = {a.id: a for a in all_assets}

    broken_groundings: list[dict[str, Any]] = []
    for link in published_links:
        asset = asset_by_id.get(link.asset_id)
        if asset is None or not asset.is_active:
            broken_groundings.append(
                {
                    "grounding_id": str(link.id),
                    "target_kind": link.target_kind,
                    "target_id": str(link.target_id),
                    "asset_anchor": asset.source_anchor if asset else str(link.asset_id),
                    "reason": "Underlying physical asset disappeared or became inactive in latest scan.",
                }
            )

    ungrounded_new_assets: list[dict[str, Any]] = []
    trackable_kinds = (
        AssetKind.TABLE,
        AssetKind.VIEW,
        AssetKind.ORM_MODEL,
        AssetKind.API_ENDPOINT,
        AssetKind.MCP_TOOL,
    )
    for asset in all_assets:
        if not asset.is_active:
            continue
        if asset.kind in trackable_kinds and asset.id not in grounded_asset_ids:
            ungrounded_new_assets.append(
                {
                    "asset_id": str(asset.id),
                    "kind": asset.kind,
                    "name": asset.name,
                    "source_anchor": asset.source_anchor,
                }
            )

    sources = list(
        (
            await session.scalars(
                select(DataSource).where(DataSource.namespace_id == namespace_id)
            )
        ).all()
    )
    changed_sources: list[dict[str, Any]] = []
    for src in sources:
        summary = src.last_change_summary_json or {}
        if summary.get("has_meaningful_changes"):
            changed_sources.append(
                {
                    "source_id": str(src.id),
                    "name": src.name,
                    "kind": src.kind,
                    "assets_added": int(summary.get("assets_added", 0)),
                    "assets_modified": int(summary.get("assets_modified", 0)),
                    "assets_removed": int(summary.get("assets_removed", 0)),
                    "chunks_added": int(summary.get("chunks_added", 0)),
                    "chunks_modified": int(summary.get("chunks_modified", 0)),
                    "checked_at": summary.get("checked_at"),
                }
            )

    # Auto-invalidate any ExecutionRecipes referencing broken/inactive assets
    from ontopulse.retrieval.resolver import invalidate_drifted_recipes

    inactive_asset_ids = {str(a.id) for a in all_assets if not a.is_active}
    for link in published_links:
        asset = asset_by_id.get(link.asset_id)
        if asset is None or not asset.is_active:
            inactive_asset_ids.add(str(link.asset_id))
    stale_recipes_marked = await invalidate_drifted_recipes(
        session,
        namespace_id,
        inactive_asset_ids,
        reason="关联的底层表、接口或工具已下线或发生漂移，请重新验证该经验",
    )

    # Auto-mark Playbooks & Concept Wikis referencing broken/inactive assets as stale
    from ontopulse.retrieval.playbooks import mark_drifted_docs_stale

    stale_docs_marked = await mark_drifted_docs_stale(
        session,
        namespace_id,
        inactive_asset_ids,
        reason="关联的底层文档、表或接口资产已下线或发生变更，请复核内容",
    )

    drifts: list[dict[str, Any]] = [
        *[{"type": "broken_grounding", **b} for b in broken_groundings],
        *[{"type": "ungrounded_new_asset", **u} for u in ungrounded_new_assets],
        *[{"type": "source_semantic_change", **c} for c in changed_sources],
    ]

    has_drift = bool(drifts)
    return {
        "has_drift": has_drift,
        "broken_groundings_count": len(broken_groundings),
        "ungrounded_new_assets_count": len(ungrounded_new_assets),
        "changed_sources_count": len(changed_sources),
        "stale_recipes_marked": stale_recipes_marked,
        "stale_docs_marked": stale_docs_marked,
        "broken_groundings": broken_groundings,
        "ungrounded_new_assets": ungrounded_new_assets,
        "changed_sources": changed_sources,
        "drifts": drifts,
        "recommended_action": "trigger_reinduce" if has_drift else "none",
    }

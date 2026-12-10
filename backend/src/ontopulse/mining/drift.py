"""Upstream Data/Code/Document Drift Detection comparing live PhysicalAssets to Published Groundings."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.models.enums import AssetKind, LifecycleStatus
from ontopulse.models.orm import GroundingLink, PhysicalAsset


async def detect_namespace_drift(
    session: AsyncSession, namespace_id: uuid.UUID
) -> dict[str, Any]:
    """Detect removed/inactive grounded assets and newly discovered ungrounded tables/models."""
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
    for asset in all_assets:
        if not asset.is_active:
            continue
        if asset.kind in (AssetKind.TABLE, AssetKind.VIEW, AssetKind.ORM_MODEL) and asset.id not in grounded_asset_ids:
            ungrounded_new_assets.append(
                {
                    "asset_id": str(asset.id),
                    "kind": asset.kind,
                    "name": asset.name,
                    "source_anchor": asset.source_anchor,
                }
            )

    has_drift = bool(broken_groundings or ungrounded_new_assets)
    return {
        "has_drift": has_drift,
        "broken_groundings_count": len(broken_groundings),
        "ungrounded_new_assets_count": len(ungrounded_new_assets),
        "broken_groundings": broken_groundings,
        "ungrounded_new_assets": ungrounded_new_assets,
        "recommended_action": "trigger_reinduce" if has_drift else "none",
    }

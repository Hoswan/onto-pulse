"""Transactional ingestion service syncing connector ScanResults into PostgreSQL."""

from __future__ import annotations

import asyncio
import time
import uuid
from datetime import UTC, datetime

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.connectors.registry import build_connector
from ontopulse.core.logging import get_logger
from ontopulse.core.security import decrypt_config, sha256_json, sha256_text
from ontopulse.models.enums import SyncStatus
from ontopulse.models.orm import DataSource, DocumentChunk, PhysicalAsset
from ontopulse.models.schemas import ScanSummaryResponse

logger = get_logger(__name__)


async def sync_data_source(session: AsyncSession, data_source_id: uuid.UUID) -> ScanSummaryResponse:
    """Run connector scan in a worker thread and transactionally upsert assets & chunks."""
    source = await session.get(DataSource, data_source_id)
    if source is None:
        raise ValueError(f"DataSource not found: {data_source_id}")

    t0 = time.monotonic()
    source.sync_status = SyncStatus.SYNCING
    source.last_sync_error = None
    await session.flush()

    config = decrypt_config(source.encrypted_config)
    connector = build_connector(source.kind, config=config, scope_filter=source.scope_filter_json)

    try:
        # Execute synchronous C++/IO connector scan off the event loop
        scan_result = await asyncio.to_thread(connector.scan)
    except Exception as exc:
        source.sync_status = SyncStatus.ERROR
        source.last_sync_error = str(exc)
        await session.flush()
        logger.error("source_scan_failed", source_id=str(source.id), error=str(exc))
        raise

    # Load existing assets for idempotent upsert + drift deactivation
    existing_rows = (
        await session.scalars(select(PhysicalAsset).where(PhysicalAsset.data_source_id == source.id))
    ).all()
    existing_by_qname: dict[str, PhysicalAsset] = {a.qualified_name: a for a in existing_rows}

    qname_to_asset: dict[str, PhysicalAsset] = {}
    seen_qnames: set[str] = set()

    # Pass 1: Upsert all assets without parent_id links first (order-independent)
    for item in scan_result.assets:
        seen_qnames.add(item.qualified_name)
        item_hash = sha256_json(
            {
                "kind": item.kind.value,
                "name": item.name,
                "anchor": item.source_anchor,
                "desc": item.description,
                "meta": item.metadata,
                "stats": item.stats,
            }
        )
        asset = existing_by_qname.get(item.qualified_name)
        if asset is None:
            asset = PhysicalAsset(
                namespace_id=source.namespace_id,
                data_source_id=source.id,
                kind=item.kind,
                name=item.name,
                qualified_name=item.qualified_name,
                source_anchor=item.source_anchor,
                description=item.description,
                metadata_json=item.metadata,
                stats_json=item.stats,
                content_hash=item_hash,
                is_active=True,
            )
            session.add(asset)
        else:
            asset.kind = item.kind
            asset.name = item.name
            asset.source_anchor = item.source_anchor
            asset.description = item.description
            asset.metadata_json = item.metadata
            asset.stats_json = item.stats
            asset.content_hash = item_hash
            asset.is_active = True

        qname_to_asset[item.qualified_name] = asset

    await session.flush()

    # Pass 2: Wire parent_id hierarchy
    for item in scan_result.assets:
        asset = qname_to_asset[item.qualified_name]
        if item.parent_qualified_name and item.parent_qualified_name in qname_to_asset:
            asset.parent_id = qname_to_asset[item.parent_qualified_name].id
        else:
            asset.parent_id = None

    # Mark disappeared assets inactive (supports upstream drift detection)
    for qname, old_asset in existing_by_qname.items():
        if qname not in seen_qnames:
            old_asset.is_active = False

    # Refresh chunks for assets that emitted chunks in this scan
    chunk_asset_ids = {
        qname_to_asset[ch.asset_qualified_name].id
        for ch in scan_result.chunks
        if ch.asset_qualified_name in qname_to_asset
    }
    if chunk_asset_ids:
        await session.execute(delete(DocumentChunk).where(DocumentChunk.asset_id.in_(chunk_asset_ids)))

    chunks_upserted = 0
    valid_chunks = [
        (ch, qname_to_asset[ch.asset_qualified_name])
        for ch in scan_result.chunks
        if ch.asset_qualified_name in qname_to_asset
    ]

    # Populate pgvector dense embeddings automatically if an LLM/Embedding provider is configured
    embeddings: list[list[float]] | None = None
    if valid_chunks:
        from ontopulse.core.llm import get_llm_client

        llm = get_llm_client()
        if llm.is_configured:
            embeddings = await llm.embed_texts(
                [f"{ch.heading_path}\n{ch.content}" for ch, _ in valid_chunks]
            )

    for idx, (ch, parent_asset) in enumerate(valid_chunks):
        session.add(
            DocumentChunk(
                namespace_id=source.namespace_id,
                asset_id=parent_asset.id,
                chunk_index=ch.chunk_index,
                heading_path=ch.heading_path,
                page_number=ch.page_number,
                source_anchor=ch.source_anchor,
                content=ch.content,
                content_hash=sha256_text(ch.content),
                embedding=embeddings[idx] if embeddings and idx < len(embeddings) else None,
                acl_tags=ch.acl_tags,
            )
        )
        chunks_upserted += 1

    # Update DataSource summary metadata
    source.sync_status = SyncStatus.READY
    source.last_synced_at = datetime.now(UTC)
    source.content_hash = sha256_json(sorted(a.content_hash for a in qname_to_asset.values()))
    await session.flush()

    duration_ms = int((time.monotonic() - t0) * 1000)
    logger.info(
        "source_scan_completed",
        source_id=str(source.id),
        kind=source.kind,
        assets=len(qname_to_asset),
        chunks=chunks_upserted,
        implicit_fks=scan_result.implicit_fks_found,
        duration_ms=duration_ms,
    )

    return ScanSummaryResponse(
        data_source_id=source.id,
        sync_status=SyncStatus.READY,
        assets_upserted=len(qname_to_asset),
        chunks_upserted=chunks_upserted,
        implicit_fks_found=scan_result.implicit_fks_found,
        duration_ms=duration_ms,
        warnings=scan_result.warnings,
    )

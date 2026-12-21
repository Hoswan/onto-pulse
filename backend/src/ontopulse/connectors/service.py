"""Transactional ingestion service syncing connector ScanResults into PostgreSQL with semantic diffing."""

from __future__ import annotations

import asyncio
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.connectors.registry import build_connector
from ontopulse.core.logging import get_logger
from ontopulse.core.privacy import retained_stats
from ontopulse.core.security import decrypt_config, sha256_json, sha256_text
from ontopulse.models.enums import DataSourceKind, SyncStatus
from ontopulse.models.orm import DataSource, DocumentChunk, PhysicalAsset
from ontopulse.models.schemas import ScanSummaryResponse

logger = get_logger(__name__)


def default_sync_interval_minutes(kind: str, config: dict[str, Any] | None = None) -> int:
    """Zero-config smart default polling interval by source type.

    Uploaded static docs have no external upstream to poll (0 = manual).
    Local analytical files/dirs use a cheap 5-minute check.
    Git/local codebases check every 15 minutes; remote RDBMS/API/MCP check every 30 minutes.
    """
    cfg = config or {}
    if kind == DataSourceKind.DOCUMENTS:
        path_str = str(cfg.get("path", ""))
        if "/uploads/" in path_str or "\\uploads\\" in path_str:
            return 0
        return 5
    if kind in (DataSourceKind.DUCKDB, DataSourceKind.SQLITE):
        return 5
    if kind == DataSourceKind.CODEBASE:
        return 15
    return 30


_ENUM_COL_HINTS = (
    "status",
    "state",
    "type",
    "kind",
    "tier",
    "category",
    "stage",
    "level",
    "mode",
    "channel",
    "role",
    "flag",
)


def _semantic_stats_fingerprint(
    name: str, metadata: dict[str, Any], stats: dict[str, Any]
) -> dict[str, Any]:
    """Extract only semantically meaningful stats (enum/category value sets), ignoring volatile row counts
    and unique identifier/PK columns on small tables.
    """
    if not stats:
        return {}
    if metadata.get("primary_key"):
        return {}

    lname = name.lower()
    is_named_enum = any(hint in lname for hint in _ENUM_COL_HINTS)
    row_count = int(stats.get("row_count") or stats.get("non_null_count") or 0)
    distinct_count = int(stats.get("distinct_count") or 0)
    # Ignore 100% unique identifier columns (e.g. order_no, uuid, email) unless explicitly enum-named
    is_unique_identifier = row_count > 0 and distinct_count >= row_count
    if not is_named_enum and is_unique_identifier:
        return {}

    fp: dict[str, Any] = {}
    top_vals = stats.get("top_values")
    if isinstance(top_vals, list) and (
        is_named_enum or (0 < distinct_count <= 25 and row_count >= 5)
    ):
        fp["top_value_keys"] = sorted(
            str(entry.get("value"))
            for entry in top_vals
            if isinstance(entry, dict) and "value" in entry
        )
    return fp


def compute_next_sync_at(
    enabled: bool, interval_minutes: int, now: datetime | None = None
) -> datetime | None:
    if not enabled or interval_minutes <= 0:
        return None
    base = now or datetime.now(UTC)
    return base + timedelta(minutes=interval_minutes)


async def sync_data_source(session: AsyncSession, data_source_id: uuid.UUID) -> ScanSummaryResponse:
    """Run connector scan in a worker thread and transactionally upsert assets & chunks with diff tracking."""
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
        now_err = datetime.now(UTC)
        prev_summary = dict(source.last_change_summary_json or {})
        consecutive = int(prev_summary.get("consecutive_failures") or 0) + 1
        base_interval = max(int(source.sync_interval_minutes or 5), 5)
        backoff_minutes = min(24 * 60, base_interval * (2 ** min(consecutive, 6)))
        auto_paused = consecutive >= 5 and source.auto_sync_enabled

        source.sync_status = SyncStatus.ERROR
        source.last_sync_error = str(exc)
        if auto_paused:
            source.auto_sync_enabled = False
            source.next_sync_at = None
        else:
            source.next_sync_at = (
                now_err + timedelta(minutes=backoff_minutes) if source.auto_sync_enabled else None
            )
        source.last_change_summary_json = {
            **prev_summary,
            "consecutive_failures": consecutive,
            "backoff_minutes": backoff_minutes,
            "auto_paused": auto_paused,
            "last_error_at": now_err.isoformat(),
        }
        await session.flush()
        from ontopulse.worker.alerts import enqueue

        await enqueue(
            session,
            source.namespace_id,
            "来源连续失败已自动暂停" if auto_paused else "来源扫描失败",
            f"{source.name}（连续失败 {consecutive} 次）",
        )
        await session.flush()
        logger.error(
            "source_scan_failed",
            source_id=str(source.id),
            consecutive_failures=consecutive,
            backoff_minutes=backoff_minutes,
            auto_paused=auto_paused,
            error=str(exc),
        )
        raise

    # Load existing assets for idempotent upsert + semantic delta tracking
    existing_rows = (
        await session.scalars(
            select(PhysicalAsset).where(PhysicalAsset.data_source_id == source.id)
        )
    ).all()
    existing_by_qname: dict[str, PhysicalAsset] = {a.qualified_name: a for a in existing_rows}
    had_prior_scan = source.last_synced_at is not None or len(existing_rows) > 0

    qname_to_asset: dict[str, PhysicalAsset] = {}
    seen_qnames: set[str] = set()

    assets_added = 0
    assets_modified = 0
    assets_removed = 0

    # Pass 1: Upsert all assets without parent_id links first (order-independent)
    changed_ids: set[str] = set()
    scope = source.scope_filter_json or {}
    if scope.get("index_content", True) is False:
        scan_result.chunks.clear()
    for item in scan_result.assets:
        if item.kind == "column":
            item.stats = retained_stats(item.name, item.stats, scope)
        if scope.get("index_content", True) is False and source.kind in ("documents", "codebase"):
            item.description = ""
            item.metadata = {}
        seen_qnames.add(item.qualified_name)
        item_hash = sha256_json(
            {
                "kind": item.kind.value,
                "name": item.name,
                "anchor": item.source_anchor,
                "desc": item.description,
                "meta": item.metadata,
                "semantic_stats": _semantic_stats_fingerprint(item.name, item.metadata, item.stats),
            }
        )
        asset = existing_by_qname.get(item.qualified_name)
        if asset is None:
            assets_added += 1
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
            if not asset.is_active:
                assets_added += 1
            elif asset.content_hash != item_hash:
                assets_modified += 1
                changed_ids.add(str(asset.id))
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
        if qname not in seen_qnames and old_asset.is_active:
            old_asset.is_active = False
            assets_removed += 1
            changed_ids.add(str(old_asset.id))

    # Compare document chunks before re-embedding to skip redundant vector calls when unchanged
    valid_chunks = [
        (ch, qname_to_asset[ch.asset_qualified_name])
        for ch in scan_result.chunks
        if ch.asset_qualified_name in qname_to_asset
    ]
    chunk_asset_ids = {a.id for a in existing_rows} | {
        parent_asset.id for _, parent_asset in valid_chunks
    }

    existing_chunk_hashes: dict[tuple[uuid.UUID, int], str] = {}
    if chunk_asset_ids:
        existing_chunks = (
            await session.scalars(
                select(DocumentChunk).where(DocumentChunk.asset_id.in_(chunk_asset_ids))
            )
        ).all()
        existing_chunk_hashes = {
            (c.asset_id, c.chunk_index): c.content_hash for c in existing_chunks
        }

    chunks_added = 0
    chunks_modified = 0
    for ch, parent_asset in valid_chunks:
        new_hash = sha256_text(ch.content)
        old_hash = existing_chunk_hashes.get((parent_asset.id, ch.chunk_index))
        if old_hash is None:
            chunks_added += 1
        elif old_hash != new_hash:
            chunks_modified += 1

    chunks_upserted = 0
    chunks_changed = (chunks_added + chunks_modified > 0) or (
        len(valid_chunks) != len(existing_chunk_hashes)
    )

    if chunk_asset_ids and chunks_changed:
        changed_ids.update(str(aid) for aid, _ in existing_chunk_hashes)
        await session.execute(
            delete(DocumentChunk).where(DocumentChunk.asset_id.in_(chunk_asset_ids))
        )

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
    else:
        chunks_upserted = len(valid_chunks)

    now = datetime.now(UTC)
    new_source_hash = sha256_json(
        sorted(a.content_hash for a in qname_to_asset.values())
        + sorted(sha256_text(c.content) for c, _ in valid_chunks)
    )
    if changed_ids:
        from ontopulse.worker.alerts import enqueue

        await enqueue(session, source.namespace_id, "来源结构变化", source.name)
        from ontopulse.retrieval.resolver import invalidate_drifted_recipes

        await invalidate_drifted_recipes(
            session,
            source.namespace_id,
            changed_ids,
            reason="依赖的数据结构或口径已变化，请重新核验",
        )
    has_meaningful_changes = (
        (assets_added + assets_modified + assets_removed > 0 or chunks_changed)
        if had_prior_scan
        else False
    )

    change_summary: dict[str, Any] = {
        "assets_added": assets_added,
        "assets_modified": assets_modified,
        "assets_removed": assets_removed,
        "chunks_added": chunks_added,
        "chunks_modified": chunks_modified,
        "has_meaningful_changes": has_meaningful_changes,
        "consecutive_failures": 0,
        "auto_paused": False,
        "checked_at": now.isoformat(),
    }

    # Update DataSource summary metadata and schedule next automatic incremental check
    source.sync_status = SyncStatus.READY
    source.last_synced_at = now
    source.content_hash = new_source_hash
    source.last_change_summary_json = change_summary
    source.next_sync_at = compute_next_sync_at(
        source.auto_sync_enabled, source.sync_interval_minutes, now
    )
    await session.flush()

    duration_ms = int((time.monotonic() - t0) * 1000)
    logger.info(
        "source_scan_completed",
        source_id=str(source.id),
        kind=source.kind,
        assets=len(qname_to_asset),
        chunks=chunks_upserted,
        assets_added=assets_added,
        assets_modified=assets_modified,
        assets_removed=assets_removed,
        has_meaningful_changes=has_meaningful_changes,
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
        assets_added=assets_added,
        assets_modified=assets_modified,
        assets_removed=assets_removed,
        chunks_added=chunks_added,
        chunks_modified=chunks_modified,
        has_meaningful_changes=has_meaningful_changes,
        skipped_unchanged=had_prior_scan and not has_meaningful_changes,
        warnings=scan_result.warnings,
    )

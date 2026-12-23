"""Data source registration, connectivity testing, automatic incremental sync schedules, webhooks, scanning, and live probing."""

import asyncio
import re
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, Query, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.api.deps import get_namespace_or_404
from ontopulse.connectors.registry import build_connector
from ontopulse.connectors.service import (
    compute_next_sync_at,
    default_sync_interval_minutes,
    sync_data_source,
)
from ontopulse.core.config import get_settings
from ontopulse.core.database import get_db_session
from ontopulse.core.security import decrypt_config, encrypt_config, redact_config
from ontopulse.models.enums import AssetKind, DataSourceKind, JobType, SyncStatus
from ontopulse.models.orm import DataSource, PhysicalAsset
from ontopulse.models.schemas import (
    BackgroundJobRead,
    ConnectionTestResponse,
    DataSourceCreate,
    DataSourceRead,
    DataSourceScheduleUpdate,
    PhysicalAssetRead,
    ScanSummaryResponse,
)
from ontopulse.worker.queue import enqueue_job
from ontopulse.worker.scheduler import maybe_trigger_auto_drift_mining

router = APIRouter(prefix="/api/v1/namespaces/{slug}/sources", tags=["sources"])


def _to_source_read(src: DataSource) -> DataSourceRead:
    return DataSourceRead(
        id=src.id,
        namespace_id=src.namespace_id,
        name=src.name,
        kind=DataSourceKind(src.kind),
        description=src.description,
        config_redacted=redact_config(decrypt_config(src.encrypted_config)),
        scope_filter=src.scope_filter_json,
        sync_status=SyncStatus(src.sync_status),
        last_sync_error=src.last_sync_error,
        last_synced_at=src.last_synced_at,
        auto_sync_enabled=src.auto_sync_enabled,
        sync_interval_minutes=src.sync_interval_minutes,
        auto_mine_on_drift=src.auto_mine_on_drift,
        next_sync_at=src.next_sync_at,
        last_change_summary=src.last_change_summary_json or {},
        created_at=src.created_at,
    )


async def _get_source_or_404(
    session: AsyncSession, namespace_id: uuid.UUID, source_id: uuid.UUID
) -> DataSource:
    src = await session.scalar(
        select(DataSource).where(
            DataSource.id == source_id, DataSource.namespace_id == namespace_id
        )
    )
    if src is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Data source not found")
    return src


class ConnectionTestConfigRequest(BaseModel):
    kind: DataSourceKind
    config: dict[str, Any]
    scope_filter: dict[str, Any] = Field(default_factory=dict)


@router.post("/test-config", response_model=ConnectionTestResponse)
async def test_unsaved_source_config(
    slug: str,
    body: ConnectionTestConfigRequest,
    session: AsyncSession = Depends(get_db_session),
) -> ConnectionTestResponse:
    """Test connectivity for a candidate DataSource config before saving it."""
    await get_namespace_or_404(session, slug)
    connector = build_connector(body.kind, config=body.config, scope_filter=body.scope_filter)
    ok, message, details = await asyncio.to_thread(connector.test_connection)
    return ConnectionTestResponse(ok=ok, message=message, details=details)


def _save_uploaded_files_sync(dest_dir: Path, file_blobs: list[tuple[str, bytes]]) -> list[str]:
    dest_dir.mkdir(parents=True, exist_ok=True)
    saved: list[str] = []
    for raw_name, data in file_blobs:
        safe_name = re.sub(r"[^a-zA-Z0-9._\u4e00-\u9fff-]", "_", Path(raw_name).name)
        target = dest_dir / safe_name
        target.write_bytes(data)
        saved.append(safe_name)
    return saved


@router.post("/upload-docs", status_code=status.HTTP_201_CREATED)
async def upload_document_source(
    slug: str,
    name: str = Form(...),
    description: str = Form(default="Uploaded enterprise documents"),
    files: list[UploadFile] = File(...),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Upload PDF/DOCX/MD/TXT files directly from Web Studio, register DataSource, and scan immediately."""
    ns = await get_namespace_or_404(session, slug)
    safe_dir_name = re.sub(r"[^a-zA-Z0-9_-]", "_", name)
    dest_dir = Path(get_settings().data_dir) / "uploads" / ns.slug / safe_dir_name

    blobs: list[tuple[str, bytes]] = []
    for f in files:
        content = await f.read()
        blobs.append((f.filename or "document.txt", content))

    saved_names = await asyncio.to_thread(_save_uploaded_files_sync, dest_dir, blobs)

    src = await session.scalar(
        select(DataSource).where(DataSource.namespace_id == ns.id, DataSource.name == name)
    )
    if src is None:
        cfg = {"path": str(dest_dir)}
        interval = default_sync_interval_minutes(DataSourceKind.DOCUMENTS, cfg)
        src = DataSource(
            namespace_id=ns.id,
            name=name,
            kind=DataSourceKind.DOCUMENTS,
            description=description,
            encrypted_config=encrypt_config(cfg),
            scope_filter_json={},
            sync_status=SyncStatus.IDLE,
            auto_sync_enabled=interval > 0,
            sync_interval_minutes=interval,
            auto_mine_on_drift=True,
            next_sync_at=compute_next_sync_at(interval > 0, interval),
        )
        session.add(src)
        await session.flush()

    summary = await sync_data_source(session, src.id)
    auto_cs = await maybe_trigger_auto_drift_mining(session, src, summary, trigger="doc_upload")
    return {
        "source": _to_source_read(src).model_dump(mode="json"),
        "uploaded_files": saved_names,
        "scan_summary": summary.model_dump(mode="json"),
        "auto_drift_changeset_id": str(auto_cs.id) if auto_cs else None,
    }


@router.post("/webhook", status_code=status.HTTP_202_ACCEPTED)
async def trigger_webhook_incremental_sync(
    slug: str,
    payload: dict[str, Any] = Body(default_factory=dict),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Optional zero-config single-URL webhook for GitHub/GitLab Push or CI/DDL events.

    Matches target sources automatically via source_name or git repository URL in payload;
    when no specific source matches, queues incremental scans for all auto-sync sources in the namespace.
    """
    ns = await get_namespace_or_404(session, slug)
    sources = list(
        (
            await session.scalars(
                select(DataSource)
                .where(DataSource.namespace_id == ns.id)
                .order_by(DataSource.created_at.asc())
            )
        ).all()
    )
    if not sources:
        return {"ok": True, "enqueued": 0, "matched_sources": [], "job_ids": []}

    requested_name = str(payload.get("source_name") or "").strip().lower()
    repo_urls: set[str] = set()
    for key in ("repository", "project"):
        sub = payload.get(key)
        if isinstance(sub, dict):
            for ukey in ("clone_url", "html_url", "git_http_url", "http_url", "web_url"):
                val = sub.get(ukey)
                if isinstance(val, str) and val.strip():
                    repo_urls.add(val.strip().rstrip("/").removesuffix(".git").lower())

    matched: list[DataSource] = []
    for src in sources:
        if requested_name and src.name.lower() == requested_name:
            matched.append(src)
            continue
        if repo_urls:
            cfg = decrypt_config(src.encrypted_config)
            git_url = str(cfg.get("git_url") or "").strip().rstrip("/").removesuffix(".git").lower()
            if git_url and git_url in repo_urls:
                matched.append(src)

    if not matched:
        matched = [s for s in sources if s.auto_sync_enabled] or sources

    job_ids: list[str] = []
    for src in matched:
        job = await enqueue_job(
            session,
            namespace_id=ns.id,
            job_type=JobType.SOURCE_SCAN,
            payload={
                "data_source_id": str(src.id),
                "trigger": "webhook",
                "auto_drift": True,
            },
        )
        job_ids.append(str(job.id))

    return {
        "ok": True,
        "enqueued": len(job_ids),
        "matched_sources": [s.name for s in matched],
        "job_ids": job_ids,
    }


@router.post("", response_model=DataSourceRead, status_code=status.HTTP_201_CREATED)
async def create_data_source(
    slug: str,
    body: DataSourceCreate,
    session: AsyncSession = Depends(get_db_session),
) -> DataSourceRead:
    ns = await get_namespace_or_404(session, slug)
    dup = await session.scalar(
        select(DataSource).where(DataSource.namespace_id == ns.id, DataSource.name == body.name)
    )
    if dup is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Data source '{body.name}' already exists in namespace '{slug}'",
        )

    interval = (
        body.sync_interval_minutes
        if body.sync_interval_minutes is not None
        else default_sync_interval_minutes(body.kind, body.config)
    )
    auto_enabled = body.auto_sync_enabled if body.auto_sync_enabled is not None else (interval > 0)
    auto_drift = body.auto_mine_on_drift if body.auto_mine_on_drift is not None else True

    src = DataSource(
        namespace_id=ns.id,
        name=body.name,
        kind=body.kind,
        description=body.description,
        encrypted_config=encrypt_config(body.config),
        scope_filter_json=body.scope_filter,
        sync_status=SyncStatus.IDLE,
        auto_sync_enabled=auto_enabled,
        sync_interval_minutes=interval,
        auto_mine_on_drift=auto_drift,
        next_sync_at=compute_next_sync_at(auto_enabled, interval),
    )
    session.add(src)
    await session.flush()
    return _to_source_read(src)


@router.get("", response_model=list[DataSourceRead])
async def list_data_sources(
    slug: str,
    session: AsyncSession = Depends(get_db_session),
) -> list[DataSourceRead]:
    ns = await get_namespace_or_404(session, slug)
    rows = (
        await session.scalars(
            select(DataSource)
            .where(DataSource.namespace_id == ns.id)
            .order_by(DataSource.created_at.asc())
        )
    ).all()
    return [_to_source_read(r) for r in rows]


class DataSourceUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    config: dict[str, Any] | None = None
    scope_filter: dict[str, Any] | None = None
    auto_sync_enabled: bool | None = None
    sync_interval_minutes: int | None = None
    auto_mine_on_drift: bool | None = None


def _merge_source_config(existing: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    """Merge connector config while keeping existing secret fields when caller sends blank/masked values."""
    merged = dict(existing)
    secret_hints = ("password", "token", "secret", "api_key", "key", "dsn")
    for k, v in patch.items():
        if v is None:
            continue
        if isinstance(v, str):
            stripped = v.strip()
            is_secret_key = any(h in k.lower() for h in secret_hints)
            if is_secret_key and (not stripped or set(stripped) <= {"*"} or "***" in stripped):
                # Keep existing secret untouched
                continue
        merged[k] = v
    return merged


@router.patch("/{source_id}", response_model=DataSourceRead)
async def update_data_source(
    slug: str,
    source_id: uuid.UUID,
    body: DataSourceUpdate,
    session: AsyncSession = Depends(get_db_session),
) -> DataSourceRead:
    """Update a data source's name, description, credentials/config (preserving untouched secrets), or schedule."""
    ns = await get_namespace_or_404(session, slug)
    src = await _get_source_or_404(session, ns.id, source_id)

    if body.name is not None:
        new_name = body.name.strip()
        if not new_name:
            raise HTTPException(status_code=422, detail="Data source name cannot be empty")
        if new_name != src.name:
            dup = await session.scalar(
                select(DataSource.id).where(
                    DataSource.namespace_id == ns.id, DataSource.name == new_name
                )
            )
            if dup is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Data source '{new_name}' already exists in namespace '{slug}'",
                )
            src.name = new_name[:128]

    if body.description is not None:
        src.description = body.description
    if body.config is not None:
        existing_cfg = decrypt_config(src.encrypted_config)
        merged_cfg = _merge_source_config(existing_cfg, body.config)
        src.encrypted_config = encrypt_config(merged_cfg)
        src.last_sync_error = None
        if src.sync_status == SyncStatus.ERROR:
            src.sync_status = SyncStatus.IDLE
    if body.scope_filter is not None:
        src.scope_filter_json = body.scope_filter
    if body.sync_interval_minutes is not None:
        src.sync_interval_minutes = body.sync_interval_minutes
        if body.auto_sync_enabled is None:
            src.auto_sync_enabled = body.sync_interval_minutes > 0
    if body.auto_sync_enabled is not None:
        src.auto_sync_enabled = body.auto_sync_enabled
    if body.auto_mine_on_drift is not None:
        src.auto_mine_on_drift = body.auto_mine_on_drift

    src.next_sync_at = compute_next_sync_at(src.auto_sync_enabled, src.sync_interval_minutes)
    await session.flush()
    return _to_source_read(src)


@router.delete("/{source_id}")
async def delete_data_source(
    slug: str,
    source_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Delete a data source and its scanned physical assets from the workspace."""
    ns = await get_namespace_or_404(session, slug)
    src = await _get_source_or_404(session, ns.id, source_id)
    name = src.name
    await session.delete(src)
    await session.flush()
    return {"deleted": True, "id": str(source_id), "name": name}


@router.patch("/{source_id}/schedule", response_model=DataSourceRead)
async def update_data_source_schedule(
    slug: str,
    source_id: uuid.UUID,
    body: DataSourceScheduleUpdate,
    session: AsyncSession = Depends(get_db_session),
) -> DataSourceRead:
    """One-click update of automatic incremental sync cadence and auto-drift proposal setting."""
    ns = await get_namespace_or_404(session, slug)
    src = await _get_source_or_404(session, ns.id, source_id)

    if body.sync_interval_minutes is not None:
        src.sync_interval_minutes = body.sync_interval_minutes
        if body.auto_sync_enabled is None:
            src.auto_sync_enabled = body.sync_interval_minutes > 0
    if body.auto_sync_enabled is not None:
        src.auto_sync_enabled = body.auto_sync_enabled
    if body.auto_mine_on_drift is not None:
        src.auto_mine_on_drift = body.auto_mine_on_drift

    src.next_sync_at = compute_next_sync_at(src.auto_sync_enabled, src.sync_interval_minutes)
    await session.flush()
    return _to_source_read(src)


@router.post("/{source_id}/test", response_model=ConnectionTestResponse)
async def test_data_source_connection(
    slug: str,
    source_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
) -> ConnectionTestResponse:
    ns = await get_namespace_or_404(session, slug)
    src = await _get_source_or_404(session, ns.id, source_id)
    connector = build_connector(
        src.kind, config=decrypt_config(src.encrypted_config), scope_filter=src.scope_filter_json
    )
    ok, message, details = await asyncio.to_thread(connector.test_connection)
    return ConnectionTestResponse(ok=ok, message=message, details=details)


@router.post(
    "/{source_id}/scan",
    response_model=ScanSummaryResponse | BackgroundJobRead,
)
async def scan_data_source(
    slug: str,
    source_id: uuid.UUID,
    async_job: bool = Query(
        default=False, description="If true, enqueue on PostgreSQL background worker"
    ),
    auto_drift: bool = Query(
        default=True, description="Automatically generate incremental draft if drift detected"
    ),
    session: AsyncSession = Depends(get_db_session),
) -> ScanSummaryResponse | BackgroundJobRead:
    ns = await get_namespace_or_404(session, slug)
    src = await _get_source_or_404(session, ns.id, source_id)

    if async_job:
        job = await enqueue_job(
            session,
            namespace_id=ns.id,
            job_type=JobType.SOURCE_SCAN,
            payload={
                "data_source_id": str(src.id),
                "trigger": "manual_async",
                "auto_drift": auto_drift,
            },
        )
        return BackgroundJobRead.model_validate(job)

    nsid, source_name = ns.id, src.name
    try:
        summary = await sync_data_source(session, src.id)
        if auto_drift and summary.has_meaningful_changes:
            await maybe_trigger_auto_drift_mining(session, src, summary, trigger="manual_scan")
        return summary
    except Exception as exc:
        from ontopulse.worker.alerts import enqueue

        await session.rollback()
        await enqueue(session, nsid, "来源扫描失败", source_name)
        await session.commit()
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Source scan failed: {exc}",
        ) from exc


@router.get("/{source_id}/assets", response_model=list[PhysicalAssetRead])
async def list_source_assets(
    slug: str,
    source_id: uuid.UUID,
    kind: AssetKind | None = Query(default=None),
    active_only: bool = Query(default=True),
    session: AsyncSession = Depends(get_db_session),
) -> list[PhysicalAsset]:
    ns = await get_namespace_or_404(session, slug)
    src = await _get_source_or_404(session, ns.id, source_id)

    stmt = select(PhysicalAsset).where(PhysicalAsset.data_source_id == src.id)
    if kind is not None:
        stmt = stmt.where(PhysicalAsset.kind == kind)
    if active_only:
        stmt = stmt.where(PhysicalAsset.is_active.is_(True))
    stmt = stmt.order_by(PhysicalAsset.kind.asc(), PhysicalAsset.qualified_name.asc())
    return list((await session.scalars(stmt)).all())


class ProbeRequest(BaseModel):
    action: str = Field(..., description="Connector-specific read-only probe action")
    params: dict[str, Any] = Field(default_factory=dict)


class ProbeResponse(BaseModel):
    ok: bool
    summary: str
    data: Any = None
    source_anchor: str = ""
    error_info: dict[str, Any] | None = None


@router.post("/{source_id}/probe", response_model=ProbeResponse)
async def probe_data_source(
    slug: str,
    source_id: uuid.UUID,
    body: ProbeRequest,
    session: AsyncSession = Depends(get_db_session),
) -> ProbeResponse:
    ns = await get_namespace_or_404(session, slug)
    src = await _get_source_or_404(session, ns.id, source_id)
    connector = build_connector(
        src.kind, config=decrypt_config(src.encrypted_config), scope_filter=src.scope_filter_json
    )
    if body.action == "call_request":
        raise HTTPException(403, "写入请求需要经过业务动作审批")
    res = await asyncio.to_thread(connector.probe, body.action, body.params)
    return ProbeResponse(
        ok=res.ok,
        summary=res.summary,
        data=res.data,
        source_anchor=res.source_anchor,
        error_info=res.error_info,
    )


class ProbeCapabilitiesRequest(BaseModel):
    class_name: str | None = None
    persist: bool = True


@router.post("/{source_id}/probe-capabilities")
async def probe_data_source_capabilities(
    slug: str,
    source_id: uuid.UUID,
    body: ProbeCapabilitiesRequest | None = None,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Run automated Capability Probe on published objects bound to this DataSource."""
    from ontopulse.connectors.probe import probe_source_capabilities

    ns = await get_namespace_or_404(session, slug)
    src = await _get_source_or_404(session, ns.id, source_id)
    return await probe_source_capabilities(
        session,
        ns.id,
        src.id,
        class_name=body.class_name if body else None,
    )

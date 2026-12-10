"""Data source registration, connectivity testing, scanning, asset browsing, and live probing."""

import asyncio
import re
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.api.deps import get_namespace_or_404
from ontopulse.connectors.registry import build_connector
from ontopulse.connectors.service import sync_data_source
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
    PhysicalAssetRead,
    ScanSummaryResponse,
)
from ontopulse.worker.queue import enqueue_job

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
        created_at=src.created_at,
    )


async def _get_source_or_404(
    session: AsyncSession, namespace_id: uuid.UUID, source_id: uuid.UUID
) -> DataSource:
    src = await session.scalar(
        select(DataSource).where(DataSource.id == source_id, DataSource.namespace_id == namespace_id)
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
        src = DataSource(
            namespace_id=ns.id,
            name=name,
            kind=DataSourceKind.DOCUMENTS,
            description=description,
            encrypted_config=encrypt_config({"path": str(dest_dir)}),
            scope_filter_json={},
            sync_status=SyncStatus.IDLE,
        )
        session.add(src)
        await session.flush()

    summary = await sync_data_source(session, src.id)
    return {
        "source": _to_source_read(src).model_dump(mode="json"),
        "uploaded_files": saved_names,
        "scan_summary": summary.model_dump(mode="json"),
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

    src = DataSource(
        namespace_id=ns.id,
        name=body.name,
        kind=body.kind,
        description=body.description,
        encrypted_config=encrypt_config(body.config),
        scope_filter_json=body.scope_filter,
        sync_status=SyncStatus.IDLE,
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
    async_job: bool = Query(default=False, description="If true, enqueue on PostgreSQL background worker"),
    session: AsyncSession = Depends(get_db_session),
) -> ScanSummaryResponse | BackgroundJobRead:
    ns = await get_namespace_or_404(session, slug)
    src = await _get_source_or_404(session, ns.id, source_id)

    if async_job:
        job = await enqueue_job(
            session,
            namespace_id=ns.id,
            job_type=JobType.SOURCE_SCAN,
            payload={"data_source_id": str(src.id)},
        )
        return BackgroundJobRead.model_validate(job)

    try:
        return await sync_data_source(session, src.id)
    except Exception as exc:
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
    res = await asyncio.to_thread(connector.probe, body.action, body.params)
    return ProbeResponse(
        ok=res.ok,
        summary=res.summary,
        data=res.data,
        source_anchor=res.source_anchor,
    )

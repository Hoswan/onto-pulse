"""Automated Capability Probe: verify field x operator runtime support per DataSource."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ontopulse.models.enums import GroundingLinkType, GroundingTargetKind, LifecycleStatus
from ontopulse.models.orm import GroundingLink, OntologyClass, PhysicalAsset
from ontopulse.retrieval.resolver import query_ontology_object


def _resolve_sample_value(val: Any, now: datetime) -> Any:
    if not isinstance(val, str):
        return val
    s = val.strip()
    if s == "$now":
        return now.isoformat()
    if s.startswith("$now-") and s.endswith("m") and s[5:-1].isdigit():
        return (now - timedelta(minutes=int(s[5:-1]))).isoformat()
    if s.startswith("$now-") and s.endswith("h") and s[5:-1].isdigit():
        return (now - timedelta(hours=int(s[5:-1]))).isoformat()
    return val


async def probe_source_capabilities(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    data_source_id: uuid.UUID,
    *,
    class_name: str | None = None,
) -> dict[str, Any]:
    """Probe all published OntologyClasses bound to `data_source_id` and record live capability status."""
    now = datetime.now(UTC)
    asset_ids = list(
        (
            await session.scalars(
                select(PhysicalAsset.id).where(
                    PhysicalAsset.namespace_id == namespace_id,
                    PhysicalAsset.data_source_id == data_source_id,
                    PhysicalAsset.is_active.is_(True),
                )
            )
        ).all()
    )
    if not asset_ids:
        return {
            "ok": True,
            "data_source_id": str(data_source_id),
            "probed_at": now.isoformat(),
            "classes_probed": 0,
            "healthy_count": 0,
            "results": [],
        }

    class_ids = list(
        (
            await session.scalars(
                select(GroundingLink.target_id).where(
                    GroundingLink.namespace_id == namespace_id,
                    GroundingLink.target_kind == GroundingTargetKind.CLASS,
                    GroundingLink.asset_id.in_(asset_ids),
                    GroundingLink.status == LifecycleStatus.PUBLISHED,
                    GroundingLink.link_type.in_(
                        [
                            GroundingLinkType.R2RML_TABLE,
                            GroundingLinkType.API_ENDPOINT,
                            GroundingLinkType.MCP_TOOL,
                        ]
                    ),
                )
            )
        ).all()
    )
    if not class_ids:
        return {
            "ok": True,
            "data_source_id": str(data_source_id),
            "probed_at": now.isoformat(),
            "classes_probed": 0,
            "healthy_count": 0,
            "results": [],
        }

    classes = list(
        (
            await session.scalars(
                select(OntologyClass)
                .where(
                    OntologyClass.id.in_(class_ids),
                    OntologyClass.status == LifecycleStatus.PUBLISHED,
                )
                .options(selectinload(OntologyClass.properties))
            )
        ).all()
    )
    if class_name:
        target_low = class_name.strip().lower()
        classes = [c for c in classes if c.name.lower() == target_low]

    results: list[dict[str, Any]] = []
    for cls in classes:
        contract = dict(cls.query_contract_json or {})
        raw_sample = dict(
            contract.get("probe_sample_filters") or contract.get("sample_params") or {}
        )
        sample_filters = {k: _resolve_sample_value(v, now) for k, v in raw_sample.items()}

        # 1. Baseline read probe
        base_res = await query_ontology_object(
            session, namespace_id, cls.name, filters=sample_filters, limit=3
        )
        op_status: dict[str, str] = {}
        sample_row: dict[str, Any] = {}
        if base_res.get("ok"):
            op_status["baseline_read"] = "supported_native"
            rows = base_res.get("rows") or []
            if rows and isinstance(rows[0], dict):
                sample_row = rows[0]
        else:
            code = str(base_res.get("error_code") or "")
            op_status["baseline_read"] = (
                "needs_sample_input" if code == "MISSING_REQUIRED_INPUT" else f"broken:{code or 'error'}"
            )

        # 2. If baseline returned a sample row, probe `eq` and `contains` on a safe non-PII field
        if sample_row:
            pii_set = {p.name.lower() for p in cls.properties if p.is_pii}
            eq_field = next(
                (
                    k
                    for k, v in sample_row.items()
                    if k.lower() not in pii_set and isinstance(v, (str, int, float)) and str(v)
                ),
                None,
            )
            if eq_field:
                eq_res = await query_ontology_object(
                    session,
                    namespace_id,
                    cls.name,
                    filters={**sample_filters, eq_field: sample_row[eq_field]},
                    limit=3,
                )
                op_status[f"{eq_field}:eq"] = (
                    "supported_native" if eq_res.get("ok") else "broken"
                )
            str_field = next(
                (
                    k
                    for k, v in sample_row.items()
                    if k.lower() not in pii_set and isinstance(v, str) and len(v.strip()) >= 2
                ),
                None,
            )
            if str_field:
                needle = sample_row[str_field].strip()[:4]
                ct_res = await query_ontology_object(
                    session,
                    namespace_id,
                    cls.name,
                    filters={**sample_filters, f"{str_field}:contains": needle},
                    limit=3,
                )
                if ct_res.get("ok"):
                    is_post = f"{str_field}:contains" in (ct_res.get("post_filters") or [])
                    op_status[f"{str_field}:contains"] = (
                        "supported_post_filter" if is_post else "supported_native"
                    )
                else:
                    op_status[f"{str_field}:contains"] = "broken"

        cap_record = {
            "probed_at": now.isoformat(),
            "status": "healthy"
            if base_res.get("ok")
            else ("needs_sample" if op_status.get("baseline_read") == "needs_sample_input" else "degraded"),
            "row_count_sampled": int(base_res.get("row_count") or 0),
            "latency_ms": int(base_res.get("latency_ms") or 0),
            "error_code": base_res.get("error_code"),
            "operators": op_status,
        }
        contract["capabilities"] = cap_record
        cls.query_contract_json = contract
        results.append(
            {
                "class_name": cls.name,
                "entity_kind": cls.entity_kind or "entity",
                **cap_record,
            }
        )

    await session.flush()
    return {
        "ok": True,
        "data_source_id": str(data_source_id),
        "probed_at": now.isoformat(),
        "classes_probed": len(results),
        "healthy_count": sum(1 for r in results if r["status"] == "healthy"),
        "results": results,
    }

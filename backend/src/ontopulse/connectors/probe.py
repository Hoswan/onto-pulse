"""Automated Capability Probe for published OntologyClasses & OntologyRelations.

Probes multiple non-PII fields across representative operators (`eq`, `contains`, `in`, `gt`)
AND verifies outgoing executable relations via `traverse_relation_instances`, persisting
verified capabilities into `OntologyClass.query_contract_json["capabilities"]`.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ontopulse.models.enums import GroundingLinkType, GroundingTargetKind, LifecycleStatus
from ontopulse.models.orm import GroundingLink, OntologyClass, OntologyRelation, PhysicalAsset
from ontopulse.retrieval.resolver import query_ontology_object, traverse_relation_instances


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
    if s.startswith("$now-") and s.endswith("d") and s[5:-1].isdigit():
        return (now - timedelta(days=int(s[5:-1]))).isoformat()
    return val


async def probe_source_capabilities(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    data_source_id: uuid.UUID,
    *,
    class_name: str | None = None,
    max_fields_per_class: int = 4,
    probe_relations: bool = True,
) -> dict[str, Any]:
    """Probe published OntologyClasses (multi-field x multi-operator) & outgoing relations bound to `data_source_id`."""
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
    class_ids: list[uuid.UUID] = []
    if asset_ids:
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

    classes: list[OntologyClass] = []
    if class_ids:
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

    # Preload published outgoing relations for relation capability probing
    outgoing_rels_by_cls: dict[uuid.UUID, list[OntologyRelation]] = {}
    if probe_relations and classes:
        rels = list(
            (
                await session.scalars(
                    select(OntologyRelation).where(
                        OntologyRelation.namespace_id == namespace_id,
                        OntologyRelation.status == LifecycleStatus.PUBLISHED,
                        OntologyRelation.source_class_id.in_([c.id for c in classes]),
                    )
                )
            ).all()
        )
        for r in rels:
            if r.retire_at and r.retire_at <= now:
                continue
            outgoing_rels_by_cls.setdefault(r.source_class_id, []).append(r)

    results: list[dict[str, Any]] = []
    relation_results: list[dict[str, Any]] = []
    for cls in classes:
        if cls.retire_at and cls.retire_at <= now:
            continue
        contract = dict(cls.query_contract_json or {})
        raw_sample = dict(
            contract.get("probe_sample_filters") or contract.get("sample_params") or {}
        )
        sample_filters = {k: _resolve_sample_value(v, now) for k, v in raw_sample.items()}

        # 1. Baseline read probe (sample up to 5 rows so nullable multi-role FKs find live seeds)
        base_res = await query_ontology_object(
            session,
            namespace_id,
            cls.name,
            filters=sample_filters,
            limit=5,
        )
        op_status: dict[str, str] = {}
        rel_status: dict[str, str] = {}
        sample_row: dict[str, Any] | None = None
        if base_res.get("ok"):
            op_status["baseline_read"] = "supported_native"
            rows = base_res.get("rows") or []
            if rows and isinstance(rows[0], dict):
                sample_row = rows[0]
        else:
            code = str(base_res.get("error_code") or "")
            op_status["baseline_read"] = (
                "needs_sample_input"
                if code == "MISSING_REQUIRED_INPUT"
                else f"broken:{code or 'error'}"
            )

        # 2. Multi-field x multi-operator probes on safe non-PII fields
        if sample_row:
            pii_set = {p.name.lower() for p in cls.properties if p.is_pii}
            candidate_fields = [
                (k, v)
                for k, v in sample_row.items()
                if k.lower() not in pii_set
                and isinstance(v, (str, int, float))
                and not isinstance(v, bool)
                and str(v).strip()
            ][: max(1, max_fields_per_class)]

            for fname, fval in candidate_fields:
                # 2a. Equality (`eq`)
                eq_res = await query_ontology_object(
                    session,
                    namespace_id,
                    cls.name,
                    filters={**sample_filters, fname: fval},
                    limit=3,
                )
                if eq_res.get("ok"):
                    is_post = f"{fname}:eq" in (eq_res.get("post_filters") or [])
                    op_status[f"{fname}:eq"] = (
                        "supported_post_filter" if is_post else "supported_native"
                    )
                else:
                    op_status[f"{fname}:eq"] = "broken"

                # 2b. String `contains` + `in`
                if isinstance(fval, str) and len(fval.strip()) >= 2:
                    needle = fval.strip()[:4]
                    ct_res = await query_ontology_object(
                        session,
                        namespace_id,
                        cls.name,
                        filters={**sample_filters, f"{fname}:contains": needle},
                        limit=3,
                    )
                    if ct_res.get("ok"):
                        is_post = f"{fname}:contains" in (ct_res.get("post_filters") or [])
                        op_status[f"{fname}:contains"] = (
                            "supported_post_filter" if is_post else "supported_native"
                        )
                    else:
                        op_status[f"{fname}:contains"] = "broken"

                    in_res = await query_ontology_object(
                        session,
                        namespace_id,
                        cls.name,
                        filters={**sample_filters, f"{fname}:in": [fval]},
                        limit=3,
                    )
                    if in_res.get("ok"):
                        is_post = f"{fname}:in" in (in_res.get("post_filters") or [])
                        op_status[f"{fname}:in"] = (
                            "supported_post_filter" if is_post else "supported_native"
                        )
                    else:
                        op_status[f"{fname}:in"] = "broken"

                # 2c. Numeric range (`gte`)
                elif isinstance(fval, (int, float)):
                    gte_res = await query_ontology_object(
                        session,
                        namespace_id,
                        cls.name,
                        filters={**sample_filters, f"{fname}:gte": fval},
                        limit=3,
                    )
                    if gte_res.get("ok"):
                        is_post = f"{fname}:gte" in (gte_res.get("post_filters") or [])
                        op_status[f"{fname}:gte"] = (
                            "supported_post_filter" if is_post else "supported_native"
                        )
                    else:
                        op_status[f"{fname}:gte"] = "broken"

            # 3. Probe outgoing executable OntologyRelations using live non-null sample seeds
            if probe_relations:
                sampled_rows = [r for r in (base_res.get("rows") or []) if isinstance(r, dict)][:5]
                id_field = cls.identifier_field or next(iter(sample_row.keys()), None)
                for rel in outgoing_rels_by_cls.get(cls.id, []):
                    spec = dict(rel.resolution_spec_json or {})
                    src_f = str(spec.get("source_field") or spec.get("source_key") or id_field or "")
                    # Prefer sampled rows where the relation's source_field is non-null
                    candidate_seeds: list[Any] = []
                    for r in sampled_rows:
                        if src_f and r.get(src_f) is None:
                            continue
                        sv = r.get(id_field) if id_field else None
                        seed_val = sv if sv is not None else (r.get(src_f) if src_f else None)
                        if seed_val is not None and seed_val not in candidate_seeds:
                            candidate_seeds.append(seed_val)
                    if not candidate_seeds:
                        rel_status[rel.name] = "skipped_no_seed"
                        relation_results.append(
                            {
                                "source_class": cls.name,
                                "relation": rel.name,
                                "status": "skipped_no_seed",
                                "row_count_sampled": 0,
                            }
                        )
                        continue

                    final_status = "supported_empty"
                    final_rows = 0
                    final_latency = 0
                    final_err: str | None = None
                    used_seed: Any = candidate_seeds[0]
                    for cand_seed in candidate_seeds[:3]:
                        used_seed = cand_seed
                        r_res = await traverse_relation_instances(
                            session,
                            namespace_id,
                            cls.name,
                            rel.name,
                            source_ids=[cand_seed],
                            direction="outgoing",
                            limit=2,
                        )
                        final_latency = int(r_res.get("latency_ms") or 0)
                        if r_res.get("ok"):
                            rc = int(r_res.get("row_count") or 0)
                            if rc > 0:
                                final_status = "supported"
                                final_rows = rc
                                final_err = None
                                break
                            final_status = "supported_empty"
                        else:
                            final_err = str(r_res.get("error_code") or "error")
                            final_status = f"broken:{final_err}"
                            break

                    rel_status[rel.name] = final_status
                    relation_results.append(
                        {
                            "source_class": cls.name,
                            "relation": rel.name,
                            "status": final_status,
                            "row_count_sampled": final_rows,
                            "latency_ms": final_latency,
                            "seed_used": str(used_seed),
                            "error_code": final_err,
                        }
                    )

        cap_record: dict[str, Any] = {
            "probed_at": now.isoformat(),
            "status": "healthy"
            if base_res.get("ok")
            else (
                "needs_sample"
                if op_status.get("baseline_read") == "needs_sample_input"
                else "degraded"
            ),
            "row_count_sampled": int(base_res.get("row_count") or 0),
            "latency_ms": int(base_res.get("latency_ms") or 0),
            "error_code": base_res.get("error_code"),
            "operators": op_status,
            "relations": rel_status,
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

    # 4. Also probe published read-only Query Operators bound to this DataSource
    from ontopulse.models.orm import OntologyQueryOperator
    from ontopulse.retrieval.query_operators import execute_query_operator

    ops = list(
        (
            await session.scalars(
                select(OntologyQueryOperator).where(
                    OntologyQueryOperator.namespace_id == namespace_id,
                    OntologyQueryOperator.data_source_id == data_source_id,
                    OntologyQueryOperator.status == LifecycleStatus.PUBLISHED,
                )
            )
        ).all()
    )
    operator_results: list[dict[str, Any]] = []
    for op in ops:
        if op.retire_at and op.retire_at <= now:
            continue
        op_contract = dict(op.query_contract_json or {})
        raw_op_sample = op_contract.get("probe_sample_filters") or op_contract.get("sample_params")
        op_sample = (
            {str(k): _resolve_sample_value(v, now) for k, v in raw_op_sample.items()}
            if isinstance(raw_op_sample, dict)
            else {}
        )
        op_res = await execute_query_operator(
            session, namespace_id, op.name, params=op_sample, limit=3
        )
        op_status_val = (
            "healthy"
            if op_res.get("ok")
            else (
                "needs_sample"
                if op_res.get("error_code") == "MISSING_REQUIRED_INPUT"
                else "degraded"
            )
        )
        op_cap = {
            "probed_at": now.isoformat(),
            "status": op_status_val,
            "row_count_sampled": int(op_res.get("row_count") or 0),
            "latency_ms": int(op_res.get("latency_ms") or 0),
            "error_code": op_res.get("error_code"),
        }
        op_contract["capabilities"] = op_cap
        op.query_contract_json = op_contract
        operator_results.append({"operator": op.name, "binding_kind": op.binding_kind, **op_cap})

    await session.flush()
    return {
        "ok": True,
        "data_source_id": str(data_source_id),
        "probed_at": now.isoformat(),
        "classes_probed": len(results),
        "relations_probed": len(relation_results),
        "operators_probed": len(operator_results),
        "healthy_count": sum(1 for r in results if r["status"] == "healthy")
        + sum(1 for r in operator_results if r["status"] == "healthy"),
        "results": results,
        "relation_results": relation_results,
        "operator_results": operator_results,
    }

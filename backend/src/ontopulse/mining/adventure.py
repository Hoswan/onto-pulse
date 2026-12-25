"""Replay a captured, read-only proposal on a fresh scan, without running an Agent."""

import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any
from uuid import UUID

from ontopulse.models.orm import EvalScenario

SAMPLE_VERSION = 6


def replay(
    root: Path,
    namespace: str,
    sources: dict[str, UUID],
    assets: dict[tuple[UUID, str], tuple[UUID, str]],
) -> tuple[dict[str, Any], dict[str, Any]]:
    capture = root / "mined"
    manifest = json.loads((capture / "run.json").read_text(encoding="utf-8"))
    if manifest["sample_version"] != SAMPLE_VERSION:
        raise ValueError("示例提案版本与当前服务不匹配，请同步更新示例文件。")
    hashes = {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for folder in sources
        for path in (root / folder).rglob("*")
        if path.is_file() and not path.name.startswith(".")
    }
    if hashes != manifest["inputs_sha256"]:
        raise ValueError("示例来源与挖掘时不一致，请恢复原始文件或在新空间重新挖掘。")
    raw = (capture / "proposal.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != manifest["proposal_sha256"]:
        raise ValueError("示例提案校验失败，请恢复原始文件。")

    # IDs are local to a workspace. The DB guarantees unique (data_source_id, qualified_name).
    ids = {old: str(sources[key]) for key, old in manifest["source_ids"].items()}
    for old, (folder, name) in manifest["assets"].items():
        asset = assets.get((sources[folder], name))
        if asset is None:
            raise ValueError(f"无法在当前扫描结果中定位 {folder}/{name}，请重新挖掘。")
        ids[old] = str(asset[0])
    old_iri = f"/ns/{manifest['workspace']}/"
    payload = json.loads(raw)
    # Outside a Git checkout the connector reports @local. The same files in a
    # checkout carry its revision, including in line-level evidence references.
    repo = assets[(sources["codebase"], "repo:codebase")][1]
    uid = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")

    def bind(value: Any) -> Any:
        if isinstance(value, dict):
            # Keep the text a reader saw when it was mined, including literal citations.
            # Machine-readable source_anchors and evidence still follow the new scan.
            return {k: v if k == "content_markdown" else bind(v) for k, v in value.items()}
        if isinstance(value, list):
            return [bind(v) for v in value]
        if isinstance(value, str):
            value = value.replace(old_iri, f"/ns/{namespace}/").replace("repo:codebase@local", repo)
            return uid.sub(lambda m: ids[m[0]], value)
        return value

    payload = bind(payload)
    if any(item["entity_kind"] == "action" for item in payload["items"]):
        raise ValueError("此示例仅支持回放只读提案。")
    # An independent CLI submission has a changeset receipt, but no daemon task.
    payload["mining_mode"] = "sample_replay"
    return payload, {
        key: manifest[key]
        for key in (
            "changeset_id",
            "proposal_sha256",
            "skill_sha256",
            "runtime_provider",
            "completed_at",
        )
    }


def evaluation_scenarios(ns_id: UUID, root: Path) -> list[EvalScenario]:
    """Frozen checks from direct CSV reconciliation, separate from the mined proposal."""
    checks = json.loads((root / "mined" / "checks.json").read_text(encoding="utf-8"))
    return [
        EvalScenario(
            namespace_id=ns_id,
            name=check["name"],
            question=check["question"],
            expected_tier=check["expected_tier"],
            assertions_json=check["assertions"],
        )
        for check in checks
    ]


def verify_structure(baseline: dict[str, Any], proposal: dict[str, Any]) -> None:
    """Fail closed if the current L1 scan no longer supports the archived L2 proposal."""

    def signatures(items: list[dict[str, Any]]) -> list[str]:
        facts = []
        for item in items:
            p = item["payload"]
            kind = item["entity_kind"]
            if kind == "class":
                fields = sorted((f["name"], f["asset_id"], f["xsd_type"]) for f in p["properties"])
                fact = (kind, p["name"], p["identifier_field"], p["groundings"], fields)
            elif kind == "relation":
                binding = p["resolution_spec_json"]
                fact = (
                    kind,
                    p["name"],
                    p["source_class_name"],
                    binding["source_field"],
                    p["target_class_name"],
                    binding["target_field"],
                    p["cardinality"],
                    binding["strategy"],
                )
            else:
                continue
            facts.append(json.dumps(fact, sort_keys=True))
        return sorted(facts)

    def protected_fields(items: list[dict[str, Any]]) -> set[str]:
        return {
            field["asset_id"]
            for item in items
            if item["entity_kind"] == "class"
            for field in item["payload"]["properties"]
            if field.get("is_pii")
        }

    if not protected_fields(baseline["items"]) <= protected_fields(proposal["items"]):
        raise ValueError("提案缺少当前结构扫描识别的敏感字段标记。")
    if signatures(baseline["items"]) != signatures(proposal["items"]):
        raise ValueError("扫描结果与原提案中的对象、字段或关系不一致，请从示例数据重新挖掘。")

    # Preserve every scan conflict. A semantic review can discover further discrepancies
    # between the supplied procedures and SQL, which must also go through approval.
    def conflicts(items: list[dict[str, Any]]) -> Counter[str]:
        return Counter(
            json.dumps(item["payload"], sort_keys=True)
            for item in items
            if item["entity_kind"] == "conflict"
        )

    if not conflicts(baseline["items"]) <= conflicts(proposal["items"]):
        raise ValueError("示例提案缺少结构扫描发现的冲突，请重新挖掘。")
    if any(
        item["entity_kind"] == "conflict" and item.get("triage_bucket") != "p0_conflict"
        for item in proposal["items"]
    ):
        raise ValueError("示例提案中的冲突必须逐项评审。")

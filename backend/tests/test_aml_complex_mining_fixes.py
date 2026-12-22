"""Regression tests replicating the complex enterprise `aml_system` stress-test findings:
1. `_singularize` preserves trailing 'e' on cases/databases/releases/purchases/warehouses/responses
2. 100% relation recall across multi-role Case->User FKs, *_id->cases.id FKs, case_no business-key FKs, and ORM ForeignKeys
3. Zero builtin zombie Wikis / zero dangling builtin bindings during mining enrichment
4. Multi-Enum coverage (CaseStatus, PoliceStatus, Priority — including nullable columns)
5. Trace-to-Playbook distillation preserves generalized CLI args and generates clean ASCII slugs
6. `grade_agent_trace` rejects unrecognized rubric keys instead of silently awarding 1.0
"""

from __future__ import annotations

import tempfile
import uuid
from pathlib import Path

import duckdb
import pytest
from sqlalchemy import text

from ontopulse.connectors.base import _singularize, infer_implicit_fks
from ontopulse.connectors.codebase import CodebaseConnector
from ontopulse.connectors.duckdb_connector import DuckDbConnector
from ontopulse.core.database import dispose_engine, get_session_factory
from ontopulse.evaluation.trace_eval import grade_agent_trace
from ontopulse.evaluation.trace_miner import _build_playbook_proposal_from_traces
from ontopulse.models.orm import AgentTrace


def test_singularize_handles_enterprise_table_names() -> None:
    assert _singularize("cases") == "case"
    assert _singularize("databases") == "database"
    assert _singularize("releases") == "release"
    assert _singularize("purchases") == "purchase"
    assert _singularize("warehouses") == "warehouse"
    assert _singularize("responses") == "response"
    assert _singularize("expenses") == "expense"
    assert _singularize("licenses") == "license"
    assert _singularize("courses") == "course"
    assert _singularize("statuses") == "status"
    assert _singularize("batches") == "batch"
    assert _singularize("addresses") == "address"
    assert _singularize("classes") == "class"
    assert _singularize("boxes") == "box"
    assert _singularize("aliases") == "alias"
    assert _singularize("entries") == "entry"


def test_infer_implicit_fks_aml_cases_roles_and_business_keys() -> None:
    table_cols = {
        "aml.main.users": [
            {
                "name": "id",
                "data_type": "VARCHAR",
                "is_pk": True,
                "stats": {"top_values": [{"value": "u1001"}, {"value": "u1002"}, {"value": "u1003"}]},
            },
            {"name": "username", "data_type": "VARCHAR", "is_pk": False, "stats": {}},
        ],
        "aml.main.cases": [
            {
                "name": "id",
                "data_type": "VARCHAR",
                "is_pk": True,
                "stats": {"top_values": [{"value": "case-001"}, {"value": "case-002"}]},
            },
            {"name": "case_no", "data_type": "VARCHAR", "is_pk": False, "stats": {}},
            {"name": "registrar_id", "data_type": "VARCHAR", "is_pk": False, "stats": {"top_values": [{"value": "u1001"}]}},
            {"name": "analyzer_id", "data_type": "VARCHAR", "is_pk": False, "stats": {"top_values": [{"value": "u1002"}]}},
            {"name": "reviewer_id", "data_type": "VARCHAR", "is_pk": False, "stats": {"top_values": [{"value": "u1003"}]}},
            {"name": "police_liaison_id", "data_type": "VARCHAR", "is_pk": False, "stats": {}},
            {"name": "regional_compliance_officer_id", "data_type": "VARCHAR", "is_pk": False, "stats": {}},
        ],
        "aml.main.attachments": [
            {"name": "id", "data_type": "VARCHAR", "is_pk": True, "stats": {}},
            {"name": "case_id", "data_type": "VARCHAR", "is_pk": False, "stats": {}},
            {"name": "uploader_id", "data_type": "VARCHAR", "is_pk": False, "stats": {"top_values": [{"value": "u1002"}]}},
        ],
        "aml.main.case_history": [
            {"name": "id", "data_type": "VARCHAR", "is_pk": True, "stats": {}},
            {"name": "case_id", "data_type": "VARCHAR", "is_pk": False, "stats": {}},
            {"name": "operator_id", "data_type": "VARCHAR", "is_pk": False, "stats": {}},
        ],
        "aml.main.ai_report": [
            {"name": "id", "data_type": "VARCHAR", "is_pk": True, "stats": {}},
            {"name": "case_no", "data_type": "VARCHAR", "is_pk": False, "stats": {}},
        ],
        "aml.main.report_analyze_conversation": [
            {"name": "conversation_id", "data_type": "VARCHAR", "is_pk": True, "stats": {}},
            {"name": "case_no", "data_type": "VARCHAR", "is_pk": False, "stats": {}},
        ],
    }

    inferred = infer_implicit_fks(table_cols, set(), "duckdb")
    pairs = {
        (
            a.metadata["source_table"].split(".")[-1],
            a.metadata["source_column"],
            a.metadata["target_table"].split(".")[-1],
            a.metadata["target_column"],
        )
        for a in inferred
    }

    assert ("attachments", "case_id", "cases", "id") in pairs
    assert ("case_history", "case_id", "cases", "id") in pairs
    assert ("cases", "registrar_id", "users", "id") in pairs
    assert ("cases", "analyzer_id", "users", "id") in pairs
    assert ("cases", "reviewer_id", "users", "id") in pairs
    assert ("cases", "police_liaison_id", "users", "id") in pairs
    assert ("cases", "regional_compliance_officer_id", "users", "id") in pairs
    assert ("attachments", "uploader_id", "users", "id") in pairs
    assert ("case_history", "operator_id", "users", "id") in pairs
    assert ("ai_report", "case_no", "cases", "case_no") in pairs
    assert ("report_analyze_conversation", "case_no", "cases", "case_no") in pairs


def test_codebase_extracts_sqlalchemy_foreign_keys_and_relationships() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        models_py = Path(tmp) / "models.py"
        models_py.write_text(
            '''
from enum import StrEnum
from sqlalchemy import Column, ForeignKey, String
from sqlalchemy.orm import DeclarativeBase, relationship

class Base(DeclarativeBase):
    pass

class CaseStatus(StrEnum):
    OPEN = "OPEN"
    CLOSED = "CLOSED"

class PoliceStatus(StrEnum):
    PENDING = "PENDING"
    REPORTED = "REPORTED"

class Priority(StrEnum):
    HIGH = "HIGH"
    LOW = "LOW"

class User(Base):
    __tablename__ = "users"
    id = Column(String, primary_key=True)
    username = Column(String)

class Case(Base):
    __tablename__ = "cases"
    id = Column(String, primary_key=True)
    case_no = Column(String)
    status = Column(String)
    police_status = Column(String)
    priority = Column(String)
    analyzer_id = Column(String, ForeignKey("users.id"))
    reviewer_id = Column(String, ForeignKey("users.id"))
    baseline_id = Column(String, ForeignKey("users.id"))
    analyzer = relationship("User", foreign_keys=[analyzer_id])
    reviewer = relationship("User", foreign_keys=[reviewer_id])
''',
            encoding="utf-8",
        )

        scan = CodebaseConnector({"path": tmp, "name": "aml_repo"}).scan()
        case_orm = next(a for a in scan.assets if a.name == "Case")
        fks = case_orm.metadata["foreign_keys"]
        fk_cols = {(f["column"], f["target_table"], f["target_column"]) for f in fks}
        assert ("analyzer_id", "users", "id") in fk_cols
        assert ("reviewer_id", "users", "id") in fk_cols
        assert ("baseline_id", "users", "id") in fk_cols

        rels = case_orm.metadata["relationships"]
        rel_map = {r["foreign_key"]: r["attr"] for r in rels}
        assert rel_map["analyzer_id"] == "analyzer"
        assert rel_map["reviewer_id"] == "reviewer"


@pytest.mark.asyncio
async def test_aml_mining_zero_builtin_wikis_multi_role_relations_and_multi_enums() -> None:
    """End-to-end HTTP API mining test on an AML-like DuckDB + SQLAlchemy codebase with builtin ontologies present."""
    import httpx

    from ontopulse.main import app

    await dispose_engine()
    slug = f"aml-fix-{uuid.uuid4().hex[:8]}"
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "aml.duckdb"
        c = duckdb.connect(str(db_path))
        c.execute("CREATE TABLE users (id VARCHAR PRIMARY KEY, username VARCHAR, password VARCHAR)")
        c.execute(
            "INSERT INTO users VALUES ('u1001', 'reg', 'sec1'), ('u1002', 'ana', 'sec2'), ('u1003', 'rev', 'sec3')"
        )
        c.execute(
            """
            CREATE TABLE cases (
                id VARCHAR PRIMARY KEY,
                case_no VARCHAR,
                status VARCHAR,
                police_status VARCHAR,
                priority VARCHAR,
                registrar_id VARCHAR,
                analyzer_id VARCHAR,
                reviewer_id VARCHAR,
                baseline_id VARCHAR,
                pboc_submitter_id VARCHAR
            )
            """
        )
        c.execute(
            """
            INSERT INTO cases VALUES
                ('case-001', 'AML-2026-0001', 'OPEN', 'PENDING', 'HIGH', 'u1001', 'u1002', 'u1003', 'u1003', NULL),
                ('case-002', 'AML-2026-0002', 'LEGACY_FROZEN', NULL, 'LOW', 'u1001', 'u1002', 'u1002', NULL, 'u1001')
            """
        )
        c.execute("CREATE TABLE attachments (id VARCHAR PRIMARY KEY, case_id VARCHAR, uploader_id VARCHAR)")
        c.execute("INSERT INTO attachments VALUES ('att-1', 'case-001', 'u1002')")
        c.execute("CREATE TABLE ai_report (id VARCHAR PRIMARY KEY, case_no VARCHAR, summary VARCHAR)")
        c.execute("INSERT INTO ai_report VALUES ('ai-1', 'AML-2026-0002', 'Suspicious pattern')")
        c.close()

        code_dir = Path(tmp) / "repo"
        code_dir.mkdir()
        (code_dir / "models.py").write_text(
            '''
from enum import StrEnum
from sqlalchemy import Column, ForeignKey, String
from sqlalchemy.orm import DeclarativeBase, relationship

class Base(DeclarativeBase):
    pass

class CaseStatus(StrEnum):
    OPEN = "OPEN"
    CLOSED = "CLOSED"

class PoliceStatus(StrEnum):
    PENDING = "PENDING"
    REPORTED = "REPORTED"

class Priority(StrEnum):
    HIGH = "HIGH"
    LOW = "LOW"

class User(Base):
    __tablename__ = "users"
    id = Column(String, primary_key=True)
    username = Column(String)
    password = Column(String)

class Case(Base):
    __tablename__ = "cases"
    id = Column(String, primary_key=True)
    case_no = Column(String)
    status = Column(String)
    police_status = Column(String)
    priority = Column(String)
    registrar_id = Column(String, ForeignKey("users.id"))
    analyzer_id = Column(String, ForeignKey("users.id"))
    reviewer_id = Column(String, ForeignKey("users.id"))
    baseline_id = Column(String, ForeignKey("users.id"))
    pboc_submitter_id = Column(String, ForeignKey("users.id"))
    analyzer = relationship("User", foreign_keys=[analyzer_id])
    reviewer = relationship("User", foreign_keys=[reviewer_id])
''',
            encoding="utf-8",
        )

        assert len(DuckDbConnector({"path": str(db_path)}).scan().assets) > 0

        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://testserver",
            ) as client:
                r_ns = await client.post(
                    "/api/v1/namespaces", json={"slug": slug, "name": "AML Regression", "language": "zh"}
                )
                assert r_ns.status_code == 201, r_ns.text

                r_db = await client.post(
                    f"/api/v1/namespaces/{slug}/sources",
                    json={"name": "aml-db", "kind": "duckdb", "config": {"path": str(db_path)}},
                )
                assert r_db.status_code == 201, r_db.text
                r_db_scan = await client.post(
                    f"/api/v1/namespaces/{slug}/sources/{r_db.json()['id']}/scan"
                )
                assert r_db_scan.status_code == 200, r_db_scan.text

                r_code = await client.post(
                    f"/api/v1/namespaces/{slug}/sources",
                    json={"name": "aml-code", "kind": "codebase", "config": {"path": str(code_dir), "name": "aml"}},
                )
                assert r_code.status_code == 201, r_code.text
                r_code_scan = await client.post(
                    f"/api/v1/namespaces/{slug}/sources/{r_code.json()['id']}/scan"
                )
                assert r_code_scan.status_code == 200, r_code_scan.text

                r_mine = await client.post(
                    f"/api/v1/namespaces/{slug}/mining/run",
                    json={"use_llm": False},
                )
                assert r_mine.status_code == 200, r_mine.text
                cs_id = r_mine.json().get("changeset_id") or r_mine.json()["id"]
                r_cs = await client.get(f"/api/v1/namespaces/{slug}/changesets/{cs_id}")
                assert r_cs.status_code == 200, r_cs.text
                items = r_cs.json()["items"]

                # 1. All 5 multi-role Case->User + Attachment->Case + Attachment->User + AiReport->Case(case_no)
                rel_items = [it for it in items if it["entity_kind"] == "relation"]
                rel_joins = {
                    (
                        it["payload_json"]["source_class_name"],
                        it["payload_json"]["target_class_name"],
                        (it["payload_json"].get("resolution_spec_json") or {}).get("source_field"),
                        (it["payload_json"].get("resolution_spec_json") or {}).get("target_field"),
                    )
                    for it in rel_items
                }
                assert ("Case", "User", "registrar_id", "id") in rel_joins
                assert ("Case", "User", "analyzer_id", "id") in rel_joins
                assert ("Case", "User", "reviewer_id", "id") in rel_joins
                assert ("Case", "User", "baseline_id", "id") in rel_joins
                assert ("Case", "User", "pboc_submitter_id", "id") in rel_joins
                assert ("Attachment", "Case", "case_id", "id") in rel_joins
                assert ("Attachment", "User", "uploader_id", "id") in rel_joins
                assert ("AiReport", "Case", "case_no", "case_no") in rel_joins
                rel_names = [it["payload_json"]["name"] for it in rel_items]
                assert len(rel_names) == len(set(rel_names))

                # 2. Multi-Enum coverage on Case: status, police_status, AND priority all decoded!
                case_cls = next(
                    it for it in items if it["entity_kind"] == "class" and it["payload_json"]["name"] == "Case"
                )
                props_by_name = {pr["name"]: pr for pr in case_cls["payload_json"]["properties"]}
                assert "OPEN" in props_by_name["status"]["enum_values"]
                assert "PENDING" in props_by_name["police_status"]["enum_values"]
                assert "HIGH" in props_by_name["priority"]["enum_values"]

                # 3. ZERO builtin zombie Wikis!
                wiki_items = [it for it in items if it["entity_kind"] == "wiki"]
                wiki_targets = {
                    b["target_name"]
                    for it in wiki_items
                    for b in (it["payload_json"].get("bindings") or [])
                }
                for builtin_name in ("ApplicationSystem", "DataSource", "Database", "Column", "Person"):
                    assert builtin_name not in wiki_targets, f"Builtin '{builtin_name}' leaked into Wikis!"
        finally:
            async with get_session_factory()() as db:
                await db.execute(text("DELETE FROM namespaces WHERE slug = :s"), {"s": slug})
                await db.commit()
            await dispose_engine()


def test_trace_distillation_preserves_args_and_clean_ascii_slug() -> None:
    tr = AgentTrace(
        id=uuid.uuid4(),
        namespace_id=uuid.uuid4(),
        question="核查 AI 辅助报告案件 AML-2026-0002 的分析人与复核人同人是否合规？",
        answer="案件 AML-2026-0002 存在 AIReport，属于 AI 辅助流例外，合规。",
        feedback_signal="positive",
        retrieved_entities=["Case", "User", "AIReport"],
        tools_called=[
            {
                "tool": "ontopulse query object",
                "args": {"object": "Case", "case_no": "AML-2026-0002"},
            },
            {
                "tool": "ontopulse query relation",
                "args": {
                    "object": "Case",
                    "relation": "Case_Analyzer",
                    "id": "case-002",
                },
            },
            {
                "tool": "ontopulse query relation",
                "args": {
                    "source_class": "Case",
                    "relation_name": "AML_CASE_HAS_AI_REPORT",
                    "id": "case-002",
                },
            },
            {
                "tool": "ontopulse query operator",
                "args": {"operator": "Case.audit_timeline", "params": {"case_id": "case-002"}},
            },
        ],
    )
    prop = _build_playbook_proposal_from_traces([tr])
    assert prop is not None
    slug = prop["payload"]["slug"]
    assert slug.isascii()
    assert len(slug) <= 64
    assert "case" in slug

    md = prop["payload"]["content_markdown"]
    assert "ontopulse query object Case --case_no <id>" in md
    assert "ontopulse query instance" not in md
    assert "ontopulse query relation Case Case_Analyzer --id <id>" in md
    assert "ontopulse query relation Case AML_CASE_HAS_AI_REPORT --id <id>" in md
    assert "ontopulse query operator Case.audit_timeline --case_id <case_id>" in md
    assert "<Object>" not in md
    assert "# ontopulse query relation" not in md


def test_grade_agent_trace_rejects_unrecognized_rubric_keys() -> None:
    res = grade_agent_trace(
        question="Check AML case",
        final_answer="Looks fine",
        tools_called=[{"tool": "query_object"}],
        retrieved_entities=["Case"],
        rubric={"custom_typo_key": ["foo"]},
    )
    assert res["passed"] is False
    assert res["unknown_rubric_keys"] == ["custom_typo_key"]
    assert res["warnings"]
    assert res["dimensions"]["rubric_schema"]["passed"] is False


def test_cli_query_object_and_instance_alias() -> None:
    from ontopulse.cli.main import build_parser

    parser = build_parser()
    ns_obj, extra_obj = parser.parse_known_args(["query", "object", "Case", "--case_no", "AML-1"])
    assert ns_obj.cmd == "query"
    assert ns_obj.query_cmd == "object"
    assert ns_obj.class_name == "Case"
    assert extra_obj == ["--case_no", "AML-1"]

    ns_inst, extra_inst = parser.parse_known_args(["query", "instance", "Case", "--case_no", "AML-1"])
    assert ns_inst.cmd == "query"
    assert ns_inst.query_cmd == "instance"
    assert ns_inst.class_name == "Case"
    assert extra_inst == ["--case_no", "AML-1"]


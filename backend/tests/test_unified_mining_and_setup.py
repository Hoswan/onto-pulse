"""Tests for unified L1+L2 `onto-mine` baseline pipeline, provenance tagging, guided `ontopulse setup`, and `--help`."""

from __future__ import annotations

import json
import uuid
from pathlib import Path

import duckdb
import pytest
from httpx import ASGITransport, AsyncClient

from ontopulse.cli import config as cli_config
from ontopulse.cli.daemon import build_task_prompt
from ontopulse.cli.main import build_parser
from ontopulse.cli.main import main as cli_main
from ontopulse.cli.skills import SKILLS_CATALOG, install_skills
from ontopulse.core.auth import TASK as TASK_AUTH_RE
from ontopulse.core.knowledge_guidance import (
    PLAYBOOK_WRITING_GUIDE,
    WIKI_EVALUATION_GUIDE,
    WIKI_READER_GUIDE,
    WIKI_WRITING_GUIDE,
)
from ontopulse.main import app
from ontopulse.retrieval.playbooks import VALID_BINDING_ROLES, VALID_TARGET_KINDS


@pytest.mark.asyncio
async def test_stateless_l1_baseline_and_unified_l1_l2_proposal(tmp_path: Path) -> None:
    db_file = tmp_path / "ops.duckdb"
    con = duckdb.connect(str(db_file))
    con.execute("CREATE TABLE users (id VARCHAR PRIMARY KEY, name VARCHAR, password VARCHAR);")
    con.execute(
        "CREATE TABLE cases (id VARCHAR PRIMARY KEY, case_no VARCHAR, status VARCHAR, analyzer_id VARCHAR);"
    )
    con.execute("INSERT INTO users VALUES ('u1', 'Alice', 'secret');")
    con.execute("INSERT INTO cases VALUES ('c1', 'AML-01', 'OPEN', 'u1');")
    con.close()

    code_dir = tmp_path / "repo"
    code_dir.mkdir()
    (code_dir / "models.py").write_text(
        '''
from sqlalchemy import Column, ForeignKey, String
from sqlalchemy.orm import DeclarativeBase

class Base(DeclarativeBase):
    pass

class User(Base):
    __tablename__ = "users"
    id = Column(String, primary_key=True)
    name = Column(String)
    password = Column(String)

class Case(Base):
    __tablename__ = "cases"
    id = Column(String, primary_key=True)
    case_no = Column(String)
    status = Column(String)
    analyzer_id = Column(String, ForeignKey("users.id"))
''',
        encoding="utf-8",
    )

    slug = f"u-mine-{uuid.uuid4().hex[:8]}"
    # ASGITransport alone leaves the shared database pool on this test's event loop.
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        r_ns = await client.post("/api/v1/namespaces", json={"slug": slug, "name": "Unified Mine Test"})
        assert r_ns.status_code == 201

        s_db = (
            await client.post(
                f"/api/v1/namespaces/{slug}/sources",
                json={"name": "ops-db", "kind": "duckdb", "config": {"path": str(db_file)}},
            )
        ).json()
        s_code = (
            await client.post(
                f"/api/v1/namespaces/{slug}/sources",
                json={"name": "ops-repo", "kind": "codebase", "config": {"path": str(code_dir)}},
            )
        ).json()
        assert (await client.post(f"/api/v1/namespaces/{slug}/sources/{s_db['id']}/scan")).status_code == 200
        assert (await client.post(f"/api/v1/namespaces/{slug}/sources/{s_code['id']}/scan")).status_code == 200

        # Stage 1 (L1): stateless baseline extraction must NOT persist a Changeset
        r_base = await client.post(
            f"/api/v1/namespaces/{slug}/mining/baseline",
            json={"ontology_slug": "aml-domain", "ontology_name": "AML Domain"},
        )
        assert r_base.status_code == 200, r_base.text
        base = r_base.json()
        assert base["ok"] is True
        assert base["mining_stage"] == "l1_baseline"
        assert base["mining_mode"] == "agent_l1_l2"
        assert base["ontology_slug"] == "aml-domain"
        assert any(it["entity_kind"] == "class" and it["payload"]["name"] == "Case" for it in base["items"])
        assert any(it["entity_kind"] == "relation" for it in base["items"])
        assert base["l2_guidance"]["codebase_sources"]
        assert base["l2_guidance"]["wiki_writing"] == WIKI_WRITING_GUIDE
        assert base["l2_guidance"]["playbook_writing"] == PLAYBOOK_WRITING_GUIDE
        pages = [it["payload"] for it in base["items"] if it["entity_kind"] == "wiki"]
        assert pages
        for page in pages:
            assert "自动合成" not in page["summary"]
            assert "反向关联" not in page["content_markdown"]
            assert "secret" not in page["content_markdown"]

        # Confirm stateless: zero changesets persisted
        cs_list_before = (await client.get(f"/api/v1/namespaces/{slug}/changesets")).json()
        assert cs_list_before == []

        # Stage 2 + 3: Agent enriches L1 baseline items with an L2 business rule & submits ONE unified proposal
        unified_items = list(base["items"]) + [
            {
                "entity_kind": "rule",
                "operation": "upsert",
                "domain_tag": "compliance",
                "triage_bucket": "p1_core",
                "payload": {
                    "name": "aml_manual_flow_sod",
                    "rule_type": "business_constraint",
                    "description": "Manual flow requires analyzer_id != reviewer_id",
                    "expression": "Case.analyzer_id != Case.reviewer_id",
                },
                "rationale": "Extracted in L2 from CaseStateMachine review logic",
                "confidence": 0.94,
                "evidences": [{"type": "code_ast", "ref": "models.py:1", "summary": "Case SoD rule"}],
            }
        ]
        r_prop = await client.post(
            f"/api/v1/namespaces/{slug}/changesets/propose",
            json={
                "title": "Unified AML Ontology (L1+L2)",
                "ontology_slug": "aml-domain",
                "ontology_name": "AML Domain",
                "agent_name": "antigravity",
                "mining_mode": "agent_l1_l2",
                "summary": "L1 structural baseline enriched with L2 SoD rule",
                "items": unified_items,
            },
        )
        assert r_prop.status_code == 201, r_prop.text
        prop_res = r_prop.json()
        assert prop_res["mining_mode"] == "agent_l1_l2"

        # Compare provenance of built-in L1-only /mining/run fallback
        r_l1 = await client.post(
            f"/api/v1/namespaces/{slug}/mining/run",
            json={"ontology_slug": "aml-domain", "ontology_name": "AML Domain"},
        )
        assert r_l1.status_code == 200, r_l1.text
        l1_cs = r_l1.json()
        assert l1_cs["summary_json"]["mining_mode"] in ("structural_l1_only", "structural_l1_llm_polish")
        assert l1_cs["summary_json"]["agent_name"] == "builtin-structural-l1"

        cs_list_after = (await client.get(f"/api/v1/namespaces/{slug}/changesets")).json()
        modes = {c["id"]: c["summary_json"].get("mining_mode") for c in cs_list_after}
        assert modes[prop_res["changeset_id"]] == "agent_l1_l2"
        assert modes[l1_cs["id"]] in ("structural_l1_only", "structural_l1_llm_polish")


def test_task_token_allows_mining_baseline_and_probe() -> None:
    assert TASK_AUTH_RE.fullmatch("POST mining/baseline")
    assert TASK_AUTH_RE.fullmatch("GET mining/drift")
    assert TASK_AUTH_RE.fullmatch(f"POST sources/{uuid.uuid4()}/probe-capabilities")
    assert TASK_AUTH_RE.fullmatch(f"POST sources/{uuid.uuid4()}/probe")


def test_onto_mine_skill_enforces_l1_plus_l2_pipeline() -> None:
    mine_skill = SKILLS_CATALOG["onto-mine"]["content"]
    assert "ontopulse mine baseline --out baseline.json" in mine_skill
    assert 'mining_mode": "agent_l1_l2"' in mine_skill or '`mining_mode: "agent_l1_l2"`' in mine_skill
    assert "Stage 1 (L1)" in mine_skill
    assert "Stage 2 (L2)" in mine_skill


def test_knowledge_guidance_reaches_installed_skills_and_runtime_tasks(tmp_path: Path) -> None:
    install_skills(mode="build", dest_dir=tmp_path)
    mining = (tmp_path / "onto-mine" / "SKILL.md").read_text(encoding="utf-8")
    evaluation = (tmp_path / "onto-eval" / "SKILL.md").read_text(encoding="utf-8")
    assert WIKI_WRITING_GUIDE in mining
    assert '"title"' in mining
    assert all(f"`{value}`" in mining for value in VALID_BINDING_ROLES | VALID_TARGET_KINDS)
    assert PLAYBOOK_WRITING_GUIDE in mining
    assert WIKI_EVALUATION_GUIDE in evaluation
    assert WIKI_READER_GUIDE in evaluation
    assert WIKI_EVALUATION_GUIDE not in mining and WIKI_READER_GUIDE not in mining
    assert "counterexample" in WIKI_WRITING_GUIDE and "no minimum length" in WIKI_WRITING_GUIDE
    assert "handoff" in PLAYBOOK_WRITING_GUIDE and "synthesized" in PLAYBOOK_WRITING_GUIDE
    assert "ontopulse schema wiki <Target>" in evaluation
    assert "ontopulse playbook show <slug>" in evaluation
    assert mining in build_task_prompt({"task_type": "mine_ontology"})
    assert evaluation in build_task_prompt({"task_type": "eval_diagnose"})
    for skill in (mining, evaluation):
        assert "AdventureWorks" not in skill and "SIM-0524" not in skill


def test_blind_reader_instructions_are_separable_from_the_reviewer() -> None:
    # The standalone reader receives no retrieval shortcuts, grading key or repair commands.
    assert WIKI_READER_GUIDE.count("ontopulse ") == 1
    assert "ontopulse schema wiki <Target> --json" in WIKI_READER_GUIDE
    assert "checkpoint" in WIKI_READER_GUIDE
    assert "first answers unchanged" in WIKI_READER_GUIDE
    assert "Award 2" not in WIKI_READER_GUIDE
    assert "critical failure" in WIKI_EVALUATION_GUIDE
    assert "answer key" in WIKI_EVALUATION_GUIDE
    assert "only in the underlying sources" in WIKI_EVALUATION_GUIDE
    assert "which evidence and approval are still required" in WIKI_WRITING_GUIDE
    assert "General domain background" in WIKI_WRITING_GUIDE
    assert "Company-specific rules" in WIKI_WRITING_GUIDE
    assert "Derived observations" in WIKI_WRITING_GUIDE


def test_cli_help_mine_subcommands_and_unified_setup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    parser = build_parser()
    help_text = parser.format_help()
    assert "ontopulse setup" in help_text
    assert "ontopulse mine baseline --out baseline.json" in help_text
    assert "ontopulse daemon start" in help_text
    assert "onto-mine" in help_text

    # Verify `mine baseline` arg parsing
    ns, extra = parser.parse_known_args(
        ["mine", "baseline", "--ontology-slug", "aml", "--source-id", "s1", "--out", "base.json"]
    )
    assert ns.cmd == "mine"
    assert ns.mine_cmd == "baseline"
    assert ns.ontology_slug == "aml"
    assert ns.source_ids == ["s1"]
    assert ns.out == "base.json"
    assert extra == []

    # Verify unified `ontopulse setup` in non-interactive JSON mode writes config + MCP snippet + next_steps
    monkeypatch.setattr(cli_config, "CONFIG_ROOT", tmp_path / ".ontopulse")
    rc = cli_main(
        [
            "setup",
            "--url",
            "http://127.0.0.1:8000",
            "--workspace",
            "demo-ws",
            "--lang",
            "en",
            "--no-check",
            "--no-skills",
            "--non-interactive",
            "--json",
        ]
    )
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True
    assert out["workspace"] == "demo-ws"
    assert out["language"] == "en"
    assert out["mcp_config"]["mcpServers"]["onto-pulse"]["url"] == "http://127.0.0.1:8000/api/v1/mcp"
    assert any("ontopulse daemon start" in s for s in out["next_steps"])
    assert Path(out["config_path"]).exists()

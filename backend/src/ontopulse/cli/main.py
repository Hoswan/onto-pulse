"""ontopulse (alias: opulse) — Progressive-Disclosure CLI for Enterprise Ontology Consumption & User Agent Runtime."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import httpx

from ontopulse.cli.actions import add_commands, run_action
from ontopulse.cli.config import (
    CliProfile,
    api_request,
    compact_value,
    load_profile,
    project_fields,
    save_profile,
)
from ontopulse.cli.daemon import detect_local_agent_clis, run_daemon_loop
from ontopulse.cli.skills import install_skills, sync_installed_agent_skills


def _parse_dynamic_kv(unknown: list[str]) -> dict[str, Any]:
    """Parse arbitrary `--attr val` flags into a dict (supporting int/float/bool coercion)."""
    out: dict[str, Any] = {}
    i = 0
    while i < len(unknown):
        tok = unknown[i]
        if tok.startswith("--"):
            key_raw = tok[2:]
            if "=" in key_raw:
                k, raw_v = key_raw.split("=", 1)
                i += 1
            elif i + 1 < len(unknown) and not unknown[i + 1].startswith("--"):
                k, raw_v = key_raw, unknown[i + 1]
                i += 2
            else:
                k, raw_v = key_raw, "true"
                i += 1
            k = k.replace("-", "_")
            val: Any = raw_v
            if raw_v.lower() == "true":
                val = True
            elif raw_v.lower() == "false":
                val = False
            else:
                try:
                    val = int(raw_v)
                except ValueError:
                    try:
                        val = float(raw_v)
                    except ValueError:
                        val = raw_v
            out[k] = val
        else:
            i += 1
    return out


def _emit(
    data: Any, *, as_json: bool = False, compact: bool = False, fields: str | None = None
) -> None:
    payload = data
    if fields:
        f_list = [f.strip() for f in fields.split(",") if f.strip()]
        payload = project_fields(payload, f_list)
    if compact:
        payload = compact_value(payload)
    if as_json or compact:
        print(json.dumps(payload, ensure_ascii=False, indent=None if compact else 2, default=str))
    else:
        print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


def _require_workspace(prof: CliProfile) -> str:
    if not prof.workspace:
        raise SystemExit(
            "Error: No workspace selected. Run `ontopulse setup --url <url> --workspace <slug>` "
            "or pass `--workspace <slug>`."
        )
    return prof.workspace


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ontopulse",
        description=(
            "onto-pulse CLI — Protocol-transparent enterprise ontology interface.\n\n"
            "Quick Start (One-Stop Guided Setup):\n"
            "  ontopulse setup                        Interactive wizard: server, workspace, skills & MCP\n"
            "  ontopulse setup --url http://localhost:8000 --workspace <slug> --non-interactive\n"
            "  ontopulse daemon start                 Connect local Coding Agents (Claude/Codex/Antigravity)\n\n"
            "Unified Ontology Mining (L1 + L2 via `onto-mine` Skill):\n"
            "  1. Connect runtime (`ontopulse daemon start`) or run `onto-mine` in your Coding Agent\n"
            "  2. Stage 1 (L1): `ontopulse mine baseline --out baseline.json` (0-LLM structural baseline)\n"
            "  3. Stage 2 (L2): Agent reads codebase/docs/samples for state machines, rules, metrics, operators, wikis\n"
            "  4. Stage 3:      `ontopulse proposal submit --file proposal.json --dry-run` -> submit\n\n"
            "Consumer Commands (read-only & governed execution — zero storage leakage):\n"
            "  resolve   Fast-path intent resolution (governed metrics / recipes / matched Playbooks)\n"
            "  schema    Progressive schema disclosure (views | discover | show | operator | action | wiki)\n"
            "  playbook  Whole-document scenario Playbooks (list | search | show | distill)\n"
            "  query     Read-only queries (object | relation | operator | metric | ask)\n"
            "  exec      Governed write actions & feedback (plan | run | status | reconcile | feedback)\n\n"
            "Builder & Runtime Commands (for Claude Code / Codex / Antigravity / Cursor):\n"
            "  setup       Guided onboarding: server, workspace, credentials, Agent Skills & MCP snippet\n"
            "  daemon      Local Agent Runtime daemon (start | status | runtimes)\n"
            "  skill       Manually install/sync SKILL.md files (install --target ... --mode ...)\n"
            "  source      Inspect & probe data sources (list | scan | assets | sample | probe)\n"
            "  mine        L1 structural baseline, Wiki planning, drift check & runtime dispatch (baseline | wiki-plan | drift | dispatch)\n"
            "  proposal    Dry-run & submit unified proposals into Review Workbench (list | submit)\n"
            "  eval        Regression suite, Wiki comprehension & trace grading (scenarios | run | wiki-review | grade-trace | semantic-review | analytics)\n"
            "  experience  Manage reusable execution experiences (list | verify)"
        ),
        epilog=(
            "Examples:\n"
            "  ontopulse setup                                   # Guided first-time configuration\n"
            "  ontopulse daemon start                            # Connect local Agent Runtime to Studio\n"
            "  ontopulse mine baseline --out baseline.json       # L1 deterministic baseline for onto-mine\n"
            "  ontopulse resolve \"<question>\" --compact          # Ask a question in the active workspace\n"
            "  ontopulse schema discover --compact               # Discover published objects and metrics\n"
            "  ontopulse schema show <Object> --hops 1 --compact # Inspect the object and its relations\n"
            "  ontopulse query object <Object> --limit 10        # Query a published object\n\n"
            "Run `ontopulse <command> --help` for full options on any command."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--server-url", default=None, help="Override onto-pulse API base URL")
    parser.add_argument("--workspace", "-w", default=None, help="Override workspace slug")
    parser.add_argument("--profile", default="default", help="Named local config profile")
    parser.add_argument(
        "--json", dest="as_json", action="store_true", help="Output structured JSON"
    )
    parser.add_argument(
        "--compact", action="store_true", help="Compact JSON omitting empty fields (saves tokens)"
    )
    parser.add_argument("--fields", default=None, help="Comma-separated field projection")
    parser.add_argument(
        "--lang",
        default=None,
        choices=["zh", "en"],
        help="Preferred response language (sent via Accept-Language header; defaults to ONTOPULSE_LANG or zh)",
    )

    sub = parser.add_subparsers(dest="cmd", required=True)

    # --- 1. Fast-Path: resolve ---
    p_res = sub.add_parser(
        "resolve",
        help="Fast-path resolve: hit metrics/experiences or return a single-shot Context Pack",
    )
    p_res.add_argument("intent", help="Business question or task intent")
    p_res.add_argument(
        "--pack-only", action="store_true", help="Return Context Pack without executing fast-path"
    )

    # --- 2. L0/L1/L2: schema ---
    p_schema = sub.add_parser(
        "schema",
        help="Read-only business schema (views / discover / show / operator / action)",
    )
    sub_schema = p_schema.add_subparsers(dest="schema_cmd", required=True)
    sub_schema.add_parser("views", help="List semantic Views (subspaces for large ontologies)")
    p_disc = sub_schema.add_parser(
        "discover", help="L1 compact catalog of published objects, operators, metrics, and actions"
    )
    p_disc.add_argument("--domain", default=None, help="Filter by domain tag")
    p_disc.add_argument("--view", default=None, help="Filter by semantic View slug")
    p_show = sub_schema.add_parser(
        "show",
        help="L2 inspect one object (+ relations, operators, actions), operator, metric, or action",
    )
    p_show.add_argument("name", help="Object, operator, metric, or action name")
    p_show.add_argument(
        "--kind",
        default="auto",
        choices=["auto", "object", "operator", "action", "metric"],
        help="Explicit target kind",
    )
    p_show.add_argument("--hops", type=int, default=1, help="Relation depth (1-3)")
    p_sop = sub_schema.add_parser(
        "operator",
        help="L2 inspect full input contract & health of a read-only Query Operator",
    )
    p_sop.add_argument("operator_ref", help="Operator name or <Object>.<operator>")
    p_sact = sub_schema.add_parser(
        "action",
        help="L2 inspect full parameter schema, risk level, and guardrails of a write Action",
    )
    p_sact.add_argument("action_name", help="Action name")
    p_swiki = sub_schema.add_parser(
        "wiki",
        help="L2 read full untruncated Concept Wiki for an Object, Relation, Operator, Metric, or Action",
    )
    p_swiki.add_argument("target_ref", help="Object, Relation, <Object>.<operator>, Metric, or Action name")
    p_swiki.add_argument("--focus", help="Find relevant excerpts for one question and stop after one hop")
    p_swiki.add_argument("--evidence", action="store_true", help="Show exact source anchors and published rules")
    p_swiki.add_argument(
        "--kind",
        default="auto",
        choices=["auto", "object", "relation", "operator", "metric", "action"],
        help="Explicit target kind",
    )

    # --- 2b. Scenario Playbooks (whole-document procedural guides): playbook ---
    p_pb = sub.add_parser(
        "playbook",
        help="Whole-document scenario Playbooks: `playbook list`, `playbook search`, `playbook show`, `playbook distill`",
    )
    sub_pb = p_pb.add_subparsers(dest="playbook_cmd", required=True)
    p_pblist = sub_pb.add_parser("list", help="List published Playbook cards (compact)")
    p_pblist.add_argument("--view", default=None, help="Filter by semantic View slug")
    p_pblist.add_argument("--about", default=None, help="Filter by bound Object/Operator/Action name")
    p_pbsearch = sub_pb.add_parser(
        "search", help="Search whole-document Playbooks by symptom or business scenario"
    )
    p_pbsearch.add_argument("query", help="Scenario description or keywords")
    p_pbsearch.add_argument("--view", default=None, help="Optional semantic View filter")
    p_pbsearch.add_argument("--limit", type=int, default=5, help="Max Playbook cards")
    p_pbshow = sub_pb.add_parser("show", help="Read complete untruncated Playbook Markdown & steps")
    p_pbshow.add_argument("slug", help="Playbook slug")
    p_pbdist = sub_pb.add_parser(
        "distill",
        help="Living Graph: distill verified multi-step AgentTraces into reviewable Playbook proposals",
    )
    p_pbdist.add_argument("--ontology", default=None, help="Target ontology slug")
    p_pbdist.add_argument("--min-steps", type=int, default=2, help="Minimum tool calls per trace")

    # --- 3. L2 Read-Only Data Access: query (object / relation / operator / metric / ask) ---
    p_query = sub.add_parser(
        "query",
        help="Read-only data access: `query object`, `query relation`, `query operator`, `query metric`, `query ask`",
    )
    sub_query = p_query.add_subparsers(dest="query_cmd", required=True)

    p_qobj = sub_query.add_parser(
        "object",
        aliases=["instance"],
        help="Query a published business object: `query object <Object> --attr[:op] val`",
    )
    p_qobj.add_argument("class_name", help="Published business object name or alias")
    p_qobj.add_argument(
        "--describe",
        action="store_true",
        help="Show query contract, properties, executable relations, and bound operators without querying",
    )
    p_qobj.add_argument("--offset", type=int, default=0)
    p_qobj.add_argument("--cursor", help="Resume after next_cursor")
    p_qobj.add_argument(
        "--rollup", type=json.loads, help="JSON keys and sums for database aggregation"
    )
    p_qobj.add_argument("--limit", type=int, default=20, help="Maximum rows to return")

    p_qrel = sub_query.add_parser(
        "relation",
        help="Traverse instance-level relations: `query relation <Object> <Relation> --id <v1,v2>`",
    )
    p_qrel.add_argument("source_class", help="Starting business object name")
    p_qrel.add_argument("relation_name", help="Published relation name or alias")
    p_qrel.add_argument(
        "--id",
        dest="source_ids",
        default=None,
        help="Comma-separated source IDs",
    )
    p_qrel.add_argument(
        "--direction",
        default="auto",
        choices=["auto", "outgoing", "incoming"],
        help="Traversal direction",
    )
    p_qrel.add_argument(
        "--source-filter",
        action="append",
        default=[],
        help="Source filter `field[:op]=value` (repeatable)",
    )
    p_qrel.add_argument(
        "--target-filter",
        action="append",
        default=[],
        help="Target filter `field[:op]=value` (repeatable)",
    )
    p_qrel.add_argument("--limit", type=int, default=50, help="Maximum rows to return")

    p_qop = sub_query.add_parser(
        "operator",
        help="Invoke a read-only Query Operator (logs, code search, monitoring metrics): `query operator <Obj.op | op> --param val`",
    )
    p_qop.add_argument("operator_ref", help="Qualified `<Object>.<operator>` or operator name/alias")
    p_qop.add_argument(
        "--describe",
        action="store_true",
        help="Show operator input schema, query contract, and example command without executing",
    )
    p_qop.add_argument("--offset", type=int, default=0)
    p_qop.add_argument("--limit", type=int, default=50, help="Maximum rows to return")

    p_qmet = sub_query.add_parser(
        "metric",
        help="Execute a published first-class GovernedMetric directly: `query metric <MetricName>`",
    )
    p_qmet.add_argument("metric_name", help="Governed metric name or synonym")
    p_qmet.add_argument("--trace", action="store_true", help="Include execution details")

    p_qask = sub_query.add_parser(
        "ask",
        help='Natural-language read query fallback: `query ask "<question>"`',
    )
    p_qask.add_argument("question", help="Natural-language question")
    p_qask.add_argument(
        "--trace", action="store_true", help="Include step-by-step execution trace"
    )

    add_commands(sub)
    # --- 4. L3 Controlled Write Actions & Feedback: exec ---
    p_exec = sub.add_parser(
        "exec",
        help="Controlled write actions: `exec plan`, `exec run`, `exec status`, `exec reconcile`, `exec feedback`",
    )
    sub_exec = p_exec.add_subparsers(dest="exec_cmd", required=True)

    p_eplan = sub_exec.add_parser(
        "plan",
        help="Dry-run preview & guardrail check without creating a write request",
    )
    p_eplan.add_argument("action", help="Published action name")
    p_eplan.add_argument("--decision-token", help="Decision token (pass - to read from stdin)")
    p_eplan.add_argument("--dry-run", action="store_true", help="Compatibility flag (always dry-run)")
    p_eplan.add_argument("--note", default="", help="Optional rationale note")

    p_erun_act = sub_exec.add_parser(
        "run",
        help="Submit or execute a governed write action (0-risk runs immediately; 1/2-risk enters approval)",
    )
    p_erun_act.add_argument("action", help="Published action name")
    p_erun_act.add_argument("--decision-token", help="Decision token (pass - to read from stdin)")
    p_erun_act.add_argument("--submit", action="store_true", help="Explicitly submit formal request")
    p_erun_act.add_argument(
        "--resume",
        "--wait",
        dest="resume",
        action="store_true",
        help="Authorize worker to execute automatically once approved",
    )
    p_erun_act.add_argument("--request-id", help="Execute an already-approved request ID")
    p_erun_act.add_argument("--note", default="", help="Request rationale")

    p_estat = sub_exec.add_parser("status", help="Inspect approval & execution status of a request")
    p_estat.add_argument("request_id", help="Action request ID")

    p_erec = sub_exec.add_parser(
        "reconcile",
        help="Reconcile an uncertain external execution outcome (independent reviewer)",
    )
    p_erec.add_argument("request_id", help="Action request ID")
    p_erec.add_argument("--outcome", choices=["confirmed", "not_sent"], required=False, default=None)
    p_erec.add_argument("--receipt", default="", help="External receipt/reference ID")
    p_erec.add_argument("--note", default="", help="Reconciliation rationale")

    p_efb = sub_exec.add_parser("feedback", help="Record an experience signal or correction")
    p_efb.add_argument("--question", required=True, help="Question text")
    p_efb.add_argument(
        "--signal", default="positive", help="Signal: positive|correction|negative"
    )
    p_efb.add_argument("--note", default="", help="Takeaway or correction note")

    # --- 5. Builder: source ---
    p_src = sub.add_parser(
        "source", help="[Builder] Inspect & scan connected physical data sources"
    )
    sub_src = p_src.add_subparsers(dest="src_cmd", required=True)
    sub_src.add_parser("list", help="List data sources")
    p_sscan = sub_src.add_parser("scan", help="Run incremental source scan")
    p_sscan.add_argument("source_id")
    p_sassets = sub_src.add_parser("assets", help="List discovered physical assets")
    p_sassets.add_argument("source_id")
    p_sassets.add_argument("--kind", default=None)
    p_ssample = sub_src.add_parser("sample", help="Run read-only probe/sample on a source")
    p_ssample.add_argument("source_id")
    p_ssample.add_argument("probe_action", help="Tables: sample_rows / distinct_values, documents: search_text --query TEXT, code: grep --query TEXT, API: call_get")
    p_sprobe = sub_src.add_parser(
        "probe",
        aliases=["probe-capabilities"],
        help="Automatically probe real field x operator, relation, and query operator capabilities",
    )
    p_sprobe.add_argument("source_id")
    p_sprobe.add_argument("--class-name", default=None, help="Limit probe to one published class")

    # --- 5b. Builder: mine (Unified L1+L2 workflow entrypoints) ---
    p_mine = sub.add_parser(
        "mine",
        help="[Builder] Structural baseline, Wiki planning, drift check or runtime dispatch",
    )
    sub_mine = p_mine.add_subparsers(dest="mine_cmd", required=True)
    plan = sub_mine.add_parser("wiki-plan", help="Rank object articles and check coverage offline")
    plan.add_argument("--file", required=True, help="L1 baseline or unified proposal JSON")
    plan.add_argument("--target", help="Object name or display name")
    plan.add_argument("--check", action="store_true", help="Exit 1 for coverage gaps")
    p_mbase = sub_mine.add_parser(
        "baseline",
        help="Stage 1 (L1): extract 0-LLM deterministic structural baseline JSON for `onto-mine` L2 enrichment",
    )
    p_mbase.add_argument(
        "--ontology-slug",
        default="enterprise-domain",
        help="Target domain ontology slug (defaults to existing domain ontology if present)",
    )
    p_mbase.add_argument(
        "--ontology-name",
        default="Enterprise Domain Ontology",
        help="Target ontology display name when creating a new domain",
    )
    p_mbase.add_argument(
        "--source-id",
        action="append",
        dest="source_ids",
        default=None,
        help="Limit L1 extraction to specific DataSource UUID(s) (repeatable)",
    )
    p_mbase.add_argument("--prompt", default="", help="Optional mining focus hint")
    p_mbase.add_argument(
        "--out",
        default=None,
        help="Write full baseline JSON to file and print compact summary (recommended for Agents)",
    )
    sub_mine.add_parser("drift", help="Check upstream schema/code/document drift in the workspace")
    p_mdisp = sub_mine.add_parser(
        "dispatch",
        help="Queue a unified L1+L2 `onto-mine` task for an online local Agent Runtime",
    )
    p_mdisp.add_argument("--runtime-id", default=None, help="Target registered AgentRuntime UUID")
    p_mdisp.add_argument(
        "--ontology-slug", default="enterprise-domain", help="Target domain ontology slug"
    )
    p_mdisp.add_argument(
        "--source-id",
        action="append",
        dest="source_ids",
        default=None,
        help="Scope mining task to specific DataSource UUID(s) (repeatable)",
    )
    p_mdisp.add_argument("--goal", default="", help="Optional business mining objective")

    # --- 6. Builder: proposal ---
    p_prop = sub.add_parser(
        "proposal", help="[Builder] List or submit ontology/metric proposals into Review Workbench"
    )
    sub_prop = p_prop.add_subparsers(dest="prop_cmd", required=True)
    sub_prop.add_parser("list", help="List changesets")
    p_psub = sub_prop.add_parser("submit", help="Submit a proposal JSON file into Review Workbench")
    p_psub.add_argument("--file", required=True, help="Path to proposal JSON file")
    p_psub.add_argument(
        "--dry-run", action="store_true", help="Validate proposal without creating a changeset"
    )

    # --- 7. Builder: eval ---
    p_eval = sub.add_parser(
        "eval", help="[Builder] Manage eval datasets (scenarios/import/export/add), run regression eval, or grade traces"
    )
    sub_eval = p_eval.add_subparsers(dest="eval_cmd", required=True)
    review = sub_eval.add_parser("wiki-review", help="Audit primary and linked reading scores from saved CLI outputs")
    review.add_argument("--rubric", type=Path, required=True, help="Frozen target, questions and key")
    review.add_argument("--file", type=Path, required=True, help="Reviewer grades and paths to CLI snapshots")
    review.add_argument("--previous", type=Path, help="Earlier review manifest for the same rubric")
    review.add_argument("--tokenizer", choices=["o200k_base", "cl100k_base"], help="Optional tiktoken encoding")
    p_esc = sub_eval.add_parser("scenarios", help="List evaluation dataset scenarios")
    p_esc.add_argument("--suite", default=None, help="Filter by dataset suite name")
    p_esc.add_argument("--all", dest="include_inactive", action="store_true", help="Include disabled scenarios")

    p_eadd = sub_eval.add_parser("add", help="Add a single evaluation case to a dataset")
    p_eadd.add_argument("--question", required=True, help="Business question or investigation prompt")
    p_eadd.add_argument("--expected", default="", help="Expected keyword or value (optional; blank asserts non-empty)")
    p_eadd.add_argument("--suite", default="default", help="Target dataset suite name")
    p_eadd.add_argument("--name", default="", help="Optional unique scenario ID (auto-generated if omitted)")
    p_eadd.add_argument(
        "--kind",
        choices=["qa_assertion", "release_gate", "trace_rubric"],
        default="qa_assertion",
        help="Evaluation case type",
    )
    p_eadd.add_argument("--tier", default=None, help="Optional expected execution route")
    p_eadd.add_argument("--tags", default="", help="Comma-separated tags")

    p_eimp = sub_eval.add_parser("import", help="Batch import an evaluation dataset from CSV, JSONL, or JSON")
    p_eimp.add_argument("--file", required=True, help="Path to .csv, .jsonl, or .json dataset file")
    p_eimp.add_argument("--suite", default="default", help="Default suite name for rows without a suite column")
    p_eimp.add_argument("--overwrite", action="store_true", help="Overwrite existing scenarios with the same name")

    p_eexp = sub_eval.add_parser("export", help="Export evaluation dataset scenarios as JSONL, JSON, or CSV")
    p_eexp.add_argument("--suite", default=None, help="Filter by dataset suite name")
    p_eexp.add_argument("--format", choices=["jsonl", "json", "csv"], default="jsonl", help="Export format")
    p_eexp.add_argument("--out", default=None, help="Write export output to file path instead of stdout")

    p_erun = sub_eval.add_parser("run", help="Run regression evaluation suite")
    p_erun.add_argument("--suite", default=None, help="Run only scenarios belonging to this dataset suite")
    p_erun.add_argument("--changeset-id", help="Evaluate the proposed version in isolation")
    p_erun.add_argument("--failed-only", action="store_true", help="Only print failed scenarios")
    p_egrade = sub_eval.add_parser(
        "grade-trace", help="Grade a multi-turn Agent investigation trace against a rubric JSON file"
    )
    p_egrade.add_argument("--file", required=True, help="Path to trace & rubric JSON file")
    p_egrade.add_argument(
        "--llm-judge",
        action="store_true",
        help="Layer an independent LLM semantic judge on top of deterministic rubric checks",
    )
    sub_eval.add_parser(
        "semantic-review", help="Run semantic readability & View consistency audit"
    )
    sub_eval.add_parser(
        "analytics", help="Inspect workspace ontology coverage, trace telemetry, and resilience limits"
    )

    # --- 8. Builder: experience & workspace GitOps ---
    p_exp = sub.add_parser(
        "experience", help="[Builder] Manage reusable multi-protocol execution experiences"
    )
    sub_exp = p_exp.add_subparsers(dest="exp_cmd", required=True)
    sub_exp.add_parser("list", help="List experiences")
    p_ever = sub_exp.add_parser("verify", help="Mark an experience as verified")
    p_ever.add_argument("recipe_id")

    p_ws = sub.add_parser(
        "workspace", help="[Ops] Export or import portable workspace bundles for Dev->Staging->Prod promotion"
    )
    sub_ws = p_ws.add_subparsers(dest="ws_cmd", required=True)
    p_wexp = sub_ws.add_parser("export", help="Export full workspace bundle to JSON")
    p_wexp.add_argument("--out", default=None, help="Write JSON bundle to file path instead of stdout")
    p_wimp = sub_ws.add_parser("import", help="Import a workspace bundle JSON into the active workspace")
    p_wimp.add_argument("--file", required=True, help="Path to exported workspace bundle JSON")
    p_wimp.add_argument("--overwrite", action="store_true", help="Overwrite existing views/eval scenarios")

    # --- 9. Ops: setup / skill / daemon ---
    p_setup = sub.add_parser(
        "setup",
        help="Guided one-stop setup: server URL, workspace, credentials, Agent Skills (onto-consume/mine/eval), MCP config & daemon readiness",
    )
    p_setup.add_argument("--url", default=None, help="onto-pulse API server URL (default: http://localhost:8000)")
    p_setup.add_argument(
        "--workspace",
        dest="setup_workspace",
        default=None,
        help="Default workspace slug (prompted interactively if omitted in a TTY)",
    )
    p_setup.add_argument("--key", default=None, help="Optional X-Grant-Key / workspace token")
    p_setup.add_argument(
        "--key-stdin",
        action="store_true",
        help="Read workspace key from stdin (keeps shell history clean)",
    )
    p_setup.add_argument(
        "--skills-target",
        default="auto",
        choices=["auto", "all", "claude", "codex", "cursor", "antigravity", "opencode", "none"],
        help="Which local coding agent(s) to sync SKILL.md files into (default: auto-detect installed agents)",
    )
    p_setup.add_argument(
        "--skills-mode",
        default="all",
        choices=["all", "consume", "build"],
        help="Which skill bundle to install (default: all = onto-consume + onto-mine + onto-eval)",
    )
    p_setup.add_argument(
        "--no-skills",
        action="store_true",
        help="Skip syncing SKILL.md files (alias for --skills-target none)",
    )
    p_setup.add_argument(
        "--no-check",
        action="store_true",
        help="Skip live server health & workspace reachability check",
    )
    p_setup.add_argument(
        "--start-daemon",
        action="store_true",
        help="Start `ontopulse daemon start` immediately after setup completes",
    )
    p_setup.add_argument(
        "-y",
        "--yes",
        "--non-interactive",
        dest="non_interactive",
        action="store_true",
        help="Run without interactive prompts (ideal for scripts/CI)",
    )

    p_skill = sub.add_parser(
        "skill", help="Install portable SKILL.md files into local coding agents"
    )
    sub_skill = p_skill.add_subparsers(dest="skill_cmd", required=True)
    p_sinst = sub_skill.add_parser("install", help="Install onto-pulse skills")
    p_sinst.add_argument(
        "--target",
        default="claude",
        choices=["claude", "codex", "cursor", "antigravity", "opencode", "all"],
    )
    p_sinst.add_argument("--mode", default="all", choices=["consume", "build", "all"])

    p_daemon = sub.add_parser("daemon", help="Manage local Agent Runtime daemon")
    sub_daemon = p_daemon.add_subparsers(dest="daemon_cmd", required=True)
    p_dstart = sub_daemon.add_parser(
        "start", help="Detect local agent CLIs, register runtimes, and claim tasks"
    )
    p_dstart.add_argument("--once", action="store_true", help="Run a single poll pass and exit")
    p_dstart.add_argument("--poll-interval", type=float, default=3.0)
    sub_daemon.add_parser("status", help="Show detected local coding agent CLIs")
    sub_daemon.add_parser("runtimes", help="List registered runtimes in the active workspace")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    raw = list(sys.argv[1:] if argv is None else argv)
    # Separate global options before argparse consumes a filter value as the optional metric name.
    global_args = []
    rest = []
    while raw:
        token = raw.pop(0)
        name = token.split("=", 1)[0]
        if name in {"--compact", "--json", "--fields", "--lang", "--server-url", "--profile"}:
            global_args.append(token)
            if name in {"--fields", "--lang", "--server-url", "--profile"} and "=" not in token and raw:
                global_args.append(raw.pop(0))
        elif (
            token.startswith("--")
            and "=" not in token
            and raw
            and not raw[0].startswith("-")
            and name
            not in {
                "--dry-run",
                "--submit",
                "--resume",
                "--wait",
                "--once",
                "--trace",
                "--pack-only",
                "--key-stdin",
                "--no-skills",
                "--no-check",
                "--start-daemon",
                "--non-interactive",
                "--yes",
                "-y",
                "--llm-judge",
                "--failed-only",
                "--check",
                "--evidence",
                "--describe",
            }
        ):
            rest.append(token + "=" + raw.pop(0))
        else:
            rest.append(token)

    # Compatibility shim: allow shorthand `query <Object> ...` -> `query object <Object> ...`
    # and legacy `exec <Action> --dry-run|--submit` -> `exec plan|run <Action> ...`
    cmd_idx = next((i for i, t in enumerate(rest) if not t.startswith("-")), None)
    if cmd_idx is not None:
        top_cmd = rest[cmd_idx]
        next_idx = next((i for i in range(cmd_idx + 1, len(rest)) if not rest[i].startswith("-")), None)
        if (
            top_cmd == "query"
            and next_idx is not None
            and rest[next_idx] not in {"object", "instance", "relation", "operator", "metric", "ask"}
        ):
            rest.insert(cmd_idx + 1, "object")
        elif (
            top_cmd == "exec"
            and next_idx is not None
            and rest[next_idx] not in {"plan", "run", "status", "reconcile", "feedback"}
        ):
            is_dry = any(t == "--dry-run" for t in rest[cmd_idx + 1 :])
            rest.insert(cmd_idx + 1, "plan" if is_dry else "run")

    args, unknown = parser.parse_known_args(global_args + rest)
    extra_kv = _parse_dynamic_kv(unknown)

    def _parse_kv_pairs(pairs: list[str]) -> dict[str, Any]:
        parsed: dict[str, Any] = {}
        for item in pairs:
            if "=" not in item:
                continue
            k, raw_v = item.split("=", 1)
            k = k.strip().replace("-", "_")
            if not k:
                continue
            val: Any = raw_v
            if raw_v.lower() == "true":
                val = True
            elif raw_v.lower() == "false":
                val = False
            else:
                try:
                    val = int(raw_v)
                except ValueError:
                    try:
                        val = float(raw_v)
                    except ValueError:
                        val = raw_v
            parsed[k] = val
        return parsed

    if args.cmd == "setup":
        return _handle_guided_setup(args)

    if args.cmd == "eval" and args.eval_cmd == "wiki-review":
        from ontopulse.cli.wiki_review import review_wiki

        try:
            result = review_wiki(args.rubric, args.file, args.previous, args.tokenizer)
        except (OSError, KeyError, ValueError, TypeError, AttributeError) as exc:
            parser.error(f"wiki-review: {exc}")
        _emit(result, as_json=args.as_json, compact=args.compact, fields=args.fields)
        return 0

    if args.cmd == "mine" and args.mine_cmd == "wiki-plan":
        from ontopulse.core.wiki_plan import wiki_plan

        try:
            document = json.loads(Path(args.file).expanduser().read_text(encoding="utf-8"))
            result = wiki_plan(document["items"], args.target)
        except (OSError, KeyError, ValueError, TypeError, AttributeError) as exc:
            parser.error(f"wiki-plan: {exc}")
        _emit(result, as_json=args.as_json, compact=args.compact, fields=args.fields)
        return 1 if args.check and not result["ok"] else 0

    if args.cmd == "skill" and args.skill_cmd == "install":
        files = install_skills(target=args.target, mode=args.mode)
        _emit(
            {"ok": True, "target": args.target, "mode": args.mode, "installed": files},
            as_json=args.as_json,
            compact=args.compact,
        )
        return 0

    prof = load_profile(
        profile=args.profile,
        server_url=args.server_url,
        workspace=args.workspace,
        language=args.lang,
    )

    if args.cmd == "daemon":
        if args.daemon_cmd == "status":
            clis = detect_local_agent_clis()
            _emit(
                {
                    "detected_clis": [
                        {
                            "provider": c.provider,
                            "command": c.command,
                            "path": c.executable_path,
                            "version": c.version,
                        }
                        for c in clis
                    ]
                },
                as_json=args.as_json,
                compact=args.compact,
            )
            return 0
        ws = _require_workspace(prof)
        if args.daemon_cmd == "runtimes":
            res = api_request(prof, "GET", f"/namespaces/{ws}/runtimes")
            _emit(res, as_json=args.as_json, compact=args.compact, fields=args.fields)
            return 0
        if args.daemon_cmd == "start":
            run_daemon_loop(prof, poll_interval=args.poll_interval, once=args.once)
            return 0

    ws = _require_workspace(prof)

    if args.cmd == "resolve":
        res = api_request(
            prof,
            "POST",
            f"/namespaces/{ws}/resolve",
            json_body={
                "intent": args.intent,
                "execute_if_fast": not args.pack_only,
                "params": extra_kv,
            },
        )
        _emit(res, as_json=args.as_json, compact=args.compact, fields=args.fields)
        return 1 if res.get("incomplete") or res.get("ok") is False else 0

    if args.cmd == "schema":
        if args.schema_cmd == "views":
            res = api_request(prof, "GET", f"/namespaces/{ws}/schema/views")
            _emit(res, as_json=args.as_json, compact=args.compact, fields=args.fields)
            return 0
        if args.schema_cmd == "discover":
            discover_params: dict[str, str] = {}
            if args.domain:
                discover_params["domain"] = args.domain
            if args.view:
                discover_params["view"] = args.view
            res = api_request(
                prof, "GET", f"/namespaces/{ws}/schema/discover", params=discover_params or None
            )
            _emit(res, as_json=args.as_json, compact=args.compact, fields=args.fields)
            return 0
        if args.schema_cmd == "show":
            res = api_request(
                prof,
                "GET",
                f"/namespaces/{ws}/schema/show/{args.name}",
                params={"hops": args.hops, "kind": args.kind},
            )
            _emit(res, as_json=args.as_json, compact=args.compact, fields=args.fields)
            return 0
        if args.schema_cmd == "operator":
            res = api_request(prof, "GET", f"/namespaces/{ws}/schema/operator/{args.operator_ref}")
            _emit(res, as_json=args.as_json, compact=args.compact, fields=args.fields)
            return 0 if res.get("found", True) else 1
        if args.schema_cmd == "action":
            res = api_request(prof, "GET", f"/namespaces/{ws}/schema/action/{args.action_name}")
            _emit(res, as_json=args.as_json, compact=args.compact, fields=args.fields)
            return 0 if res.get("found", True) else 1
        if args.schema_cmd == "wiki":
            wiki_params: dict[str, Any] = {"kind": args.kind}
            if args.focus is not None:
                if not args.focus.strip():
                    parser.error("--focus requires a question")
                wiki_params["focus"] = args.focus
            if args.evidence:
                wiki_params["evidence"] = True
            res = api_request(
                prof,
                "GET",
                f"/namespaces/{ws}/schema/wiki/{args.target_ref}",
                params=wiki_params,
            )
            if res.get("found") and (
                (args.focus and "matched" not in res) or (args.evidence and "evidence" not in res)
            ):
                parser.error("The server does not support the requested Wiki reading mode")
            structured = args.as_json or args.compact or args.fields or args.evidence or args.focus
            article = res.get("primary_wiki")
            if not structured and article:
                if article.get("is_stale"):
                    print(f'> ⚠ {article.get("stale_reason") or "Stale Wiki"}\n')
                print(article["content_markdown"])
            else:
                _emit(res, as_json=args.as_json, compact=args.compact, fields=args.fields)
            return 0 if res.get("found") and res.get("matched", True) else 1

    if args.cmd == "playbook":
        if args.playbook_cmd == "list":
            pb_params: dict[str, Any] = {}
            if args.view:
                pb_params["view"] = args.view
            if args.about:
                pb_params["about"] = args.about
            res = api_request(prof, "GET", f"/namespaces/{ws}/playbooks", params=pb_params or None)
            _emit(res, as_json=args.as_json, compact=args.compact, fields=args.fields)
            return 0
        if args.playbook_cmd == "search":
            res = api_request(
                prof,
                "POST",
                f"/namespaces/{ws}/playbooks/search",
                json_body={"query": args.query, "view": args.view, "limit": args.limit},
            )
            _emit(res, as_json=args.as_json, compact=args.compact, fields=args.fields)
            return 0
        if args.playbook_cmd == "show":
            res = api_request(prof, "GET", f"/namespaces/{ws}/playbooks/{args.slug}")
            _emit(res, as_json=args.as_json, compact=args.compact, fields=args.fields)
            return 0 if res.get("found", True) else 1
        if args.playbook_cmd == "distill":
            res = api_request(
                prof,
                "POST",
                f"/namespaces/{ws}/playbooks/distill",
                json_body={"ontology_slug": args.ontology, "min_steps": args.min_steps},
            )
            _emit(res, as_json=args.as_json, compact=args.compact, fields=args.fields)
            return 0

    if args.cmd == "query":
        if args.query_cmd == "relation":
            src_ids: list[Any] | None = None
            if args.source_ids:
                src_ids = []
                for part in args.source_ids.split(","):
                    part = part.strip()
                    if not part:
                        continue
                    try:
                        src_ids.append(int(part))
                    except ValueError:
                        src_ids.append(part)
            f_list = [f.strip() for f in args.fields.split(",") if f.strip()] if args.fields else None
            src_filters = _parse_kv_pairs(args.source_filter)
            tgt_filters = _parse_kv_pairs(args.target_filter)
            if extra_kv:
                tgt_filters.update(extra_kv)
            res = api_request(
                prof,
                "POST",
                f"/namespaces/{ws}/query/relation",
                json_body={
                    "source_class": args.source_class,
                    "relation_name": args.relation_name,
                    "source_ids": src_ids,
                    "source_filters": src_filters or None,
                    "direction": args.direction,
                    "target_filters": tgt_filters or None,
                    "target_fields": f_list,
                    "limit": args.limit,
                },
            )
            _emit(res, as_json=args.as_json, compact=args.compact)
            return 0 if res.get("ok") else 1

        if args.query_cmd == "operator":
            if args.describe:
                res = api_request(
                    prof, "GET", f"/namespaces/{ws}/schema/operator/{args.operator_ref}"
                )
                _emit(res, as_json=args.as_json, compact=args.compact, fields=args.fields)
                return 0 if res.get("found", True) else 1
            f_list = [f.strip() for f in args.fields.split(",") if f.strip()] if args.fields else None
            res = api_request(
                prof,
                "POST",
                f"/namespaces/{ws}/query/operator",
                json_body={
                    "operator": args.operator_ref,
                    "params": extra_kv,
                    "fields": f_list,
                    "offset": args.offset,
                    "limit": args.limit,
                },
            )
            _emit(res, as_json=args.as_json, compact=args.compact)
            return 0 if res.get("ok") else 1

        if args.query_cmd == "metric":
            res = api_request(
                prof,
                "POST",
                f"/namespaces/{ws}/query/metric",
                json_body={"metric": args.metric_name, "params": extra_kv},
            )
            _emit(res, as_json=args.as_json, compact=args.compact, fields=args.fields)
            return 0 if res.get("ok") else 1

        if args.query_cmd == "ask":
            res = api_request(
                prof,
                "POST",
                f"/namespaces/{ws}/retrieve/ask",
                json_body={"question": args.question, "params": extra_kv},
            )
            if not args.trace:
                res = {
                    k: v
                    for k, v in res.items()
                    if k
                    in (
                        "answer",
                        "data",
                        "details",
                        "evidence",
                        "scope",
                        "resolution",
                        "outcome",
                        "tier",
                        "choices",
                        "ontology_version",
                        "recipe",
                        "citations",
                        "latency_ms",
                        "ok",
                        "incomplete",
                        "actions",
                    )
                }
            _emit(res, as_json=args.as_json, compact=args.compact, fields=args.fields)
            return 1 if res.get("incomplete") or res.get("ok") is False else 0

        if args.query_cmd in ("object", "instance"):
            if args.describe:
                spec = api_request(
                    prof,
                    "GET",
                    f"/namespaces/{ws}/schema/show/{args.class_name}",
                    params={"hops": 1},
                )
                qc = spec.get("query_contract") or {}
                req_flags = " ".join(f"--{r} <val>" for r in (qc.get("required_inputs") or []))
                if not req_flags and (qc.get("required_input_groups") or []):
                    first_grp = qc["required_input_groups"][0]
                    if isinstance(first_grp, dict) and first_grp.get("fields"):
                        req_flags = f"--{first_grp['fields'][0]} <val>"
                describe_out = {
                    "object": spec.get("name", args.class_name),
                    "identifier_field": spec.get("identifier_field", ""),
                    "description": spec.get("description", ""),
                    "query_contract": qc,
                    "supported_operators": [
                        "eq",
                        "ne",
                        "in",
                        "contains",
                        "starts_with",
                        "like",
                        "gt",
                        "gte",
                        "lt",
                        "lte",
                        "is_null",
                    ],
                    "properties": [
                        {
                            "name": p.get("name"),
                            "type": p.get("type"),
                            "required": p.get("required", False),
                            "description": p.get("description", ""),
                        }
                        for p in (spec.get("properties") or [])
                    ],
                    "executable_relations": [
                        r for r in (spec.get("relations") or []) if r.get("executable")
                    ],
                    "query_operators": spec.get("operators") or [],
                    "actions": spec.get("actions") or [],
                    "example_command": f"ontopulse query object {spec.get('name', args.class_name)} {req_flags} --limit 20 --compact".strip(),
                }
                _emit(describe_out, as_json=args.as_json, compact=args.compact, fields=args.fields)
                return 0
            if isinstance(extra_kv.get("id"), str) and "," in extra_kv["id"]:
                extra_kv["id"] = [p.strip() for p in extra_kv["id"].split(",") if p.strip()]
            f_list = [f.strip() for f in args.fields.split(",") if f.strip()] if args.fields else None
            res = api_request(
                prof,
                "POST",
                f"/namespaces/{ws}/query/object",
                json_body={
                    "class_name": args.class_name,
                    "filters": extra_kv,
                    "fields": f_list,
                    "offset": args.offset,
                    "cursor": args.cursor,
                    "rollup": args.rollup,
                    "limit": args.limit,
                },
            )
            _emit(res, as_json=args.as_json, compact=args.compact)
            return 0 if res.get("ok") else 1

    if args.cmd == "action":
        if unknown:
            parser.error("Unknown action argument")
        payload = run_action(prof, ws, args)
        _emit(payload, as_json=args.as_json, compact=args.compact, fields=args.fields)
        return int(isinstance(payload, dict) and payload.get("ok") is False)

    if args.cmd == "exec":
        if args.exec_cmd == "feedback":
            res = api_request(
                prof,
                "POST",
                f"/namespaces/{ws}/traces",
                json_body={
                    "question": args.question,
                    "feedback_signal": args.signal,
                    "correction_note": args.note,
                    "agent_name": "ontopulse-cli",
                },
            )
            _emit(res, as_json=args.as_json, compact=args.compact)
            return 0
        if args.exec_cmd == "status":
            res = api_request(prof, "GET", f"/namespaces/{ws}/action-requests/{args.request_id}")
            _emit(res, as_json=args.as_json, compact=args.compact, fields=args.fields)
            return 0
        if args.exec_cmd == "reconcile":
            rec_body: dict[str, Any] = {"note": args.note}
            if args.outcome:
                rec_body["outcome"] = args.outcome
            if args.receipt:
                rec_body["receipt"] = args.receipt
            res = api_request(
                prof,
                "POST",
                f"/namespaces/{ws}/action-requests/{args.request_id}/reconcile",
                json_body=rec_body,
            )
            _emit(res, as_json=args.as_json, compact=args.compact)
            return 0 if res.get("ok", True) else 1
        if args.exec_cmd == "plan":
            res = api_request(
                prof,
                "POST",
                f"/namespaces/{ws}/exec/action",
                json_body={
                    "action_name": args.action,
                    "params": extra_kv,
                    "dry_run": True,
                    "submit": False,
                    "resume": False,
                    "note": args.note,
                    "request_id": None,
                    "decision_token": sys.stdin.read().strip()
                    if args.decision_token == "-"
                    else args.decision_token,
                },
            )
            _emit(res, as_json=args.as_json, compact=args.compact)
            return 0 if res.get("ok") else 1
        if args.exec_cmd == "run":
            should_submit = bool(args.submit or not args.request_id)
            res = api_request(
                prof,
                "POST",
                f"/namespaces/{ws}/exec/action",
                json_body={
                    "action_name": args.action,
                    "params": extra_kv,
                    "dry_run": False,
                    "submit": should_submit,
                    "resume": args.resume,
                    "note": args.note,
                    "request_id": args.request_id,
                    "decision_token": sys.stdin.read().strip()
                    if args.decision_token == "-"
                    else args.decision_token,
                },
            )
            _emit(res, as_json=args.as_json, compact=args.compact)
            return 0 if res.get("ok") else 1

    if args.cmd == "source":
        if args.src_cmd == "list":
            res = api_request(prof, "GET", f"/namespaces/{ws}/sources")
        elif args.src_cmd == "scan":
            res = api_request(prof, "POST", f"/namespaces/{ws}/sources/{args.source_id}/scan")
        elif args.src_cmd == "assets":
            params = {"kind": args.kind} if args.kind else None
            res = api_request(
                prof, "GET", f"/namespaces/{ws}/sources/{args.source_id}/assets", params=params
            )
        elif args.src_cmd in ("probe", "probe-capabilities"):
            res = api_request(
                prof,
                "POST",
                f"/namespaces/{ws}/sources/{args.source_id}/probe-capabilities",
                json_body={"class_name": args.class_name, "persist": True},
            )
        else:
            res = api_request(
                prof,
                "POST",
                f"/namespaces/{ws}/sources/{args.source_id}/probe",
                json_body={"action": args.probe_action, "params": extra_kv},
            )
        _emit(res, as_json=args.as_json, compact=args.compact, fields=args.fields)
        return 0

    if args.cmd == "mine":
        if args.mine_cmd == "drift":
            res = api_request(prof, "GET", f"/namespaces/{ws}/mining/drift")
            _emit(res, as_json=args.as_json, compact=args.compact, fields=args.fields)
            return 0
        if args.mine_cmd == "baseline":
            body: dict[str, Any] = {
                "ontology_slug": args.ontology_slug,
                "ontology_name": args.ontology_name,
                "prompt": args.prompt,
            }
            if args.source_ids:
                body["source_ids"] = args.source_ids
            res = api_request(
                prof,
                "POST",
                f"/namespaces/{ws}/mining/baseline",
                json_body=body,
                timeout=120.0,
            )
            if args.out:
                out_path = Path(args.out).expanduser()
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_text(
                    json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8"
                )
                summary_res = {
                    "ok": True,
                    "mining_stage": "l1_baseline",
                    "out_file": str(out_path.resolve()),
                    "ontology_slug": res.get("ontology_slug"),
                    "ontology_name": res.get("ontology_name"),
                    "items_count": len(res.get("items") or []),
                    "stats": res.get("stats") or {},
                    "l2_guidance": res.get("l2_guidance") or {},
                }
                _emit(summary_res, as_json=args.as_json, compact=args.compact, fields=args.fields)
                return 0
            _emit(res, as_json=args.as_json, compact=args.compact, fields=args.fields)
            return 0
        if args.mine_cmd == "dispatch":
            goal = str(args.goal or "").strip()
            prompt_text = (
                f"目标 ontology_slug 为 {args.ontology_slug}。"
                "请严格按 `onto-mine` Skill 执行完整 L1+L2 挖掘流程："
                "先运行 `ontopulse mine baseline --out baseline.json` 获取 L1 确定性结构基线，"
                "再结合源码/文档/样本执行 L2 深度挖掘（状态机规则、指标、只读算子、Wiki 与 Playbook），"
                "合并后以 `mining_mode: \"agent_l1_l2\"` 提交单一完整提案。"
                + (f"\n补充目标：{goal}" if goal else "")
            )
            ctx: dict[str, Any] = {
                "ontology_slug": args.ontology_slug,
                "mining_pipeline": "l1_l2",
            }
            if args.source_ids:
                ctx["source_ids"] = args.source_ids
            task_body: dict[str, Any] = {
                "task_type": "mine_ontology",
                "title": goal[:100] if goal else f"Agent 完整本体挖掘 (L1+L2): {args.ontology_slug}",
                "prompt": prompt_text,
                "context": ctx,
            }
            if args.runtime_id:
                task_body["runtime_id"] = args.runtime_id
            res = api_request(prof, "POST", f"/namespaces/{ws}/tasks", json_body=task_body)
            _emit(res, as_json=args.as_json, compact=args.compact, fields=args.fields)
            return 0

    if args.cmd == "proposal":
        if args.prop_cmd == "list":
            res = api_request(prof, "GET", f"/namespaces/{ws}/changesets")
        else:
            raw = json.loads(Path(args.file).read_text(encoding="utf-8"))
            if args.dry_run:
                raw["dry_run"] = True
            res = api_request(prof, "POST", f"/namespaces/{ws}/changesets/propose", json_body=raw)
        _emit(res, as_json=args.as_json, compact=args.compact, fields=args.fields)
        return 0

    if args.cmd == "eval":
        if args.eval_cmd == "scenarios":
            q_params: dict[str, Any] = {}
            if getattr(args, "suite", None):
                q_params["suite"] = args.suite
            if getattr(args, "include_inactive", False):
                q_params["include_inactive"] = "true"
            res = api_request(prof, "GET", f"/namespaces/{ws}/evaluations/scenarios", params=q_params)
        elif args.eval_cmd == "add":
            tags = [t.strip() for t in (args.tags or "").split(",") if t.strip()]
            expected = (args.expected or "").strip()
            assertions = (
                []
                if args.kind == "trace_rubric"
                else (
                    [{"type": "contains", "value": expected}]
                    if expected
                    else [{"type": "has_data", "value": "true"}]
                )
            )
            res = api_request(
                prof,
                "POST",
                f"/namespaces/{ws}/evaluations/scenarios",
                json_body={
                    "name": args.name or "",
                    "suite": args.suite or "default",
                    "eval_kind": args.kind,
                    "tags": tags,
                    "question": args.question,
                    "expected_tier": args.tier,
                    "assertions": assertions,
                },
            )
        elif args.eval_cmd == "import":
            p_file = Path(args.file)
            content = p_file.read_text(encoding="utf-8")
            ext = p_file.suffix.lower().lstrip(".")
            fmt = ext if ext in ("csv", "json", "jsonl") else None
            res = api_request(
                prof,
                "POST",
                f"/namespaces/{ws}/evaluations/scenarios/batch-import",
                json_body={
                    "content": content,
                    "format": fmt,
                    "default_suite": args.suite or "default",
                    "on_conflict": "overwrite" if args.overwrite else "skip",
                },
            )
        elif args.eval_cmd == "export":
            import csv
            import io

            q_params = {"include_inactive": "true"}
            if getattr(args, "suite", None):
                q_params["suite"] = args.suite
            rows = api_request(prof, "GET", f"/namespaces/{ws}/evaluations/scenarios", params=q_params)
            if not isinstance(rows, list):
                rows = []
            if args.format == "json":
                text = json.dumps(rows, ensure_ascii=False, indent=2)
            elif args.format == "csv":
                buf = io.StringIO()
                writer = csv.DictWriter(
                    buf,
                    fieldnames=[
                        "name",
                        "suite",
                        "eval_kind",
                        "question",
                        "expected_tier",
                        "assertions",
                        "rubric",
                        "tags",
                        "is_active",
                    ],
                )
                writer.writeheader()
                for r in rows:
                    writer.writerow(
                        {
                            "name": r.get("name", ""),
                            "suite": r.get("suite", "default"),
                            "eval_kind": r.get("eval_kind", "qa_assertion"),
                            "question": r.get("question", ""),
                            "expected_tier": r.get("expected_tier") or "",
                            "assertions": json.dumps(r.get("assertions") or [], ensure_ascii=False),
                            "rubric": json.dumps(r.get("rubric") or {}, ensure_ascii=False),
                            "tags": ",".join(r.get("tags") or []),
                            "is_active": "true" if r.get("is_active", True) else "false",
                        }
                    )
                text = buf.getvalue()
            else:
                text = "\n".join(json.dumps(r, ensure_ascii=False) for r in rows)
            if args.out:
                Path(args.out).write_text(text, encoding="utf-8")
                _emit(
                    {"exported_count": len(rows), "format": args.format, "out": args.out},
                    as_json=args.as_json,
                    compact=args.compact,
                    fields=args.fields,
                )
            else:
                print(text)
            return 0
        elif args.eval_cmd == "semantic-review":
            res = api_request(prof, "GET", f"/namespaces/{ws}/semantic-review")
        elif args.eval_cmd == "analytics":
            res = api_request(prof, "GET", f"/namespaces/{ws}/operations/analytics")
        elif args.eval_cmd == "grade-trace":
            raw = json.loads(Path(args.file).read_text(encoding="utf-8"))
            if getattr(args, "llm_judge", False):
                raw["use_llm_judge"] = True
            res = api_request(
                prof,
                "POST",
                f"/namespaces/{ws}/evaluations/traces/grade",
                json_body=raw,
            )
        else:
            run_body: dict[str, Any] = {"changeset_id": args.changeset_id}
            if getattr(args, "suite", None):
                run_body["suite"] = args.suite
            res = api_request(
                prof,
                "POST",
                f"/namespaces/{ws}/evaluations/runs",
                json_body=run_body,
            )
            if args.failed_only and isinstance(res, dict):
                res["results"] = [r for r in (res.get("results") or []) if not r.get("passed")]
        _emit(res, as_json=args.as_json, compact=args.compact, fields=args.fields)
        return 0

    if args.cmd == "experience":
        if args.exp_cmd == "list":
            res = api_request(prof, "GET", f"/namespaces/{ws}/experiences")
        else:
            res = api_request(prof, "POST", f"/namespaces/{ws}/experiences/{args.recipe_id}/verify")
        _emit(res, as_json=args.as_json, compact=args.compact, fields=args.fields)
        return 0

    if args.cmd == "workspace":
        if args.ws_cmd == "export":
            res = api_request(prof, "GET", f"/namespaces/{ws}/export")
            if args.out:
                Path(args.out).write_text(
                    json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8"
                )
                _emit(
                    {"exported": True, "workspace": ws, "out": args.out},
                    as_json=args.as_json,
                    compact=args.compact,
                    fields=args.fields,
                )
            else:
                _emit(res, as_json=True, compact=False, fields=None)
            return 0
        raw_bundle = json.loads(Path(args.file).read_text(encoding="utf-8"))
        res = api_request(
            prof,
            "POST",
            f"/namespaces/{ws}/import",
            json_body={"bundle": raw_bundle, "overwrite_existing": bool(args.overwrite)},
        )
        _emit(res, as_json=args.as_json, compact=args.compact, fields=args.fields)
        return 0

    return 0


def _probe_server_for_setup(
    server_url: str,
    grant_key: str,
) -> dict[str, Any]:
    """Best-effort live health & workspace discovery check used during `ontopulse setup`."""
    base = server_url.rstrip("/")
    info: dict[str, Any] = {
        "server_reachable": False,
        "version": "",
        "workspaces": [],
        "error": "",
    }
    headers: dict[str, str] = {}
    if grant_key:
        headers["X-Grant-Key"] = grant_key
    try:
        with httpx.Client(timeout=4.0) as client:
            h = client.get(f"{base}/health")
            if h.status_code < 400:
                info["server_reachable"] = True
                try:
                    info["version"] = str(h.json().get("version") or "")
                except Exception:
                    info["version"] = ""
            r = client.get(f"{base}/api/v1/namespaces", headers=headers)
            if r.status_code < 400:
                rows = r.json()
                if isinstance(rows, list):
                    info["workspaces"] = [
                        str(row.get("slug")) for row in rows if isinstance(row, dict) and row.get("slug")
                    ]
    except Exception as exc:
        info["error"] = str(exc)
    return info


def _handle_guided_setup(args: argparse.Namespace) -> int:
    """Unified guided setup: server, workspace, credentials, Agent Skills, MCP config & daemon."""
    import getpass

    existing = load_profile(profile=args.profile)
    interactive = (
        not bool(getattr(args, "non_interactive", False))
        and sys.stdin.isatty()
        and not args.as_json
        and not args.compact
        and (args.setup_workspace is None or args.url is None)
    )

    lang_val = (args.lang or existing.language or "zh").strip().lower()
    if lang_val not in ("zh", "en"):
        lang_val = "zh"

    def _msg(zh: str, en: str) -> str:
        return en if lang_val == "en" else zh

    if interactive:
        print(_msg("\n=== onto-pulse 统一初始化引导 (Setup) ===", "\n=== onto-pulse Guided Setup ==="))
        lang_in = input(
            _msg(f"界面与提示语言 [zh/en] (默认 {lang_val}): ", f"Preferred language [zh/en] (default {lang_val}): ")
        ).strip().lower()
        if lang_in in ("zh", "en"):
            lang_val = lang_in

    # 1. Server URL
    default_url = existing.server_url or "http://localhost:8000"
    if args.url is not None:
        server_url = args.url.strip() or default_url
    elif interactive:
        entered = input(
            _msg(f"1/4 API 服务地址 (默认 {default_url}): ", f"1/4 API Server URL (default {default_url}): ")
        ).strip()
        server_url = entered or default_url
    else:
        server_url = default_url
    server_url = server_url.rstrip("/")

    # 2. Optional Grant Key
    key_val = ""
    if args.key_stdin:
        key_val = (
            getpass.getpass(_msg("工作空间密钥（输入时隐藏）: ", "Workspace key (hidden): ")).strip()
            if sys.stdin.isatty()
            else sys.stdin.read().strip()
        )
        if not key_val:
            raise SystemExit(_msg("需要提供工作空间密钥", "Workspace key is required"))
    elif args.key is not None:
        key_val = args.key.strip()
    elif interactive:
        has_saved = bool(existing.grant_key)
        prompt_key = _msg(
            "2/4 访问密钥 X-Grant-Key（可选，留空" + ("保留现有配置" if has_saved else "匿名本地模式") + "）: ",
            "2/4 Workspace X-Grant-Key (optional, press Enter to "
            + ("keep saved key" if has_saved else "skip in local mode")
            + "): ",
        )
        entered_key = getpass.getpass(prompt_key).strip()
        key_val = entered_key if entered_key else existing.grant_key
    else:
        key_val = existing.grant_key

    # Best-effort connectivity & workspace listing
    connectivity: dict[str, Any] = {
        "server_reachable": False,
        "version": "",
        "workspaces": [],
        "workspace_found": None,
        "error": "",
    }
    if not getattr(args, "no_check", False):
        connectivity = {**connectivity, **_probe_server_for_setup(server_url, key_val)}

    # 3. Workspace slug
    discovered_ws: list[str] = list(connectivity.get("workspaces") or [])
    default_ws = existing.workspace or (discovered_ws[0] if discovered_ws else "")
    if args.setup_workspace is not None:
        workspace = args.setup_workspace.strip()
    elif interactive:
        if discovered_ws:
            print(
                _msg(
                    f"    已发现工作空间: {', '.join(discovered_ws[:10])}",
                    f"    Available workspaces: {', '.join(discovered_ws[:10])}",
                )
            )
        ws_prompt = _msg(
            f"3/4 默认工作空间 slug{f' (默认 {default_ws})' if default_ws else ''}: ",
            f"3/4 Default workspace slug{f' (default {default_ws})' if default_ws else ''}: ",
        )
        workspace = input(ws_prompt).strip() or default_ws
    else:
        workspace = default_ws

    if not workspace:
        raise SystemExit(
            _msg(
                "Error: 必须指定工作空间 slug，请使用 `ontopulse setup --url <url> --workspace <slug>` 或交互式运行 `ontopulse setup`。",
                "Error: Workspace slug is required. Pass `--workspace <slug>` or run `ontopulse setup` interactively.",
            )
        )

    if connectivity.get("server_reachable") and discovered_ws:
        connectivity["workspace_found"] = workspace in discovered_ws

    saved_path = save_profile(
        server_url=server_url,
        workspace=workspace,
        grant_key=key_val,
        profile=args.profile,
        language=lang_val,
    )

    # 4. Sync Agent Skills (`onto-consume`, `onto-mine` [L1+L2], `onto-eval`)
    skills_target = "none" if args.no_skills else str(getattr(args, "skills_target", "auto") or "auto")
    skills_mode = str(getattr(args, "skills_mode", "all") or "all")
    skill_sync: dict[str, list[str]] = {"detected_agents": [], "synced": [], "unchanged": []}
    if skills_target == "auto":
        skill_sync = sync_installed_agent_skills(mode=skills_mode)
    elif skills_target != "none":
        installed = install_skills(target=skills_target, mode=skills_mode)
        skill_sync = {
            "detected_agents": [skills_target],
            "synced": installed,
            "unchanged": [],
        }

    detected_clis = [
        {
            "provider": c.provider,
            "command": c.command,
            "path": c.executable_path,
            "version": c.version,
        }
        for c in detect_local_agent_clis()
    ]

    mcp_config = {
        "mcpServers": {
            "onto-pulse": {
                "url": f"{server_url}/api/v1/mcp",
                "headers": {
                    "X-Workspace": workspace,
                    **({"X-Grant-Key": "<YOUR_GRANT_KEY>"} if key_val else {}),
                },
            }
        }
    }

    next_steps = [
        "ontopulse daemon start",
        "ontopulse mine baseline --out baseline.json",
        f'ontopulse resolve "What are the key metrics in {workspace}?" --compact',
    ]

    payload = {
        "ok": True,
        "profile": args.profile,
        "config_path": str(saved_path),
        "server_url": server_url,
        "workspace": workspace,
        "language": lang_val,
        "has_grant_key": bool(key_val),
        "connectivity": connectivity,
        "skills_target": skills_target,
        "skills_mode": skills_mode,
        "skills_auto_sync": skill_sync,
        "detected_clis": detected_clis,
        "mcp_config": mcp_config,
        "next_steps": next_steps,
    }

    if args.as_json or args.compact:
        _emit(payload, as_json=True, compact=args.compact)
    else:
        status_icon = "✓" if connectivity.get("server_reachable") else "!"
        print(
            _msg(
                f"\n[1/4] 配置文件已保存: {saved_path}",
                f"\n[1/4] Profile saved: {saved_path}",
            )
        )
        print(f"      server_url = {server_url}  workspace = {workspace}  lang = {lang_val}")
        if not getattr(args, "no_check", False):
            if connectivity.get("server_reachable"):
                ws_note = (
                    _msg("（工作空间已就绪）", "(workspace verified)")
                    if connectivity.get("workspace_found") is True
                    else _msg("（提示：工作空间尚未创建或需先在 Studio 创建）", "(note: workspace not found yet)")
                    if connectivity.get("workspace_found") is False
                    else ""
                )
                print(
                    _msg(
                        f"      {status_icon} 服务连通正常 {connectivity.get('version') or ''} {ws_note}",
                        f"      {status_icon} Server reachable {connectivity.get('version') or ''} {ws_note}",
                    )
                )
            else:
                print(
                    _msg(
                        f"      {status_icon} 暂未连上服务端（配置已保存，服务启动后即可生效）",
                        f"      {status_icon} Server not reachable right now (profile saved anyway)",
                    )
                )

        synced_count = len(skill_sync.get("synced") or [])
        unchanged_count = len(skill_sync.get("unchanged") or [])
        agents_str = ", ".join(skill_sync.get("detected_agents") or []) or _msg("未检测到本地 Agent 目录", "none detected")
        print(
            _msg(
                "\n[2/4] Agent Skills 同步（onto-consume / onto-mine [L1+L2] / onto-eval）",
                "\n[2/4] Agent Skills Sync (onto-consume / onto-mine [L1+L2] / onto-eval)",
            )
        )
        print(
            _msg(
                f"      目标 Agent: {agents_str} · 新同步 {synced_count} 个 / 已最新 {unchanged_count} 个",
                f"      Target Agents: {agents_str} · synced {synced_count} / up-to-date {unchanged_count}",
            )
        )
        if not skill_sync.get("detected_agents") and skills_target == "auto":
            print(
                _msg(
                    "      提示：可运行 `ontopulse skill install --target all` 预装到所有主流 Agent 目录。",
                    "      Tip: Run `ontopulse skill install --target all` to pre-install for all supported agents.",
                )
            )

        print(
            _msg(
                "\n[3/4] MCP Server 接入配置（可选，供不支持 CLI 的 Agent 消费）:",
                "\n[3/4] MCP Server Config (optional, for MCP-only clients):",
            )
        )
        print(json.dumps(mcp_config, indent=2, ensure_ascii=False))

        cli_str = (
            ", ".join(f"{c['provider']} ({c['command']})" for c in detected_clis)
            if detected_clis
            else _msg("未在 PATH 中检测到 claude / codex / agy / cursor-agent / opencode", "none detected on PATH")
        )
        print(
            _msg(
                f"\n[4/4] 本地 Agent Runtime 状态: {cli_str}",
                f"\n[4/4] Local Agent Runtimes detected: {cli_str}",
            )
        )
        print(_msg("\n下一步指引：", "\nNext Steps:"))
        print(
            _msg(
                "  • 连接 Studio 派发完整挖掘（L1+L2）：  ontopulse daemon start",
                "  • Connect Studio for L1+L2 mining:     ontopulse daemon start",
            )
        )
        print(
            _msg(
                "  • 或在本地 Coding Agent 中直接使用已同步的 `onto-mine` Skill（自动跑 L1 基线 + L2 深度挖掘）",
                "  • Or invoke the synced `onto-mine` Skill directly inside Claude Code / Codex / Antigravity",
            )
        )
        print(
            _msg(
                "  • 消费已发布本体与指标：               ontopulse resolve \"<业务问题>\" --compact",
                "  • Query published ontology & metrics:  ontopulse resolve \"<question>\" --compact",
            )
        )

    should_start = bool(getattr(args, "start_daemon", False))
    if not should_start and interactive and detected_clis:
        ans = input(
            _msg(
                "\n是否现在启动 `ontopulse daemon start` 连接本地 Agent Runtime？[y/N]: ",
                "\nStart `ontopulse daemon start` now to connect your local Agent Runtime? [y/N]: ",
            )
        ).strip().lower()
        should_start = ans in ("y", "yes")

    if should_start:
        prof = load_profile(
            profile=args.profile,
            server_url=server_url,
            workspace=workspace,
            grant_key=key_val,
            language=lang_val,
        )
        run_daemon_loop(prof, poll_interval=3.0, once=False)

    return 0


def run_cli() -> None:
    try:
        raise SystemExit(main())
    except (ValueError, RuntimeError, httpx.HTTPError) as exc:
        msg = (
            "连接中断，请查阅申请记录，勿自动重试" if isinstance(exc, httpx.HTTPError) else str(exc)
        )
        _emit({"ok": False, "error": msg}, as_json=True)
        raise SystemExit(1) from None

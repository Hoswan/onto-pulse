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
from ontopulse.cli.skills import install_skills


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
            "Consumer commands (zero storage/protocol leakage):\n"
            "  resolve  Fast-path intent resolution (governed metrics / verified experiences / Context Pack)\n"
            "  schema   Read-only business model discovery & inspection (discover / show)\n"
            "  query    Read-only data queries by business object, metric, or natural language\n"
            "  exec     Governed business actions & experience feedback\n\n"
            "Builder & Runtime commands (for Claude Code / Codex / Antigravity):\n"
            "  source | proposal | eval | experience | setup | skill | daemon"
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

    # --- 2. L0/L1: schema ---
    p_schema = sub.add_parser("schema", help="Read-only business schema (views / discover / show)")
    sub_schema = p_schema.add_subparsers(dest="schema_cmd", required=True)
    sub_schema.add_parser("views", help="List semantic Views (subspaces for large ontologies)")
    p_disc = sub_schema.add_parser(
        "discover", help="L0 compact catalog of published objects, metrics, and actions"
    )
    p_disc.add_argument("--domain", default=None, help="Filter by domain tag")
    p_disc.add_argument("--view", default=None, help="Filter by semantic View slug")
    p_show = sub_schema.add_parser(
        "show", help="L1 inspect one business object (+ relations), rule, metric, or action"
    )
    p_show.add_argument("name", help="Object, metric, or action name")
    p_show.add_argument("--hops", type=int, default=1, help="Relation depth (1-3)")

    # --- 3. L2 Read: query ---
    p_query = sub.add_parser(
        "query",
        help=(
            'Read-only queries: `query <Class> --attr[:op] val`, `query <Class> --describe`, '
            '`query relation <SourceClass> <RelationName> --id <v1,v2>`, `query metric <Name>`, or `query ask "..."`'
        ),
    )
    p_query.add_argument("target", help="Business class name, `relation`, `metric`, or `ask`")
    p_query.add_argument(
        "arg", nargs="?", default=None, help="Metric name, question, or SourceClass for `relation`"
    )
    p_query.add_argument(
        "arg2", nargs="?", default=None, help="RelationName for `query relation <SourceClass> <RelationName>`"
    )
    p_query.add_argument(
        "--describe",
        action="store_true",
        help="Show query contract (entity_kind, required_inputs, operators, executable relations) without querying",
    )
    p_query.add_argument(
        "--id",
        dest="source_ids",
        default=None,
        help="Comma-separated source IDs for `query relation`",
    )
    p_query.add_argument(
        "--direction",
        default="auto",
        choices=["auto", "outgoing", "incoming"],
        help="Traversal direction for `query relation`",
    )
    p_query.add_argument(
        "--source-filter",
        action="append",
        default=[],
        help="Source filter `field[:op]=value` for `query relation` (repeatable)",
    )
    p_query.add_argument(
        "--target-filter",
        action="append",
        default=[],
        help="Target filter `field[:op]=value` for `query relation` (repeatable)",
    )
    p_query.add_argument("--offset", type=int, default=0)
    p_query.add_argument("--cursor", help="Resume after next_cursor")
    p_query.add_argument(
        "--rollup", type=json.loads, help="JSON keys and sums for database aggregation"
    )
    p_query.add_argument("--limit", type=int, default=20, help="Maximum rows to return")
    p_query.add_argument(
        "--trace", action="store_true", help="Include step-by-step execution trace for `ask`"
    )

    add_commands(sub)
    # --- 4. L2 Action & Feedback: exec ---
    p_exec = sub.add_parser(
        "exec", help="Execute a governed business action or submit experience feedback"
    )
    p_exec.add_argument(
        "--decision-token", help="Decision from query ask. Pass - to read from stdin"
    )
    p_exec.add_argument(
        "--submit", action="store_true", help="Create a formal request (no dispatch by default)"
    )
    p_exec.add_argument(
        "--resume",
        action="store_true",
        help="With --submit: authorize worker to execute once after approval, even if this CLI exits",
    )
    p_exec.add_argument("--request-id", help="Approved request ID for execution")
    p_exec.add_argument("action", help="Published action name, or `feedback`")
    p_exec.add_argument(
        "--dry-run", action="store_true", help="Preview action validation without executing"
    )
    p_exec.add_argument("--question", default="", help="For `exec feedback`: question text")
    p_exec.add_argument(
        "--signal", default="positive", help="For `exec feedback`: positive|correction|negative"
    )
    p_exec.add_argument("--note", default="", help="Request rationale or feedback")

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
    p_ssample.add_argument("probe_action", help="e.g. sample_rows / distinct_values / call_get")
    p_sprobe = sub_src.add_parser(
        "probe-capabilities",
        help="Automatically probe real field x operator capabilities and persist to query_contract",
    )
    p_sprobe.add_argument("source_id")
    p_sprobe.add_argument("--class-name", default=None, help="Limit probe to one published class")

    # --- 6. Builder: proposal ---
    p_prop = sub.add_parser(
        "proposal", help="[Builder] List or submit ontology/metric proposals into 变更评审"
    )
    sub_prop = p_prop.add_subparsers(dest="prop_cmd", required=True)
    sub_prop.add_parser("list", help="List changesets")
    p_psub = sub_prop.add_parser("submit", help="Submit a proposal JSON file into 变更评审")
    p_psub.add_argument("--file", required=True, help="Path to proposal JSON file")
    p_psub.add_argument(
        "--dry-run", action="store_true", help="Validate proposal without creating a changeset"
    )

    # --- 7. Builder: eval ---
    p_eval = sub.add_parser(
        "eval", help="[Builder] List eval scenarios, run regression eval, or grade multi-turn traces"
    )
    sub_eval = p_eval.add_subparsers(dest="eval_cmd", required=True)
    sub_eval.add_parser("scenarios", help="List active evaluation scenarios")
    p_erun = sub_eval.add_parser("run", help="Run regression evaluation suite")
    p_erun.add_argument("--changeset-id", help="Evaluate the proposed version in isolation")
    p_erun.add_argument("--failed-only", action="store_true", help="Only print failed scenarios")
    p_egrade = sub_eval.add_parser(
        "grade-trace", help="Grade a multi-turn Agent investigation trace against a rubric JSON file"
    )
    p_egrade.add_argument("--file", required=True, help="Path to trace & rubric JSON file")
    sub_eval.add_parser(
        "semantic-review", help="Run 6-rule semantic readability & View consistency audit"
    )

    # --- 8. Builder: experience ---
    p_exp = sub.add_parser(
        "experience", help="[Builder] Manage reusable multi-protocol execution experiences"
    )
    sub_exp = p_exp.add_subparsers(dest="exp_cmd", required=True)
    sub_exp.add_parser("list", help="List experiences")
    p_ever = sub_exp.add_parser("verify", help="Mark an experience as verified")
    p_ever.add_argument("recipe_id")

    # --- 9. Ops: setup / skill / daemon ---
    p_setup = sub.add_parser(
        "setup", help="Save server URL, workspace slug, and optional grant key"
    )
    p_setup.add_argument("--url", default="http://localhost:8000", help="onto-pulse API server URL")
    p_setup.add_argument(
        "--workspace", dest="setup_workspace", required=True, help="Default workspace slug"
    )
    p_setup.add_argument("--key", default="", help="Optional X-Grant-Key")
    p_setup.add_argument(
        "--key-stdin",
        action="store_true",
        help="Read grant key from stdin (keeps shell history clean)",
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

    p_daemon = sub.add_parser("daemon", help="Manage local Multica-style Agent Runtime daemon")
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
        if name in {"--compact", "--json", "--fields"}:
            global_args.append(token)
            if name == "--fields" and "=" not in token and raw:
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
                "--once",
                "--trace",
                "--pack-only",
                "--key-stdin",
                "--failed-only",
                "--describe",
            }
        ):
            rest.append(token + "=" + raw.pop(0))
        else:
            rest.append(token)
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
        import getpass

        key_val = args.key
        if args.key_stdin:
            key_val = (
                getpass.getpass("工作空间密钥（输入时隐藏）: ").strip()
                if sys.stdin.isatty()
                else sys.stdin.read().strip()
            )
            if not key_val:
                raise SystemExit("需要提供工作空间密钥")
        saved_path = save_profile(
            server_url=args.url,
            workspace=args.setup_workspace,
            grant_key=key_val,
            profile=args.profile,
        )
        _emit(
            {
                "ok": True,
                "profile": args.profile,
                "config_path": str(saved_path),
                "server_url": args.url.rstrip("/"),
                "workspace": args.setup_workspace,
                "has_grant_key": bool(key_val),
            },
            as_json=args.as_json,
            compact=args.compact,
        )
        return 0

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
                params={"hops": args.hops},
            )
            _emit(res, as_json=args.as_json, compact=args.compact, fields=args.fields)
            return 0

    if args.cmd == "query":
        if args.target == "relation":
            if not args.arg or not args.arg2:
                raise SystemExit(
                    "Usage: ontopulse query relation <SourceClass> <RelationName> --id <v1,v2> [--direction auto|outgoing|incoming]"
                )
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
                    "source_class": args.arg,
                    "relation_name": args.arg2,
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
        if args.target == "metric":
            if not args.arg:
                raise SystemExit("Usage: ontopulse query metric <MetricName>")
            res = api_request(
                prof,
                "POST",
                f"/namespaces/{ws}/retrieve/ask",
                json_body={"question": f"查询指标 {args.arg}", "params": extra_kv},
            )
            if not args.trace:
                res = {
                    k: v
                    for k, v in res.items()
                    if k
                    in (
                        "metric_name",
                        "answer",
                        "data",
                        "latency_ms",
                        "scope",
                        "ok",
                        "incomplete",
                        "has_more",
                    )
                }
            _emit(res, as_json=args.as_json, compact=args.compact, fields=args.fields)
            return 1 if res.get("incomplete") or res.get("ok") is False else 0
        if args.target == "ask":
            if not args.arg:
                raise SystemExit('Usage: ontopulse query ask "<question>"')
            res = api_request(
                prof,
                "POST",
                f"/namespaces/{ws}/retrieve/ask",
                json_body={"question": args.arg, "params": extra_kv},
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
        if args.describe:
            spec = api_request(
                prof,
                "GET",
                f"/namespaces/{ws}/schema/show/{args.target}",
                params={"hops": 1},
            )
            qc = spec.get("query_contract") or {}
            req_flags = " ".join(f"--{r} <val>" for r in (qc.get("required_inputs") or []))
            if not req_flags and (qc.get("required_input_groups") or []):
                first_grp = qc["required_input_groups"][0]
                if isinstance(first_grp, dict) and first_grp.get("fields"):
                    req_flags = f"--{first_grp['fields'][0]} <val>"
            describe_out = {
                "class_name": spec.get("name", args.target),
                "entity_kind": spec.get("entity_kind", "entity"),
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
                "example_command": f"ontopulse query {spec.get('name', args.target)} {req_flags} --limit 20 --compact".strip(),
            }
            _emit(describe_out, as_json=args.as_json, compact=args.compact, fields=args.fields)
            return 0
        # Default: protocol-transparent object query `ontopulse query <ClassName> --attr[:op] val`
        if args.source_ids is not None and "id" not in extra_kv:
            raw_id = args.source_ids
            if "," in raw_id:
                extra_kv["id"] = [p.strip() for p in raw_id.split(",") if p.strip()]
            else:
                try:
                    extra_kv["id"] = int(raw_id)
                except ValueError:
                    extra_kv["id"] = raw_id
        f_list = [f.strip() for f in args.fields.split(",") if f.strip()] if args.fields else None
        res = api_request(
            prof,
            "POST",
            f"/namespaces/{ws}/query/object",
            json_body={
                "class_name": args.target,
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
        if args.action == "feedback":
            if not args.question:
                raise SystemExit(
                    'Usage: ontopulse exec feedback --question "..." --signal positive|correction --note "..."'
                )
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
        res = api_request(
            prof,
            "POST",
            f"/namespaces/{ws}/exec/action",
            json_body={
                "action_name": args.action,
                "params": extra_kv,
                "dry_run": args.dry_run,
                "submit": args.submit,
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
        elif args.src_cmd == "probe-capabilities":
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
            res = api_request(prof, "GET", f"/namespaces/{ws}/evaluations/scenarios")
        elif args.eval_cmd == "semantic-review":
            res = api_request(prof, "GET", f"/namespaces/{ws}/semantic-review")
        elif args.eval_cmd == "grade-trace":
            raw = json.loads(Path(args.file).read_text(encoding="utf-8"))
            res = api_request(
                prof,
                "POST",
                f"/namespaces/{ws}/evaluations/traces/grade",
                json_body=raw,
            )
        else:
            res = api_request(
                prof,
                "POST",
                f"/namespaces/{ws}/evaluations/runs",
                json_body={"changeset_id": args.changeset_id},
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

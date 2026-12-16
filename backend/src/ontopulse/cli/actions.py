"""Business actions, including resumable waits without access to a second credential."""

import argparse
import time
import uuid
from typing import Any

from ontopulse.cli.config import CliProfile, api_request


def add_commands(sub: Any) -> None:
    actions = sub.add_parser(
        "action",
        help="Requests, approvals, audit and reconciliation. Use exec for preview/submit/execute.",
    )
    ops = actions.add_subparsers(dest="operation", required=True)
    ops.add_parser("inbox", help="My pending approvals, executions and reconciliation tasks")
    ops.add_parser("mine", help="My 50 most recent requests")
    for op, help_text in {
        "status": "Request status, decision, scope, next step, history and receipt",
        "wait": "Wait for approval or final outcome. With --resume on submission, wait for worker execution.",
        "approve": "Approve the current stage as an independent reviewer",
        "reject": "Reject a request as an independent reviewer",
        "audit": "Request history and all linked audit events (reviewer)",
        "reconcile": "Look up a receipt at the registered target. For manual confirmation supply --receipt AND --note (independent reviewer).",
    }.items():
        cmd = ops.add_parser(op, help=help_text, description=help_text)
        cmd.add_argument("request_id", type=uuid.UUID)
        if op in ("approve", "reject", "reconcile"):
            cmd.add_argument("--note", required=op != "reconcile", default="")
        if op == "reconcile":
            cmd.add_argument("--receipt", default="")
        if op == "wait":
            cmd.add_argument(
                "--timeout", type=int, default=300, help="Maximum seconds to wait (1–86400)"
            )


def run_action(profile: CliProfile, ws: str, args: argparse.Namespace) -> Any:
    op = args.operation
    base = f"/namespaces/{ws}/action-requests"
    if op in ("inbox", "mine"):
        return api_request(profile, "GET", base, params={"mine": op == "mine"})
    uid = str(args.request_id)
    path = f"{base}/{uid}"
    if op == "audit":
        return api_request(profile, "GET", f"/namespaces/{ws}/action-history/{uid}")
    if op == "reconcile":
        return api_request(
            profile,
            "POST",
            path + "/reconcile",
            json_body={"receipt": args.receipt, "note": args.note},
        )
    if op in ("approve", "reject"):
        if not args.note.strip():
            raise ValueError("请填写审批意见")
        return api_request(
            profile,
            "POST",
            path + "/approve",
            params={"approve": op == "approve"},
            json_body={"note": args.note},
        )
    if op == "status":
        return api_request(profile, "GET", path)
    if not 1 <= args.timeout <= 86400:
        raise ValueError("等待时间须在 1 到 86400 秒内")
    deadline = time.monotonic() + args.timeout
    while True:
        row = api_request(profile, "GET", path)
        if row["state"] not in ("pending", "dispatching") and not (
            row["state"] == "approved" and row["resume"]
        ):
            return {**row, "ok": row["state"] in ("approved", "succeeded")}
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return {
                **row,
                "ok": False,
                "timeout": True,
                "error": "等待超时，任务未取消，请按原编号继续查询，勿重新提交",
            }
        time.sleep(min(remaining, 1.5))

"""Action tools use the transport identity. Tool arguments cannot select an actor."""

import uuid
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.core.auth import profile_id
from ontopulse.curation.approval import review
from ontopulse.curation.tickets import Settlement, reconcile, requests, ticket
from ontopulse.models.orm import GrantProfile, Namespace
from ontopulse.retrieval.resolver import execute_ontology_action


class Execute(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action_name: str = Field(min_length=1)
    params: dict[str, Any] = Field(default_factory=dict)
    decision_token: str | None = None
    request_id: uuid.UUID | None = None
    dry_run: StrictBool = False
    submit: StrictBool = False
    resume: StrictBool = False
    note: str = Field(default="", max_length=500)


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operation: Literal["inbox", "mine", "status", "approve", "reject", "audit", "reconcile"]
    request_id: uuid.UUID | None = None
    note: str = Field(default="", max_length=500)
    receipt: str = Field(default="", max_length=160)


REQUEST_SPEC = {
    "name": "onto_action_request",
    "description": "List inbox/mine or use a request_id for status, approve, reject, audit, reconcile. Approval requires an independent reviewer. Receipt + note is a manual confirmation. Never retry uncertain sends.",
    "inputSchema": Request.model_json_schema(),
}


async def action_tool(
    session: AsyncSession,
    ns: Namespace,
    grant: GrantProfile | None,
    tool_name: str,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    if (grant and not grant.mcp_actions) or (grant.id if grant else None) != profile_id.get():
        raise PermissionError("未授权 MCP 业务动作")
    args = {k: v for k, v in arguments.items() if k not in ("namespace_slug", "grant_api_key")}
    log: dict[str, Any] = {
        "stage": tool_name,
        "outcome": "blocked",
        "request_id": str(args.get("request_id") or "")[:36],
    }
    session.info["action_log"] = log
    if tool_name == "onto_exec_action":
        e = Execute.model_validate(args)
        log["stage"] = "preview" if e.dry_run else "submit" if e.submit else "execute"
        data = await execute_ontology_action(
            session,
            ns.id,
            e.action_name,
            params=e.params,
            dry_run=e.dry_run,
            submit_request=e.submit,
            resume=e.resume,
            request_id=str(e.request_id) if e.request_id else None,
            decision_token=e.decision_token,
            note=e.note,
        )
    else:
        q = Request.model_validate(args)
        op = q.operation
        log["stage"] = op
        if op in ("audit", "approve", "reject", "reconcile") and grant and grant.role != "steward":
            raise PermissionError("需要独立审批权限")
        if op in ("inbox", "mine"):
            data = {"requests": await requests(session, ns.id, mine=op == "mine")}
        elif not q.request_id:
            raise ValueError("需要申请编号")
        elif op in ("status", "audit"):
            data = await ticket(session, ns, q.request_id, audit=op == "audit")
        elif op == "reconcile":
            data = await reconcile(
                session, ns, q.request_id, Settlement(note=q.note, receipt=q.receipt)
            )
        else:
            if not q.note.strip():
                raise ValueError("需要审批意见")
            data = await review(session, ns.id, q.request_id, op == "approve", q.note)
    log.update(
        outcome=data.get("event", data.get("state", "ok"))
        if log["stage"] not in ("status", "audit")
        else "read",
        request_id=data.get("request_id", log["request_id"]),
    )
    return data

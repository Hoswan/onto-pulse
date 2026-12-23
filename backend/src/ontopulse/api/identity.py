"""Server sessions for browser clients. An identity is re-authorized on every request."""

import base64
import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

import httpx
import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.core.config import get_settings
from ontopulse.core.database import get_db_session
from ontopulse.core.security import sha256_text
from ontopulse.models.orm import AuditEntry, GrantProfile, SessionTicket

router = APIRouter(prefix="/api/v1")
COOKIE = "op_session"


async def issue(db: AsyncSession, res: Response, actor: str, gid: uuid.UUID | None) -> None:
    token = secrets.token_urlsafe(40)
    now = datetime.now(UTC)
    await db.execute(delete(SessionTicket).where(SessionTicket.expires_at <= now))
    db.add(
        SessionTicket(
            digest=sha256_text(token),
            subject=actor,
            grant_id=gid,
            expires_at=now + timedelta(hours=8),
        )
    )
    res.set_cookie(
        COOKIE,
        token,
        max_age=28800,
        httponly=True,
        secure=get_settings().env == "production",
        samesite="lax",
        path="/api",
    )
    res.headers["Cache-Control"] = "no-store"


@router.get("/session/options")
async def options() -> dict[str, bool]:
    cfg = get_settings()
    return {"oidc": bool(cfg.oidc_issuer and cfg.oidc_client_id and cfg.oidc_redirect_uri)}


@router.get("/session")
async def identity(request: Request, response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    return {
        "role": request.state.role,
        "actor": request.state.actor,
        "workspace": getattr(request.state, "grant_slug", None),
    }


@router.post("/session")
async def login(
    request: Request, response: Response, db: AsyncSession = Depends(get_db_session)
) -> dict[str, Any]:
    if (
        request.state.actor == "local"
        or request.state.role == "runtime"
        or request.headers.get("x-onto-client") != "studio"
    ):
        raise HTTPException(403, "请从工作台登录")
    await issue(db, response, request.state.actor, getattr(request.state, "grant_id", None))
    return await identity(request, response)


@router.delete("/session")
async def logout(
    request: Request, response: Response, db: AsyncSession = Depends(get_db_session)
) -> dict[str, bool]:
    await db.execute(
        delete(SessionTicket).where(
            SessionTicket.digest == sha256_text(request.cookies.get(COOKIE, ""))
        )
    )
    response.delete_cookie(COOKIE, path="/api")
    return {"ok": True}


@router.get("/namespaces/{slug}/audit")
async def audit(
    slug: str,
    q: str | None = None,
    actor: str | None = None,
    status_min: int | None = None,
    status_max: int | None = None,
    limit: int = 250,
    offset: int = 0,
    db: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    stmt = select(AuditEntry).where(AuditEntry.workspace == slug)
    if actor and actor.strip():
        stmt = stmt.where(AuditEntry.actor.ilike(f"%{actor.strip()}%"))
    if status_min is not None:
        stmt = stmt.where(AuditEntry.status >= status_min)
    if status_max is not None:
        stmt = stmt.where(AuditEntry.status <= status_max)
    safe_limit = max(1, min(limit, 1000))
    safe_offset = max(0, offset)
    entries = list(
        (
            await db.scalars(
                stmt.order_by(AuditEntry.created_at.desc()).offset(safe_offset).limit(safe_limit)
            )
        ).all()
    )
    if q and q.strip():
        needle = q.strip().lower()
        entries = [
            e
            for e in entries
            if needle in (e.actor or "").lower()
            or needle in (e.operation or "").lower()
            or needle in str(e.detail or "").lower()
            or needle in str(e.status)
        ]
    return [
        {
            "id": str(e.id),
            "at": e.created_at,
            "actor": e.actor,
            "operation": e.operation,
            "detail": e.detail,
            "status": e.status,
        }
        for e in entries
    ]


async def provider() -> dict[str, Any]:
    cfg = get_settings()
    if (
        not cfg.oidc_issuer.startswith("https://")
        or not cfg.oidc_client_id
        or not cfg.oidc_redirect_uri
    ):
        raise HTTPException(404, "未配置企业登录")
    async with httpx.AsyncClient(timeout=8) as client:
        doc = (
            (await client.get(cfg.oidc_issuer.rstrip("/") + "/.well-known/openid-configuration"))
            .raise_for_status()
            .json()
        )
    if doc["issuer"] != cfg.oidc_issuer or not all(
        doc[k].startswith("https://")
        for k in ("authorization_endpoint", "token_endpoint", "jwks_uri")
    ):
        raise HTTPException(400, "企业身份服务配置无效")
    return doc


@router.get("/session/oidc")
async def begin() -> Response:
    cfg = get_settings()
    doc = await provider()
    state, nonce, verifier = [secrets.token_urlsafe(40) for _ in range(3)]
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    )
    params = dict(
        client_id=cfg.oidc_client_id,
        redirect_uri=cfg.oidc_redirect_uri,
        state=state,
        nonce=nonce,
        response_type="code",
        scope="openid",
        code_challenge=challenge,
        code_challenge_method="S256",
    )
    res = RedirectResponse(doc["authorization_endpoint"] + "?" + urlencode(params))
    res.set_cookie(
        "op_flow",
        ".".join([state, nonce, verifier]),
        httponly=True,
        samesite="lax",
        secure=cfg.env == "production",
        max_age=300,
        path="/api/v1/session/callback",
    )
    return res


@router.get("/session/callback")
async def callback(
    request: Request, code: str, state: str, db: AsyncSession = Depends(get_db_session)
) -> Response:
    cfg = get_settings()
    flow = request.cookies.get("op_flow", "").split(".")
    if len(flow) != 3 or not secrets.compare_digest(flow[0].encode(), state.encode()):
        raise HTTPException(400, "登录请求已失效")
    doc = await provider()
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            token = (
                (
                    await client.post(
                        doc["token_endpoint"],
                        data=dict(
                            client_id=cfg.oidc_client_id,
                            client_secret=cfg.oidc_client_secret,
                            code=code,
                            code_verifier=flow[2],
                            grant_type="authorization_code",
                            redirect_uri=cfg.oidc_redirect_uri,
                        ),
                    )
                )
                .raise_for_status()
                .json()["id_token"]
            )
            keys = jwt.PyJWKSet.from_dict(
                (await client.get(doc["jwks_uri"])).raise_for_status().json()
            )
            key = keys[jwt.get_unverified_header(token)["kid"]]
            claims = jwt.decode(
                token,
                key.key,
                algorithms=["RS256", "ES256"],
                issuer=cfg.oidc_issuer,
                audience=cfg.oidc_client_id,
                options={"require": ["exp", "iat", "sub", "nonce"]},
            )
            if (
                claims["nonce"] != flow[1]
                or claims.get("azp", cfg.oidc_client_id) != cfg.oidc_client_id
            ):
                raise ValueError()
            gid: uuid.UUID | None = None
            if claims["sub"] in cfg.oidc_grants:
                gid = uuid.UUID(cfg.oidc_grants[claims["sub"]])
            else:
                from ontopulse.core.settings_store import KEY_OIDC_GROUP_MAPPINGS, load_setting
                from ontopulse.models.orm import Namespace

                stored_map = await load_setting(db, KEY_OIDC_GROUP_MAPPINGS) or {"mappings": []}
                raw_groups = claims.get("groups") or claims.get("roles") or []
                user_groups = {str(g) for g in raw_groups} if isinstance(raw_groups, list) else {str(raw_groups)}
                matched_rule = next(
                    (
                        r
                        for r in (stored_map.get("mappings") or [])
                        if isinstance(r, dict) and str(r.get("group")) in user_groups
                    ),
                    None,
                )
                if matched_rule:
                    ws_slug = str(matched_rule.get("workspace_slug") or "")
                    mapped_role = str(matched_rule.get("role") or "consumer")
                    ns = await db.scalar(select(Namespace).where(Namespace.slug == ws_slug))
                    if ns is not None:
                        existing_profile = await db.scalar(
                            select(GrantProfile).where(
                                GrantProfile.namespace_id == ns.id,
                                GrantProfile.role == mapped_role,
                                GrantProfile.is_active.is_(True),
                            )
                        )
                        if existing_profile is None and mapped_role in ("consumer", "data_engineer", "steward"):
                            existing_profile = GrantProfile(
                                namespace_id=ns.id,
                                name=f"oidc-{matched_rule.get('group')}-{mapped_role}",
                                role=mapped_role,
                                api_key_hash=sha256_text(secrets.token_urlsafe(32)),
                                is_active=True,
                            )
                            db.add(existing_profile)
                            await db.flush()
                        if existing_profile is not None:
                            gid = existing_profile.id
            if gid is None:
                raise KeyError("unmapped_oidc_subject")
    except (KeyError, ValueError, httpx.HTTPError, jwt.PyJWTError) as exc:
        raise HTTPException(403, "身份验证失败或未分配工作空间") from exc
    profile = await db.get(GrantProfile, gid)
    if (
        not profile
        or not profile.is_active
        or profile.role not in ("consumer", "data_engineer", "steward")
    ):
        raise HTTPException(403, "身份未授权")
    res = RedirectResponse("/", status_code=303)
    res.delete_cookie("op_flow", path="/api/v1/session/callback")
    await issue(db, res, "oidc:" + claims["sub"], gid)
    return res

"""CLI configuration, profile resolution, task-scoped env isolation, and compact JSON projection."""

from __future__ import annotations

import contextlib
import json
import os
import socket
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

CONFIG_ROOT = Path.home() / ".ontopulse"


@dataclass
class CliProfile:
    server_url: str
    workspace: str
    grant_key: str = ""
    task_token: str = ""
    task_id: str = ""
    profile_name: str = "default"
    language: str = ""


def _profile_path(profile: str = "default") -> Path:
    if profile == "default":
        return CONFIG_ROOT / "config.json"
    return CONFIG_ROOT / "profiles" / profile / "config.json"


def get_or_create_machine_id() -> str:
    CONFIG_ROOT.mkdir(parents=True, exist_ok=True)
    mid_file = CONFIG_ROOT / "machine_id"
    if mid_file.exists():
        val = mid_file.read_text(encoding="utf-8").strip()
        if val:
            return val
    val = f"{socket.gethostname()}-{uuid.uuid4().hex[:8]}"
    mid_file.write_text(val, encoding="utf-8")
    return val


def save_profile(
    *,
    server_url: str,
    workspace: str,
    grant_key: str = "",
    profile: str = "default",
    language: str = "",
) -> Path:
    path = _profile_path(profile)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {
        "server_url": server_url.rstrip("/"),
        "workspace": workspace,
        "grant_key": grant_key,
    }
    if language:
        payload["language"] = language
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    with contextlib.suppress(OSError):
        path.chmod(0o600)
    return path


def load_profile(
    *,
    profile: str = "default",
    server_url: str | None = None,
    workspace: str | None = None,
    grant_key: str | None = None,
    language: str | None = None,
) -> CliProfile:
    """Resolve CLI profile with Multica-style task-env precedence when running inside a daemon task."""
    env_task_token = os.environ.get("ONTOPULSE_TASK_TOKEN", "").strip()
    env_task_id = os.environ.get("ONTOPULSE_TASK_ID", "").strip()
    env_server = os.environ.get("ONTOPULSE_SERVER_URL", "").strip()
    env_workspace = os.environ.get("ONTOPULSE_WORKSPACE", "").strip()
    env_lang = os.environ.get("ONTOPULSE_LANG", "").strip()
    env_key = "" if env_task_token else os.environ.get("ONTOPULSE_GRANT_KEY", "").strip()

    # Inside a daemon-dispatched agent task, do not load human profile secrets implicitly
    saved: dict[str, Any] = {}
    if not env_task_token:
        p = _profile_path(profile)
        if p.exists():
            try:
                saved = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                saved = {}

    final_url = (
        server_url or env_server or str(saved.get("server_url") or "http://localhost:8000")
    ).rstrip("/")
    final_ws = workspace or env_workspace or str(saved.get("workspace") or "")
    final_key = (
        grant_key if grant_key is not None else (env_key or str(saved.get("grant_key") or ""))
    )
    final_lang = (language or env_lang or str(saved.get("language") or "")).strip()

    return CliProfile(
        server_url=final_url,
        workspace=final_ws,
        grant_key=final_key,
        task_token=env_task_token,
        task_id=env_task_id,
        profile_name=profile,
        language=final_lang,
    )


def build_headers(prof: CliProfile) -> dict[str, str]:
    headers: dict[str, str] = {"Content-Type": "application/json"}
    if prof.task_token:
        headers["Authorization"] = f"Bearer {prof.task_token}"
    elif prof.grant_key:
        headers["X-Grant-Key"] = prof.grant_key
    if prof.language:
        headers["Accept-Language"] = prof.language
    return headers


def api_request(
    prof: CliProfile,
    method: str,
    path: str,
    *,
    json_body: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
    timeout: float = 30.0,
) -> Any:
    url = f"{prof.server_url}/api/v1{path}"
    with httpx.Client(timeout=timeout) as client:
        resp = client.request(
            method,
            url,
            headers=build_headers(prof),
            json=json_body,
            params=params,
        )
        if resp.status_code >= 400:
            raise RuntimeError(f"HTTP {resp.status_code}: {resp.text}")
        return resp.json()


def compact_value(obj: Any) -> Any:
    """Drop empty strings, empty lists/dicts, and None values to minimize Agent context tokens."""
    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        for k, v in obj.items():
            cv = compact_value(v)
            if cv in (None, "", [], {}):
                continue
            out[k] = cv
        return out
    if isinstance(obj, list):
        return [compact_value(item) for item in obj if item not in (None, "", [], {})]
    return obj


def project_fields(obj: Any, fields: list[str] | None) -> Any:
    """Client-side `--fields a,b` projection for list/dict outputs."""
    if not fields:
        return obj
    wanted = set(fields)
    if isinstance(obj, list):
        return [
            {k: v for k, v in item.items() if k in wanted} if isinstance(item, dict) else item
            for item in obj
        ]
    if isinstance(obj, dict):
        # If standard wrapper with rows/objects/entities/items, project inside the list
        for list_key in ("rows", "objects", "entities", "items", "metrics"):
            if isinstance(obj.get(list_key), list):
                copy = dict(obj)
                copy[list_key] = project_fields(obj[list_key], fields)
                return copy
        return {k: v for k, v in obj.items() if k in wanted}
    return obj

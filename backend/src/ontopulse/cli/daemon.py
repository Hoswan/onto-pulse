"""Multica-style Local Agent Runtime Daemon (`ontopulse daemon start`).

Auto-detects installed coding agent CLIs on PATH (Claude Code, Codex, Antigravity, Cursor, OpenCode)
without ever reading or uploading user login credentials. Registers runtimes with onto-pulse,
heartbeats, claims queued AgentTasks with short-lived task-scoped tokens, spawns the chosen local CLI
with the matching built-in Skill prompt, streams logs, and reports completion.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import time
from dataclasses import dataclass, replace
from typing import Any

from ontopulse.cli.config import CliProfile, api_request, get_or_create_machine_id
from ontopulse.cli.skills import SKILLS_CATALOG

_UUID_RE = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE
)


@dataclass
class DetectedCli:
    provider: str
    command: str
    executable_path: str
    version: str


PROVIDER_BINARIES: list[tuple[str, list[str]]] = [
    ("claude", ["claude"]),
    ("codex", ["codex"]),
    ("antigravity", ["agy", "antigravity"]),
    ("cursor", ["cursor-agent"]),
    ("opencode", ["opencode"]),
]


def _probe_cli_version(exe: str) -> str:
    try:
        res = subprocess.run(
            [exe, "--version"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        out = (res.stdout or res.stderr or "").strip().splitlines()
        return out[0][:120] if out else "unknown"
    except Exception:
        return "unknown"


def detect_local_agent_clis() -> list[DetectedCli]:
    """Scan local PATH for supported coding agent CLIs (plus optional ONTOPULSE_CUSTOM_RUNTIME_CMD)."""
    detected: list[DetectedCli] = []
    custom_cmd = os.environ.get("ONTOPULSE_CUSTOM_RUNTIME_CMD", "").strip()
    if custom_cmd:
        parts = shlex.split(custom_cmd)
        if parts:
            exe = shutil.which(parts[0]) or parts[0]
            detected.append(
                DetectedCli(
                    provider="custom",
                    command=custom_cmd,
                    executable_path=exe,
                    version="custom",
                )
            )

    for provider, candidates in PROVIDER_BINARIES:
        for bin_name in candidates:
            found = shutil.which(bin_name)
            if found:
                detected.append(
                    DetectedCli(
                        provider=provider,
                        command=bin_name,
                        executable_path=found,
                        version=_probe_cli_version(found),
                    )
                )
                break
    return detected


def build_task_prompt(task: dict[str, Any]) -> str:
    task_type = str(task.get("task_type") or "mine_ontology")
    skill_key = "onto-eval" if task_type == "eval_diagnose" else "onto-mine"
    skill_md = SKILLS_CATALOG[skill_key]["content"]
    user_prompt = str(task.get("prompt") or "").strip()
    ctx = task.get("context") or {}
    return (
        f"You are executing an onto-pulse Runtime Task (ID: {task.get('id')}, Type: {task_type}).\n"
        f"Task Title: {task.get('title')}\n"
        f"Context JSON: {ctx}\n"
        f"Specific Instruction: {user_prompt or 'Execute the workflow defined in the skill below.'}\n\n"
        f"Follow this Skill strictly (your environment already has ONTOPULSE_SERVER_URL, "
        f"ONTOPULSE_WORKSPACE, and short-lived ONTOPULSE_TASK_TOKEN configured for `ontopulse` CLI):\n\n"
        f"{skill_md}\n"
        f"The absolute CLI is {shutil.which('ontopulse') or 'ontopulse'}. Use it for all requests. "
        "Return exactly one JSON line containing changeset_id and/or eval_run_id from this task and a short summary. "
        'If mining found nothing, return {"no_changes":true,"summary":"specific reason"}. Do not print credentials.'
    )


BASE_ENV_ALLOWLIST: tuple[str, ...] = (
    "PATH",
    "HOME",
    "USER",
    "LANG",
    "LC_ALL",
    "TMPDIR",
    "SYSTEMROOT",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "NO_PROXY",
    "http_proxy",
    "https_proxy",
    "no_proxy",
    "SSL_CERT_FILE",
    "REQUESTS_CA_BUNDLE",
)

PROVIDER_ENV_ALLOWLIST: dict[str, tuple[str, ...]] = {
    "claude": (
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_BASE_URL",
        "ANTHROPIC_AUTH_TOKEN",
        "CLAUDE_CODE_USE_BEDROCK",
        "CLAUDE_CODE_USE_VERTEX",
        "CLAUDE_CONFIG_DIR",
    ),
    "codex": ("CODEX_HOME", "OPENAI_API_KEY", "OPENAI_BASE_URL"),
    "antigravity": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    "cursor": ("CURSOR_API_KEY",),
    "opencode": ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "OPENCODE_CONFIG"),
    "custom": (),
}

_RESULT_KEYS = frozenset({"changeset_id", "eval_run_id", "summary", "no_changes"})


def build_provider_argv(cli: DetectedCli, prompt: str) -> list[str]:
    if cli.provider == "claude":
        return [
            cli.executable_path,
            "-p",
            prompt,
            "--output-format",
            "text",
            "--permission-mode",
            "acceptEdits",
            "--allowedTools",
            "Bash,Read,Write,Edit,Glob,Grep",
        ]
    if cli.provider == "codex":
        return [
            cli.executable_path,
            "exec",
            "--ephemeral",
            "--ignore-user-config",
            "-s",
            "workspace-write",
            "-c",
            "sandbox_workspace_write.network_access=true",
            "-c",
            'model_reasoning_effort="medium"',
            "-c",
            'shell_environment_policy.inherit="all"',
            "-c",
            "shell_environment_policy.ignore_default_excludes=true",
            prompt,
        ]
    if cli.provider == "antigravity":
        return [cli.executable_path, "run", "--prompt", prompt]
    if cli.provider == "cursor":
        return [cli.executable_path, "-p", prompt]
    if cli.provider == "opencode":
        return [cli.executable_path, "run", prompt]
    # Custom wrapper command receives prompt as final argument
    return [*shlex.split(cli.command), prompt]


def _build_child_env(
    cli: DetectedCli,
    prof: CliProfile,
    *,
    task_id: str,
    task_token: str,
    source_env: dict[str, str] | None = None,
) -> dict[str, str]:
    """Construct minimal, provider-scoped subprocess environment without leaking unrelated secrets."""
    env_src = source_env if source_env is not None else dict(os.environ)
    allowed: set[str] = set(BASE_ENV_ALLOWLIST) | set(PROVIDER_ENV_ALLOWLIST.get(cli.provider, ()))
    extra = env_src.get("ONTOPULSE_RUNTIME_ENV_PASSTHROUGH", "")
    for raw_name in extra.split(","):
        name = raw_name.strip()
        if name and not name.startswith("ONTOPULSE_"):
            allowed.add(name)
    child_env = {k: env_src[k] for k in allowed if k in env_src}
    child_env.update(
        ONTOPULSE_SERVER_URL=prof.server_url,
        ONTOPULSE_WORKSPACE=prof.workspace,
        ONTOPULSE_TASK_TOKEN=task_token,
        ONTOPULSE_TASK_ID=task_id,
    )
    return child_env


def _filter_result_obj(obj: Any) -> dict[str, Any]:
    if not isinstance(obj, dict):
        return {}
    return {
        k: v
        for k, v in obj.items()
        if (k in ("changeset_id", "eval_run_id") and isinstance(v, str) and _UUID_RE.fullmatch(v))
        or (k == "summary" and isinstance(v, str))
        or (k == "no_changes" and v is True)
    }


def _task_result(output: str) -> dict[str, Any]:
    """Extract final structured JSON task result, tolerating markdown code fences or trailing prose."""
    stripped = output.strip()
    if not stripped:
        return {}
    # Fast path: strict last non-empty line is a JSON object
    lines = [ln.strip() for ln in stripped.splitlines() if ln.strip()]
    with contextlib.suppress(ValueError, IndexError):
        filtered = _filter_result_obj(json.loads(lines[-1]))
        if filtered:
            return filtered

    # Resilient fallback: scan backwards for the last valid JSON object containing recognized keys
    decoder = json.JSONDecoder()
    pos = len(stripped)
    while True:
        brace = stripped.rfind("{", 0, pos)
        if brace == -1:
            return {}
        try:
            obj, _end = decoder.raw_decode(stripped, brace)
        except ValueError:
            pos = brace
            continue
        if isinstance(obj, dict) and (_RESULT_KEYS & obj.keys()):
            filtered = _filter_result_obj(obj)
            if filtered:
                return filtered
        pos = brace


def _mark_runtimes_offline(
    prof: CliProfile, registered: list[tuple[DetectedCli, dict[str, Any]]]
) -> None:
    for _cli, rt in registered:
        with contextlib.suppress(Exception):
            api_request(
                prof,
                "POST",
                f"/namespaces/{prof.workspace}/runtimes/{rt['id']}/heartbeat",
                json_body={"status": "offline"},
            )


def register_detected_runtimes(
    prof: CliProfile,
    clis: list[DetectedCli] | None = None,
) -> list[tuple[DetectedCli, dict[str, Any]]]:
    detected = clis if clis is not None else detect_local_agent_clis()
    machine_id = get_or_create_machine_id()
    hostname = socket.gethostname()
    registered: list[tuple[DetectedCli, dict[str, Any]]] = []
    for cli in detected:
        rt = api_request(
            prof,
            "POST",
            f"/namespaces/{prof.workspace}/runtimes/register",
            json_body={
                "machine_id": machine_id,
                "hostname": hostname,
                "display_name": f"{cli.provider} @ {hostname}",
                "provider": cli.provider,
                "cli_command": cli.provider if cli.provider == "custom" else cli.command,
                "cli_version": cli.version,
                "capabilities": {"skills": ["onto-mine", "onto-eval", "onto-consume"]},
            },
        )
        registered.append((cli, rt))
    return registered


def run_daemon_once(
    prof: CliProfile,
    registered: list[tuple[DetectedCli, dict[str, Any]]],
    *,
    task_timeout_seconds: int = 600,
) -> int:
    """Single poll-and-execute pass across registered local runtimes. Returns number of tasks processed."""
    processed = 0
    for cli, rt in registered:
        rt_id = str(rt["id"])
        claim = api_request(
            prof,
            "POST",
            f"/namespaces/{prof.workspace}/tasks/claim",
            json_body={"runtime_id": rt_id},
        )
        if not claim.get("claimed") or not claim.get("task"):
            continue

        task = claim["task"]
        task_id = str(task["id"])
        task_token = str(claim["task_token"])
        prompt = build_task_prompt(task)
        argv = build_provider_argv(cli, prompt)

        # Inject strictly task-scoped contract env vars; user CLI auth stays local on this machine
        child_env = _build_child_env(cli, prof, task_id=task_id, task_token=task_token)
        scoped = replace(prof, grant_key="", task_id=task_id, task_token=task_token)
        api_path = f"/namespaces/{prof.workspace}/tasks/{task_id}"
        api_request(
            scoped,
            "POST",
            api_path + "/logs",
            json_body={"status": "running", "chunk": f"Starting {cli.provider}"},
        )
        try:
            deadline = time.monotonic() + task_timeout_seconds
            with subprocess.Popen(
                argv,
                cwd=os.getcwd(),
                env=child_env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                start_new_session=True,
            ) as proc:
                try:
                    while True:
                        try:
                            stdout, stderr = proc.communicate(
                                timeout=min(25, max(0, deadline - time.monotonic()))
                            )
                            break
                        except subprocess.TimeoutExpired:
                            if time.monotonic() >= deadline:
                                raise TimeoutError("任务执行超时") from None
                            api_request(
                                prof,
                                "POST",
                                f"/namespaces/{prof.workspace}/runtimes/{rt_id}/heartbeat",
                                json_body={"status": "busy"},
                            )
                            api_request(
                                scoped, "POST", api_path + "/logs", json_body={"status": "running"}
                            )
                finally:
                    if proc.poll() is None:
                        if os.name == "posix":
                            with contextlib.suppress(ProcessLookupError):
                                os.killpg(proc.pid, signal.SIGKILL)
                        else:
                            proc.kill()
            output = _task_result(stdout)
            summary = output.get("summary", "").replace(task_token, "[redacted]")[:800]
            ok = proc.returncode == 0 and bool(output)
            error = (
                f"Runtime exit {proc.returncode}. 未取得有效的结构化结果，请检查本机模型与 CLI 配置"
            )
            if "model_not_in_accessible_catalog" in stderr:
                error = "当前模型不可用，请检查本机 Codex CLI 版本及模型授权"
            api_request(
                scoped,
                "POST",
                api_path + "/complete",
                json_body={
                    "ok": ok,
                    "result_summary": summary,
                    "result_changeset_id": output.get("changeset_id"),
                    "no_changes": output.get("no_changes", False),
                    "result_eval_run_id": output.get("eval_run_id"),
                    "error_message": None if ok else error,
                },
            )
            processed += 1
        except Exception as exc:
            with contextlib.suppress(RuntimeError):
                api_request(
                    scoped,
                    "POST",
                    api_path + "/complete",
                    json_body={
                        "ok": False,
                        "error_message": str(exc).replace(task_token, "[redacted]")[:500],
                    },
                )
            processed += 1

    return processed


def run_daemon_loop(
    prof: CliProfile,
    *,
    poll_interval: float = 3.0,
    heartbeat_interval: float = 15.0,
    once: bool = False,
) -> None:
    from ontopulse.cli.skills import sync_installed_agent_skills

    with contextlib.suppress(Exception):
        sync_res = sync_installed_agent_skills()
        if sync_res["synced"]:
            print(
                f"[onto-pulse daemon] Auto-synced {len(sync_res['synced'])} SKILL.md file(s) "
                f"for {', '.join(sync_res['detected_agents'])}."
            )

    registered = register_detected_runtimes(prof)
    if not registered:
        raise RuntimeError(
            "No supported coding agent CLI found on PATH (checked: claude, codex, agy, antigravity, cursor-agent, opencode). "
            "Install one or set ONTOPULSE_CUSTOM_RUNTIME_CMD."
        )
    print(f"[onto-pulse daemon] Connected to {prof.server_url} (workspace={prof.workspace})")
    for cli, rt in registered:
        print(
            f"  - Registered runtime: {rt['display_name']} ({cli.provider} · {cli.version}) id={rt['id']}"
        )

    try:
        if once:
            n = run_daemon_once(prof, registered)
            print(f"[onto-pulse daemon] Single pass complete (processed={n}).")
            return

        last_hb = time.monotonic()
        while True:
            now = time.monotonic()
            if now - last_hb >= heartbeat_interval:
                for _cli, rt in registered:
                    with contextlib.suppress(Exception):
                        api_request(
                            prof,
                            "POST",
                            f"/namespaces/{prof.workspace}/runtimes/{rt['id']}/heartbeat",
                            json_body={"status": "online"},
                        )
                last_hb = now
            try:
                run_daemon_once(prof, registered)
            except Exception as exc:
                print(f"[onto-pulse daemon] Poll error: {exc}")
            time.sleep(poll_interval)
    except KeyboardInterrupt:
        print("\n[onto-pulse daemon] Stopped cleanly.")
    finally:
        _mark_runtimes_offline(prof, registered)

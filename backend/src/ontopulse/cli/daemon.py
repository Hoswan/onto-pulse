"""Multica-style Local Agent Runtime Daemon (`ontopulse daemon start`).

Auto-detects installed coding agent CLIs on PATH (Claude Code, Codex, Antigravity, Cursor, OpenCode)
without ever reading or uploading user login credentials. Registers runtimes with onto-pulse,
heartbeats, claims queued AgentTasks with short-lived task-scoped tokens, spawns the chosen local CLI
with the matching built-in Skill prompt, streams logs, and reports completion.
"""

from __future__ import annotations

import contextlib
import os
import re
import shlex
import shutil
import socket
import subprocess
import time
from dataclasses import dataclass
from typing import Any

from ontopulse.cli.config import CliProfile, api_request, get_or_create_machine_id
from ontopulse.cli.skills import SKILLS_CATALOG

_UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE)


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
        f"{skill_md}"
    )


def build_provider_argv(cli: DetectedCli, prompt: str) -> list[str]:
    if cli.provider == "claude":
        return [cli.executable_path, "-p", prompt, "--output-format", "text"]
    if cli.provider == "codex":
        return [cli.executable_path, "exec", prompt]
    if cli.provider == "antigravity":
        return [cli.executable_path, "run", "--prompt", prompt]
    if cli.provider == "cursor":
        return [cli.executable_path, "-p", prompt]
    if cli.provider == "opencode":
        return [cli.executable_path, "run", prompt]
    # Custom wrapper command receives prompt as final argument
    return [*shlex.split(cli.command), prompt]


def _extract_result_ids(output: str) -> tuple[str | None, str | None]:
    cs_id: str | None = None
    eval_id: str | None = None
    for line in output.splitlines():
        low = line.lower()
        m = _UUID_RE.search(line)
        if not m:
            continue
        if "changeset_id" in low or "changeset" in low:
            cs_id = m.group(0)
        elif "eval_run_id" in low or "eval_run" in low:
            eval_id = m.group(0)
    return cs_id, eval_id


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
                "cli_command": cli.command,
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
        child_env = dict(os.environ)
        child_env["ONTOPULSE_SERVER_URL"] = prof.server_url
        child_env["ONTOPULSE_WORKSPACE"] = prof.workspace
        child_env["ONTOPULSE_TASK_TOKEN"] = task_token
        child_env["ONTOPULSE_TASK_ID"] = task_id

        api_request(
            prof,
            "POST",
            f"/namespaces/{prof.workspace}/tasks/{task_id}/logs",
            json_body={
                "status": "running",
                "chunk": f"[daemon] Starting {cli.provider} ({cli.command}) for task {task_id}",
            },
        )

        try:
            proc = subprocess.run(
                argv,
                env=child_env,
                capture_output=True,
                text=True,
                timeout=task_timeout_seconds,
                check=False,
            )
            combined_out = "\n".join(p for p in [proc.stdout.strip(), proc.stderr.strip()] if p)
            ok = proc.returncode == 0
            cs_id, eval_id = _extract_result_ids(combined_out)
            api_request(
                prof,
                "POST",
                f"/namespaces/{prof.workspace}/tasks/{task_id}/complete",
                json_body={
                    "ok": ok,
                    "result_summary": combined_out[-800:] if ok else "",
                    "result_changeset_id": cs_id,
                    "result_eval_run_id": eval_id,
                    "error_message": None if ok else f"Exit code {proc.returncode}: {combined_out[-600:]}",
                    "log_tail": combined_out[-16000:],
                },
            )
            processed += 1
        except Exception as exc:
            api_request(
                prof,
                "POST",
                f"/namespaces/{prof.workspace}/tasks/{task_id}/complete",
                json_body={
                    "ok": False,
                    "error_message": f"Daemon execution error: {exc}",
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
    registered = register_detected_runtimes(prof)
    if not registered:
        raise RuntimeError(
            "No supported coding agent CLI found on PATH (checked: claude, codex, agy, antigravity, cursor-agent, opencode). "
            "Install one or set ONTOPULSE_CUSTOM_RUNTIME_CMD."
        )
    print(f"[onto-pulse daemon] Connected to {prof.server_url} (workspace={prof.workspace})")
    for cli, rt in registered:
        print(f"  - Registered runtime: {rt['display_name']} ({cli.provider} · {cli.version}) id={rt['id']}")

    if once:
        n = run_daemon_once(prof, registered)
        print(f"[onto-pulse daemon] Single pass complete (processed={n}).")
        return

    last_hb = time.monotonic()
    try:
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

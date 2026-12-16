from __future__ import annotations

import json
from pathlib import Path

import pytest

from ontopulse.cli import daemon
from ontopulse.cli.config import CliProfile
from ontopulse.cli.main import main


@pytest.mark.parametrize(
    ("provider", "executable", "prefix"),
    [
        ("codex", "codex", ["exec", "--ephemeral", "--skip-git-repo-check"]),
        ("claude", "claude", ["-p", "task", "--output-format", "text"]),
        ("opencode", "opencode", ["run", "task"]),
        ("antigravity", "agy", ["-p", "task"]),
    ],
)
def test_provider_filters_before_probe_and_dispatch(
    provider: str,
    executable: str,
    prefix: list[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    probes: list[str] = []
    registered: list[str] = []

    def probe(path: str) -> str:
        probes.append(Path(path).name)
        return "test"

    def request(
        prof: CliProfile, method: str, path: str, *, json_body: dict[str, object]
    ) -> dict[str, object]:
        assert prof.workspace == "demo" and method == "POST"
        if path.endswith("/register"):
            registered.append(str(json_body["provider"]))
            return {"display_name": provider, "id": provider}
        assert path.endswith("/tasks/claim") and json_body["runtime_id"] == provider
        return {"claimed": False}

    monkeypatch.setenv("ONTOPULSE_CUSTOM_RUNTIME_CMD", "unused --key secret")
    monkeypatch.setattr(daemon.shutil, "which", lambda name: str(tmp_path / name))
    monkeypatch.setattr(daemon, "_probe_cli_version", probe)
    monkeypatch.setattr(daemon, "api_request", request)
    monkeypatch.setattr(daemon, "get_or_create_machine_id", lambda: "machine")
    assert main(["daemon", "status", "--provider", provider, "--json"]) == 0
    status = json.loads(capsys.readouterr().out)
    assert [cli["provider"] for cli in status["detected_clis"]] == [provider]
    assert main(["--workspace", "demo", "daemon", "start", "--once", "--provider", provider]) == 0
    assert registered == [provider] and probes == [executable, executable]
    cli = daemon.detect_local_agent_clis(provider)[0]
    argv = daemon.build_provider_argv(cli, "task")
    assert argv[0] == str(tmp_path / executable)
    assert argv[1 : 1 + len(prefix)] == prefix
    assert argv.count("task") == 1


def test_missing_or_misspelled_provider_never_registers_another(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(daemon.shutil, "which", lambda name: "codex" if name == "codex" else None)
    monkeypatch.setattr(
        daemon, "get_or_create_machine_id", lambda: pytest.fail("unexpected registration")
    )
    with pytest.raises(RuntimeError, match="claude"):
        main(["--workspace", "demo", "daemon", "start", "--once", "--provider", "claude"])
    with pytest.raises(SystemExit):
        main(["--workspace", "demo", "daemon", "start", "--once", "--providr", "claude"])


def test_custom_runtime_status_hides_wrapper_arguments(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("ONTOPULSE_CUSTOM_RUNTIME_CMD", "wrapper --key secret")
    monkeypatch.setattr(daemon.shutil, "which", lambda name: "/bin/wrapper")
    assert main(["daemon", "status", "--provider", "custom", "--json"]) == 0
    assert "secret" not in capsys.readouterr().out

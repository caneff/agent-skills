"""Contract tests for the Antigravity CLI (`agy`) global plugin in `flow/agy/`."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "common"))
import fixture_identity

AGY_DIR = Path(__file__).resolve().parent
HOOKS_DIR = AGY_DIR / "hooks"
CLAUDE_HOOKS_DIR = AGY_DIR.parent / "claude" / "hooks"
RULES_FILE = AGY_DIR / "rules" / "AGENTS.md"
HOOKS_JSON = AGY_DIR / "hooks.json"
PLUGIN_JSON = AGY_DIR / "plugin.json"

GIT_ENV_SCRUB = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
)


def _isolated_env(home: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in GIT_ENV_SCRUB}
    env["HOME"] = str(home)
    return env


def _run_hook(
    script: Path,
    payload: dict | str,
    *args: str,
    home: Path,
) -> tuple[int, dict, str]:
    raw_in = payload if isinstance(payload, str) else json.dumps(payload)
    res = subprocess.run(
        [sys.executable, str(script), *args],
        input=raw_in,
        capture_output=True,
        text=True,
        cwd=str(AGY_DIR),
        env=_isolated_env(home),
        timeout=15,
        check=False,
    )
    assert res.returncode == 0, f"{script.name} exited {res.returncode}: {res.stderr}"
    return res.returncode, json.loads(res.stdout), res.stderr


def test_plugin_manifest_and_rules_size() -> None:
    manifest = json.loads(PLUGIN_JSON.read_text(encoding="utf-8"))
    assert manifest["name"] == "chris-flow"
    size = RULES_FILE.stat().st_size
    assert 1000 < size < 24_000, f"AGENTS.md size {size} exceeds agy 24,000-byte cap"


def test_hooks_json_references_existing_scripts() -> None:
    hooks_cfg = json.loads(HOOKS_JSON.read_text(encoding="utf-8"))
    assert hooks_cfg
    for spec in hooks_cfg.values():
        for event_name, entries in spec.items():
            if event_name == "enabled":
                continue
            for entry in entries:
                handlers = (
                    entry["hooks"]
                    if isinstance(entry, dict) and "hooks" in entry
                    else [entry]
                )
                for handler in handlers:
                    parts = handler["command"].split()
                    assert parts[0] == "python3"
                    script_path = (AGY_DIR / parts[1]).resolve()
                    assert script_path.is_file(), f"missing hook script {script_path}"
                    if script_path.name == "claude_hook_adapter.py":
                        target = CLAUDE_HOOKS_DIR / parts[-1]
                        assert target.is_file(), f"missing wrapped hook {target}"


def test_claude_adapter_denies_dangerous_git_and_passes_benign(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    env = _isolated_env(tmp_path)
    subprocess.run(["git", "init", "-q", str(repo)], env=env, check=True)
    adapter = HOOKS_DIR / "claude_hook_adapter.py"

    _, blocked, _ = _run_hook(
        adapter,
        {
            "toolCall": {
                "name": "run_command",
                "args": {"CommandLine": "git reset --hard HEAD"},
            },
            "cwd": str(repo),
        },
        "pre",
        "--fail-closed",
        "block-dangerous-git.sh",
        home=tmp_path,
    )
    assert blocked["decision"] == "deny"
    assert blocked.get("reason")

    _, safe, _ = _run_hook(
        adapter,
        {
            "toolCall": {
                "name": "run_command",
                "args": {"CommandLine": "git status --short"},
            },
            "cwd": str(repo),
        },
        "pre",
        "--fail-closed",
        "block-dangerous-git.sh",
        home=tmp_path,
    )
    assert safe == {"decision": "allow"}, "PreToolUse must emit explicit decision"


def test_claude_adapter_fails_closed_on_malformed_or_missing_inputs(
    tmp_path: Path,
) -> None:
    adapter = HOOKS_DIR / "claude_hook_adapter.py"
    bad_payloads: tuple[dict | str, ...] = (
        "",
        "{not-json",
        "null",
        "[]",
        {"cwd": str(tmp_path)},
        {"toolCall": {"name": "run_command", "args": {"CommandLine": "git status"}}},
        {
            "toolCall": {"name": "run_command", "args": {"CommandLine": "git status"}},
            "cwd": str(tmp_path / "does-not-exist"),
        },
        {
            "toolCall": {"name": "run_command", "args": {"CommandLine": "git status"}},
            "cwd": "/tmp/\x00bad",
        },
    )
    for payload in bad_payloads:
        _, out, _ = _run_hook(
            adapter,
            payload,
            "pre",
            "--fail-closed",
            "block-dangerous-git.sh",
            home=tmp_path,
        )
        assert out["decision"] == "deny", f"expected deny for {payload!r}, got {out}"
        assert out.get("reason")

    _, missing_script, _ = _run_hook(
        adapter,
        {
            "toolCall": {"name": "run_command", "args": {"CommandLine": "git status"}},
            "cwd": str(tmp_path),
        },
        "pre",
        "--fail-closed",
        "does-not-exist.sh",
        home=tmp_path,
    )
    assert missing_script["decision"] == "deny"


def test_claude_adapter_denies_footgun_bare_rg_and_post_returns_empty(
    tmp_path: Path,
) -> None:
    adapter = HOOKS_DIR / "claude_hook_adapter.py"
    _, out, _ = _run_hook(
        adapter,
        {
            "toolCall": {"name": "run_command", "args": {"CommandLine": "rg pattern"}},
            "cwd": str(tmp_path),
        },
        "pre",
        "block-footguns.sh",
        home=tmp_path,
    )
    assert out["decision"] == "deny"
    assert "rg" in out["reason"]

    _, post_out, _ = _run_hook(
        adapter,
        {
            "toolCall": {"name": "run_command", "args": {"CommandLine": "echo hi"}},
            "cwd": str(tmp_path),
        },
        "post",
        "refresh-landed.sh",
        home=tmp_path,
    )
    assert post_out == {}


def test_ask_host_hazards_blocks_main_monitor_and_obs_kills(tmp_path: Path) -> None:
    hook = HOOKS_DIR / "ask_host_hazards.py"
    for dangerous in (
        "./e2e.sh --main-monitor",
        "taskkill /IM obs64.exe /F",
        "taskkill /IM obs.exe /F",
        "powershell.exe -c 'Stop-Process -Name obs -Force'",
        "powershell.exe -c 'Stop-Process -Name obs64 -Force'",
        "powershell.exe -c 'Stop-Process -Name stream-rig -Force'",
    ):
        _, out, _ = _run_hook(
            hook,
            {"toolCall": {"name": "run_command", "args": {"CommandLine": dangerous}}},
            home=tmp_path,
        )
        assert out["decision"] == "force_ask", f"expected force_ask for {dangerous!r}"

    for safe in (
        "./e2e.sh --only penpa",
        "git status",
    ):
        _, out, _ = _run_hook(
            hook,
            {"toolCall": {"name": "run_command", "args": {"CommandLine": safe}}},
            home=tmp_path,
        )
        assert out == {"decision": "allow"}, f"expected allow for {safe!r}"


def test_worker_dirty_stop_continues_on_dirty_worktree_and_stops_on_loop(
    tmp_path: Path,
) -> None:
    primary = tmp_path / "repo"
    wt = tmp_path / "wt"
    env = _isolated_env(tmp_path)
    subprocess.run(["git", "init", "-q", str(primary)], env=env, check=True)
    fixture_identity.configure(primary, tmp_path, env=env)
    (primary / "a.txt").write_text("hi\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(primary), "add", "a.txt"], env=env, check=True)
    subprocess.run(
        ["git", "-C", str(primary), "commit", "-q", "-m", "init"],
        env=env,
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(primary), "worktree", "add", "-q", "-b", "wt", str(wt)],
        env=env,
        check=True,
    )

    hook = HOOKS_DIR / "worker_dirty_stop.py"

    # Clean worktree passes.
    _, clean, _ = _run_hook(
        hook,
        {
            "cwd": str(wt),
            "terminationReason": "NO_TOOL_CALL",
            "continuationActive": False,
        },
        home=tmp_path,
    )
    assert clean == {}

    # Dirty worktree forces continuation and names the dirty file.
    (wt / "a.txt").write_text("dirty\n", encoding="utf-8")
    _, dirty, _ = _run_hook(
        hook,
        {
            "cwd": str(wt),
            "terminationReason": "NO_TOOL_CALL",
            "continuationActive": False,
        },
        home=tmp_path,
    )
    assert dirty["decision"] == "continue"
    assert "a.txt" in dirty["reason"]

    # Second consecutive stop passes and logs under the isolated scratch HOME.
    _, looped, _ = _run_hook(
        hook,
        {
            "cwd": str(wt),
            "terminationReason": "NO_TOOL_CALL",
            "continuationActive": True,
        },
        home=tmp_path,
    )
    assert looped == {}
    log_file = tmp_path / ".gemini" / "worker-dirty-stop.log"
    assert log_file.is_file()
    assert "passed-dirty" in log_file.read_text(encoding="utf-8")

    # Worker prompt with missing cwd forces continuation instead of silently passing.
    _, missing_cwd, _ = _run_hook(
        hook,
        {
            "cwd": str(tmp_path / "gone"),
            "terminationReason": "NO_TOOL_CALL",
            "continuationActive": False,
            "lastUserInput": "/implement\n#123",
        },
        home=tmp_path,
    )
    assert missing_cwd["decision"] == "continue"

    # Dirty primary checkout with non-worker prompt passes.
    (primary / "a.txt").write_text("primary dirty\n", encoding="utf-8")
    _, non_worker, _ = _run_hook(
        hook,
        {
            "cwd": str(primary),
            "terminationReason": "NO_TOOL_CALL",
            "continuationActive": False,
            "lastUserInput": "explain this function",
        },
        home=tmp_path,
    )
    assert non_worker == {}


def test_session_start_runs_housekeeping_and_logs_failures(tmp_path: Path) -> None:
    sys.path.insert(0, str(HOOKS_DIR))
    import session_start

    marker = tmp_path / "ran.log"
    (tmp_path / "skills-sync").mkdir()
    (tmp_path / "flow").mkdir()
    sync_sh = tmp_path / "skills-sync" / "skills-sync.sh"
    sync_sh.write_text(
        f"#!/usr/bin/env bash\necho sync >> {marker}\n", encoding="utf-8"
    )
    backup_sh = tmp_path / "flow" / "backup-sync.sh"
    backup_sh.write_text(
        f"#!/usr/bin/env bash\necho backup >> {marker}\n", encoding="utf-8"
    )

    session_start.run_housekeeping(tmp_path)
    lines = marker.read_text(encoding="utf-8").splitlines()
    assert lines == ["sync", "backup"]

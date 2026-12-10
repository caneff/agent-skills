"""Contract tests for the Antigravity CLI (`agy`) global plugin in `flow/agy/`."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

AGY_DIR = Path(__file__).resolve().parent
HOOKS_DIR = AGY_DIR / "hooks"
RULES_FILE = AGY_DIR / "rules" / "AGENTS.md"
HOOKS_JSON = AGY_DIR / "hooks.json"
PLUGIN_JSON = AGY_DIR / "plugin.json"


def _run_hook(script: Path, payload: dict, *args: str) -> tuple[int, dict]:
    res = subprocess.run(
        [sys.executable, str(script), *args],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        cwd=str(AGY_DIR),
        timeout=15,
        check=False,
    )
    assert res.returncode == 0, f"{script.name} exited {res.returncode}: {res.stderr}"
    return res.returncode, json.loads(res.stdout)


def test_plugin_manifest_and_rules_size() -> None:
    manifest = json.loads(PLUGIN_JSON.read_text(encoding="utf-8"))
    assert manifest["name"] == "chris-flow"
    size = RULES_FILE.stat().st_size
    assert 1000 < size < 24_000, f"AGENTS.md size {size} exceeds agy 24,000-byte rule cap"


def test_hooks_json_references_existing_scripts() -> None:
    hooks_cfg = json.loads(HOOKS_JSON.read_text(encoding="utf-8"))
    assert hooks_cfg
    for spec in hooks_cfg.values():
        for event_name, entries in spec.items():
            if event_name == "enabled":
                continue
            for entry in entries:
                handlers = entry["hooks"] if isinstance(entry, dict) and "hooks" in entry else [entry]
                for handler in handlers:
                    parts = handler["command"].split()
                    assert parts[0] == "python3"
                    script_path = (AGY_DIR / parts[1]).resolve()
                    assert script_path.is_file(), f"missing hook script {script_path}"


def test_claude_adapter_denies_dangerous_git_and_passes_benign(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    adapter = HOOKS_DIR / "claude_hook_adapter.py"

    _, blocked = _run_hook(
        adapter,
        {
            "toolCall": {"name": "run_command", "args": {"CommandLine": "git reset --hard HEAD"}},
            "cwd": str(tmp_path),
        },
        "pre",
        "--fail-closed",
        "block-dangerous-git.sh",
    )
    assert blocked["decision"] == "deny"
    assert blocked.get("reason")

    _, safe = _run_hook(
        adapter,
        {
            "toolCall": {"name": "run_command", "args": {"CommandLine": "git status --short"}},
            "cwd": str(tmp_path),
        },
        "pre",
        "--fail-closed",
        "block-dangerous-git.sh",
    )
    assert safe == {"decision": "allow"}, "PreToolUse requires an explicit decision (empty {} denies)"


def test_claude_adapter_fails_closed_when_missing_script(tmp_path: Path) -> None:
    adapter = HOOKS_DIR / "claude_hook_adapter.py"
    _, out = _run_hook(
        adapter,
        {
            "toolCall": {"name": "run_command", "args": {"CommandLine": "git status"}},
            "cwd": str(tmp_path),
        },
        "pre",
        "--fail-closed",
        "does-not-exist.sh",
    )
    assert out["decision"] == "deny"


def test_claude_adapter_denies_footgun_bare_rg(tmp_path: Path) -> None:
    adapter = HOOKS_DIR / "claude_hook_adapter.py"
    _, out = _run_hook(
        adapter,
        {
            "toolCall": {"name": "run_command", "args": {"CommandLine": "rg pattern"}},
            "cwd": str(tmp_path),
        },
        "pre",
        "block-footguns.sh",
    )
    assert out["decision"] == "deny"
    assert "rg" in out["reason"]


def test_ask_host_hazards_blocks_main_monitor_and_obs_kills() -> None:
    hook = HOOKS_DIR / "ask_host_hazards.py"
    for dangerous in (
        "./e2e.sh --main-monitor",
        "taskkill /IM obs64.exe /F",
        "powershell.exe -c 'Stop-Process -Name stream-rig -Force'",
    ):
        _, out = _run_hook(
            hook,
            {"toolCall": {"name": "run_command", "args": {"CommandLine": dangerous}}},
        )
        assert out["decision"] == "force_ask", f"expected force_ask for {dangerous!r}"

    for safe in (
        "./e2e.sh --only penpa",
        "git status",
    ):
        _, out = _run_hook(
            hook,
            {"toolCall": {"name": "run_command", "args": {"CommandLine": safe}}},
        )
        assert out == {"decision": "allow"}, f"expected decision=allow for {safe!r}"


def test_worker_dirty_stop_continues_on_dirty_worktree_and_stops_on_loop(tmp_path: Path) -> None:
    primary = tmp_path / "repo"
    wt = tmp_path / "wt"
    subprocess.run(["git", "init", "-q", str(primary)], check=True)
    subprocess.run(["git", "-C", str(primary), "config", "user.email", "t@example.com"], check=True)
    subprocess.run(["git", "-C", str(primary), "config", "user.name", "Test"], check=True)
    (primary / "a.txt").write_text("hi\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(primary), "add", "a.txt"], check=True)
    subprocess.run(["git", "-C", str(primary), "commit", "-q", "-m", "init"], check=True)
    subprocess.run(["git", "-C", str(primary), "worktree", "add", "-q", "-b", "wt", str(wt)], check=True)

    hook = HOOKS_DIR / "worker_dirty_stop.py"

    # Clean worktree passes.
    _, clean = _run_hook(
        hook,
        {"cwd": str(wt), "terminationReason": "NO_TOOL_CALL", "continuationActive": False},
    )
    assert clean == {}

    # Dirty worktree forces continuation.
    (wt / "a.txt").write_text("dirty\n", encoding="utf-8")
    _, dirty = _run_hook(
        hook,
        {"cwd": str(wt), "terminationReason": "NO_TOOL_CALL", "continuationActive": False},
    )
    assert dirty["decision"] == "continue"

    # Second consecutive stop passes to prevent infinite loops.
    _, looped = _run_hook(
        hook,
        {"cwd": str(wt), "terminationReason": "NO_TOOL_CALL", "continuationActive": True},
    )
    assert looped == {}

    # Dirty primary checkout with non-worker prompt passes.
    (primary / "a.txt").write_text("primary dirty\n", encoding="utf-8")
    _, non_worker = _run_hook(
        hook,
        {
            "cwd": str(primary),
            "terminationReason": "NO_TOOL_CALL",
            "continuationActive": False,
            "lastUserInput": "explain this function",
        },
    )
    assert non_worker == {}

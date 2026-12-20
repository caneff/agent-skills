"""Contract tests for `hooks.json` wiring, the host-hazard ask and session start."""

from __future__ import annotations

import io
import json
import re
import sys
from pathlib import Path

import pytest
from hooks_testlib import argv, run_hook

AGY_DIR = Path(__file__).resolve().parent
HOOKS_DIR = AGY_DIR / "hooks"
CLAUDE_HOOKS_DIR = AGY_DIR.parent / "claude" / "hooks"
HOOKS_JSON = AGY_DIR / "hooks.json"


# The ported Claude hooks (#2415). `agy` puts no hook text on an allowed call in
# front of the model except a `PreInvocation` `injectSteps` (reference note,
# section 10), so the adapter queues what a Claude hook says and
# `inject_context.py` hands it over before the next model call.
ADVISORY = {
    "flag-masked-exit": "flag-masked-exit.sh",
    "teach-filing": "teach-filing.sh",
    "teach-merge": "teach-merge.sh",
    "teach-process-kill": "teach-process-kill.sh",
    "teach-visual": "teach-visual.sh",
    "zz-wrap-background-jobs": "wrap-background-jobs.sh",
}


def _targets(cfg: dict, name: str, event: str) -> list[str]:
    return [h["command"].split()[-1] for e in cfg[name][event] for h in e["hooks"]]


def test_hooks_json_wiring_and_script_contract() -> None:
    hooks_cfg = json.loads(HOOKS_JSON.read_text(encoding="utf-8"))
    assert {
        "git-guard",
        "footguns",
        "host-hazards",
        "post-push-sync",
        "worker-dirty-stop",
        "session-housekeeping",
    } <= set(hooks_cfg)

    git_pre = hooks_cfg["git-guard"]["PreToolUse"]
    assert git_pre[0]["matcher"] == "run_command"
    git_cmd = argv(git_pre[0]["hooks"][0]["command"])
    assert "--fail-closed" in git_cmd
    assert git_cmd[-1] == "block-dangerous-git.sh"

    footguns_pre = hooks_cfg["footguns"]["PreToolUse"]
    assert footguns_pre[0]["matcher"] == "run_command"
    footguns_cmd = argv(footguns_pre[0]["hooks"][0]["command"])
    assert footguns_cmd[-1] == "block-footguns.sh"
    assert "--fail-closed" in footguns_cmd

    hazards_pre = hooks_cfg["host-hazards"]["PreToolUse"]
    assert hazards_pre[0]["matcher"] == "run_command"
    hazards_cmd = argv(hazards_pre[0]["hooks"][0]["command"])
    assert hazards_cmd[-1].endswith("ask_host_hazards.py")

    post_sync = hooks_cfg["post-push-sync"]["PostToolUse"]
    assert post_sync[0]["matcher"] == "run_command"
    post_targets = [h["command"].split()[-1] for h in post_sync[0]["hooks"]]
    assert post_targets == ["fast-forward-primary.sh", "refresh-landed.sh"]

    for name, script in ADVISORY.items():
        assert hooks_cfg[name]["PreToolUse"][0]["matcher"] == "run_command", name
        assert _targets(hooks_cfg, name, "PreToolUse") == [script]
    assert _targets(hooks_cfg, "warn-ci-download", "PostToolUse") == [
        "warn-ci-download.sh"
    ]
    matcher = hooks_cfg["warn-ci-download"]["PostToolUse"][0]["matcher"]
    for tool in ("write_file", "write_to_file", "edit_file", "replace_file_content"):
        assert re.fullmatch(matcher, tool), tool
    inject = hooks_cfg["context-inject"]["PreInvocation"][0]["command"]
    assert inject.split()[-1] == "./hooks/inject_context.py"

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
                    parts = argv(handler["command"])
                    if parts[:2] == ["sh", "./hooks/guard.sh"]:
                        parts = parts[3:]
                    assert parts[0] == "python3"
                    script_path = (AGY_DIR / parts[1]).resolve()
                    assert script_path.is_file(), f"missing hook script {script_path}"
                    if script_path.name == "claude_hook_adapter.py":
                        target = CLAUDE_HOOKS_DIR / parts[-1]
                        assert target.is_file(), f"missing wrapped hook {target}"
                        if "--timeout" in parts:
                            inner_t = int(parts[parts.index("--timeout") + 1])
                            assert inner_t < handler["timeout"]


def test_ask_host_hazards_blocks_hazards_and_malformed_inputs(tmp_path: Path) -> None:
    hook = HOOKS_DIR / "ask_host_hazards.py"
    for dangerous in (
        "./e2e.sh --main-monitor",
        "./e2e.sh --cursor-bench",
        "FLAGS=--main-monitor ./e2e.sh",
        "FLAGS=--cursor-bench ./e2e.sh",
        "taskkill /IM obs64.exe /F",
        "taskkill /IM obs.exe /F",
        "powershell.exe -c 'Stop-Process -Name obs -Force'",
        "powershell.exe -c 'Stop-Process -Name obs64 -Force'",
        "powershell.exe -c 'Stop-Process -Name stream-rig -Force'",
        "powershell.exe -c 'Get-Process obs64 | Stop-Process -Force'",
    ):
        out, _ = run_hook(
            hook,
            {"toolCall": {"name": "run_command", "args": {"CommandLine": dangerous}}},
            home=tmp_path,
        )
        assert out["decision"] == "force_ask", f"expected force_ask for {dangerous!r}"

    for malformed in ("", "{bad-json", "null", "[]", {"toolCall": {"args": {}}}):
        out, err = run_hook(hook, malformed, home=tmp_path)
        assert out["decision"] == "deny", f"expected deny for {malformed!r}"
        assert out.get("reason")
        assert err.strip()

    for safe in (
        "./e2e.sh --only penpa",
        "git status",
    ):
        out, _ = run_hook(
            hook,
            {"toolCall": {"name": "run_command", "args": {"CommandLine": safe}}},
            home=tmp_path,
        )
        assert out == {"decision": "allow"}, f"expected allow for {safe!r}"


def test_session_start_main_runs_housekeeping_and_logs_failures(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    sys.path.insert(0, str(HOOKS_DIR))
    import session_start

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / ".cache"))
    monkeypatch.delenv("BASH_ENV", raising=False)
    monkeypatch.setattr(session_start, "REPO_ROOT", tmp_path)

    marker = tmp_path / "ran.log"
    (tmp_path / "skills-sync").mkdir()
    (tmp_path / "flow").mkdir()
    sync_sh = tmp_path / "skills-sync" / "skills-sync.sh"
    sync_sh.write_text(
        f"#!/usr/bin/env bash\necho sync >> {marker}\n", encoding="utf-8"
    )
    backup_sh = tmp_path / "flow" / "backup-sync.sh"
    backup_sh.write_text(
        "#!/usr/bin/env bash\necho 'sync boom' >&2\nexit 1\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"cwd": str(tmp_path)})))
    assert session_start.main() == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out) == {}
    # once for --fix, once for the shadow check
    assert marker.read_text(encoding="utf-8").splitlines() == ["sync", "sync"]
    assert "backup-sync.sh exited 1: sync boom" in captured.err

    # Missing script logs loudly to stderr and still emits {}.
    sync_sh.unlink()
    backup_sh.unlink()
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"cwd": str(tmp_path)})))
    assert session_start.main() == 0
    missing_cap = capsys.readouterr()
    # the shadow check cannot run either: said to the model, not read as clean
    lines = [
        s["systemMessage"]["systemMessage"]
        for s in json.loads(missing_cap.out)["injectSteps"]
    ]
    assert len(lines) == 1 and lines[0].startswith(
        "PROBLEM: skills-sync.sh --shadows-for"
    ), lines
    assert "missing script" in missing_cap.err


def _shadow_fixture(tmp_path: Path) -> dict[str, str]:
    """A fixture HOME with a global `ok` and repo-a's copy of it."""
    home = tmp_path / "home"
    src = home / "src"
    for body in (
        home / ".agents" / "skills" / "ok",
        src / "repo-a" / ".claude" / "skills" / "ok",
    ):
        body.mkdir(parents=True)
        (body / "SKILL.md").write_text("name: x\n", encoding="utf-8")
    (src / "repo-a" / "sub").mkdir()
    (src / "repo-b").mkdir()
    return {"home": str(home), "src": str(src)}


def test_session_start_queues_a_shadow_only_for_the_sessions_own_repo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    sys.path.insert(0, str(HOOKS_DIR))
    import session_start

    fx = _shadow_fixture(tmp_path)
    monkeypatch.setenv("HOME", fx["home"])
    monkeypatch.setenv("SRC_ROOT", fx["src"])
    monkeypatch.setenv("AGENTS", str(Path(fx["home"]) / ".agents" / "skills"))
    monkeypatch.setenv("CLAUDE", str(Path(fx["home"]) / ".claude" / "skills"))
    monkeypatch.delenv("BASH_ENV", raising=False)

    def event(cwd: str) -> dict:
        return {
            "cwd": cwd,
            "conversationId": "c1",
            "artifactDirectoryPath": str(tmp_path / "art"),
        }

    lines = session_start.shadow_problems(event(f"{fx['src']}/repo-a/sub"))
    shadow_dir = f"{fx['src']}/repo-a/.claude/skills/ok"
    assert len(lines) == 1, lines
    assert lines[0].startswith(f"PROBLEM: repo-local skill ok ({shadow_dir})")
    assert session_start.shadow_problems(event(f"{fx['src']}/repo-b")) == []

    # a payload with no cwd is said, not read as "no shadow"
    assert "names no cwd" in session_start.shadow_problems({})[0]

    # workspacePaths stands in when the payload has no cwd
    assert (
        session_start.shadow_problems({"workspacePaths": [f"{fx['src']}/repo-b"]}) == []
    )

    # an unreadable SRC_ROOT is a PROBLEM line, not a clean repo
    monkeypatch.setenv("SRC_ROOT", str(tmp_path / "no-such-dir"))
    unread = session_start.shadow_problems(event(f"{fx['src']}/repo-a/sub"))
    assert len(unread) == 1 and "shadows not checked" in unread[0], unread
    monkeypatch.setenv("SRC_ROOT", fx["src"])

    # main() hands the lines to the model through SessionStart's stdout
    monkeypatch.setattr(session_start, "run_housekeeping", lambda *a, **k: None)
    monkeypatch.setattr(
        sys, "stdin", io.StringIO(json.dumps(event(f"{fx['src']}/repo-a/sub")))
    )
    assert session_start.main() == 0
    out = json.loads(capsys.readouterr().out)
    assert [s["systemMessage"]["systemMessage"] for s in out["injectSteps"]] == lines


def test_the_background_wrapper_runs_after_every_other_pre_hook() -> None:
    """`agy` runs hooks in name order and a later hook sees an earlier one's
    `overwrite`, so a guard after the wrapper would read the wrapped command."""
    cfg = json.loads(HOOKS_JSON.read_text(encoding="utf-8"))
    pre = [name for name, spec in cfg.items() if "PreToolUse" in spec]
    assert max(pre) == "zz-wrap-background-jobs", sorted(pre)

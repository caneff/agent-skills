"""The ported Claude hooks: queued context, background jobs, edit warnings (#2415)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from hooks_testlib import isolated_env, run_hook

AGY_DIR = Path(__file__).resolve().parent
HOOKS_DIR = AGY_DIR / "hooks"


def _agy_event(tmp_path: Path, command: str, **args: object) -> dict:
    return {
        "toolCall": {
            "id": "call_1234567890",
            "name": "run_command",
            "args": {"CommandLine": command, "WaitMsBeforeAsync": 5000, **args},
        },
        "conversationId": "conv-1",
        "rootConversationId": "conv-1",
        "artifactDirectoryPath": str(tmp_path / "artifacts"),
        "cwd": str(tmp_path),
    }


def _pre(tmp_path: Path, script: str, command: str, **args: object) -> dict:
    env = isolated_env(tmp_path)
    env["PATH"] = f"{AGY_DIR.parent / 'bin'}{os.pathsep}{env['PATH']}"
    res = subprocess.run(
        [sys.executable, str(HOOKS_DIR / "claude_hook_adapter.py"), "pre", script],
        input=json.dumps(_agy_event(tmp_path, command, **args)),
        capture_output=True,
        text=True,
        env=env,
        timeout=20,
        check=False,
    )
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout)


def _injected(tmp_path: Path, conversation: str = "conv-1") -> list[str]:
    out, _ = run_hook(
        HOOKS_DIR / "inject_context.py",
        {
            "conversationId": conversation,
            "artifactDirectoryPath": str(tmp_path / "artifacts"),
        },
        home=tmp_path,
    )
    return [s["systemMessage"]["systemMessage"] for s in out.get("injectSteps", [])]


@pytest.mark.parametrize(
    ("script", "command", "expected"),
    [
        ("teach-process-kill.sh", "ps aux", "Killing a process"),
        ("teach-merge.sh", "gh pr view 1", "Merge preconditions"),
        ("teach-visual.sh", "shot-scraper x.html", "Reading a rendered page"),
    ],
)
def test_a_claude_hooks_context_reaches_the_next_model_call(
    tmp_path: Path, script: str, command: str, expected: str
) -> None:
    assert _pre(tmp_path, script, command) == {"decision": "allow"}
    texts = _injected(tmp_path)
    assert len(texts) == 1 and expected in texts[0], texts
    assert _injected(tmp_path) == [], "the queue was not emptied"


def test_a_gate_whose_exit_status_is_masked_is_denied(tmp_path: Path) -> None:
    out = _pre(tmp_path, "flag-masked-exit.sh", "bash tests/all.sh | tail -5")
    assert out["decision"] == "deny" and "out.log" in out["reason"], out
    assert _pre(tmp_path, "flag-masked-exit.sh", "ls | tail -5") == {
        "decision": "allow"
    }


def test_queued_context_stays_with_its_conversation(tmp_path: Path) -> None:
    _pre(tmp_path, "teach-process-kill.sh", "ps aux")
    assert _injected(tmp_path, "conv-2") == []
    assert len(_injected(tmp_path)) == 1


def test_a_teaching_section_is_shown_once_per_conversation(tmp_path: Path) -> None:
    for _ in range(2):
        _pre(tmp_path, "teach-process-kill.sh", "ps aux")
    assert len(_injected(tmp_path)) == 1


@pytest.mark.parametrize(
    "args", [{"WaitMsBeforeAsync": 500}, {"IsDaemon": True}], ids=["wait", "daemon"]
)
def test_a_background_command_is_rewritten_to_run_under_job_run(
    tmp_path: Path, args: dict
) -> None:
    out = _pre(tmp_path, "wrap-background-jobs.sh", "sleep 30", **args)
    assert out["decision"] == "allow"
    rewritten = out["overwrite"]["CommandLine"]
    assert rewritten.startswith("job-run ") and " --name " in rewritten
    assert rewritten.endswith("-- bash -c 'sleep 30'")


def test_a_waited_for_command_is_not_rewritten(tmp_path: Path) -> None:
    out = _pre(tmp_path, "wrap-background-jobs.sh", "sleep 30")
    assert out == {"decision": "allow"}


def test_a_background_poll_loop_is_denied(tmp_path: Path) -> None:
    out = _pre(
        tmp_path,
        "wrap-background-jobs.sh",
        "while true; do gh pr checks 1; sleep 30; done",
        WaitMsBeforeAsync=500,
    )
    assert out["decision"] == "deny", out


def _agy_settings(tmp_path: Path, text: str) -> None:
    path = tmp_path / ".gemini" / "antigravity-cli" / "settings.json"
    path.parent.mkdir(parents=True)
    path.write_text(text, encoding="utf-8")


@pytest.mark.parametrize(
    "settings",
    [
        json.dumps({"permissions": {"ask": ["command(git  reset --hard)"]}}),
        json.dumps({"permissions": {"deny": ["command(git reset --hard)"]}}),
        "{not json",
    ],
    ids=["ask", "deny", "unreadable"],
)
def test_a_command_a_native_rule_names_is_not_wrapped(
    tmp_path: Path, settings: str
) -> None:
    """`agy` matches its rules against the rewritten command, and `job-run --
    bash -c '...'` matches none of them."""
    _agy_settings(tmp_path, settings)
    out = _pre(
        tmp_path,
        "wrap-background-jobs.sh",
        "git  reset   --hard HEAD",
        WaitMsBeforeAsync=500,
    )
    assert out == {"decision": "allow"}
    assert "not wrapped" in _injected(tmp_path)[0]


def test_a_command_no_native_rule_names_is_still_wrapped(tmp_path: Path) -> None:
    _agy_settings(
        tmp_path,
        json.dumps({"permissions": {"ask": ["command(sudo)", "mcp(x/y)"]}}),
    )
    out = _pre(tmp_path, "wrap-background-jobs.sh", "sleep 30", WaitMsBeforeAsync=500)
    assert "overwrite" in out, out


@pytest.mark.parametrize("key", ["Path", "TargetFile"])
def test_a_ci_download_in_an_edited_workflow_is_warned_about(
    tmp_path: Path, key: str
) -> None:
    workflow = tmp_path / ".github" / "workflows" / "ci.yml"
    workflow.parent.mkdir(parents=True)
    workflow.write_text(
        "on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n"
        "      - run: wget https://example.com/tool.tar.gz\n",
        encoding="utf-8",
    )
    payload = _agy_event(tmp_path, "")
    payload["toolCall"] = {"name": "write_file", "args": {key: str(workflow)}}
    out, _ = run_hook(
        HOOKS_DIR / "claude_hook_adapter.py",
        payload,
        "post",
        "warn-ci-download.sh",
        home=tmp_path,
    )
    assert out == {}
    texts = _injected(tmp_path)
    assert len(texts) == 1 and "downloads a tool on every run" in texts[0], texts


@pytest.mark.parametrize(("scope_rc", "starts"), [(1, "--memory 0 --name "), (0, "--name ")])
def test_the_wrapped_job_drops_the_memory_cap_only_where_no_scope_can_be_made(
    tmp_path: Path, scope_rc: int, starts: str
) -> None:
    """`agy` runs commands where `job-run`'s default cap may not be available
    (reference note, section 10), and `job-run` refuses `--memory 0` where it
    is (#2903), so the command's own shell asks for a scope."""
    out = _pre(tmp_path, "wrap-background-jobs.sh", "sleep 30", IsDaemon=True)
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    for name, body in (("systemd-run", f"exit {scope_rc}"), ("job-run", 'echo "$@"')):
        (stubs / name).write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        (stubs / name).chmod(0o755)
    env = isolated_env(tmp_path)
    env["PATH"] = f"{stubs}{os.pathsep}{env['PATH']}"
    res = subprocess.run(
        ["bash", "-c", out["overwrite"]["CommandLine"]],
        capture_output=True,
        text=True,
        env=env,
        timeout=10,
        check=True,
    )
    assert res.stdout.lstrip().startswith(starts), res.stdout


def test_an_edit_that_names_no_file_is_said_to_be_unchecked(tmp_path: Path) -> None:
    """`sed_file` and the other edit tools' arguments were never seen."""
    payload = _agy_event(tmp_path, "")
    payload["toolCall"] = {"name": "sed_file", "args": {"Unknown": "x.yml"}}
    run_hook(
        HOOKS_DIR / "claude_hook_adapter.py",
        payload,
        "post",
        "warn-ci-download.sh",
        home=tmp_path,
    )
    texts = _injected(tmp_path)
    assert len(texts) == 1 and "was not checked" in texts[0], texts

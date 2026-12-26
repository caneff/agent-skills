from __future__ import annotations

import io
import json
import subprocess
import sys
from pathlib import Path

import pytest
from hooks_testlib import isolated_env, run_hook

AGY_DIR = Path(__file__).resolve().parent
HOOKS_DIR = AGY_DIR / "hooks"


def test_claude_adapter_denies_dangerous_git_and_passes_benign(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    env = isolated_env(tmp_path)
    subprocess.run(["git", "init", "-q", str(repo)], env=env, check=True)
    adapter = HOOKS_DIR / "claude_hook_adapter.py"

    blocked, _ = run_hook(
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

    safe, _ = run_hook(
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
        out, _ = run_hook(
            adapter,
            payload,
            "pre",
            "--fail-closed",
            "block-dangerous-git.sh",
            home=tmp_path,
        )
        assert out["decision"] == "deny", f"expected deny for {payload!r}, got {out}"
        assert out.get("reason")

    missing_script, _ = run_hook(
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


def test_claude_adapter_footgun_and_post_execution(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    adapter = HOOKS_DIR / "claude_hook_adapter.py"
    out, _ = run_hook(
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

    sys.path.insert(0, str(HOOKS_DIR))
    import claude_hook_adapter

    marker = tmp_path / "post_called.json"
    stub = tmp_path / "stub-post.sh"
    stub.write_text(
        f"#!/usr/bin/env bash\ncat > {marker}\necho 'notice from post'\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(claude_hook_adapter, "CLAUDE_HOOKS_DIR", tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / ".cache"))
    monkeypatch.delenv("BASH_ENV", raising=False)

    payload = json.dumps(
        {
            "toolCall": {"name": "run_command", "args": {"CommandLine": "git push"}},
            "cwd": str(tmp_path),
        }
    )
    monkeypatch.setattr(sys, "stdin", io.StringIO(payload))
    assert claude_hook_adapter.main(["post", "stub-post.sh"]) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out) == {}
    assert "notice from post" in captured.err
    recorded = json.loads(marker.read_text(encoding="utf-8"))
    assert recorded["tool_input"]["command"] == "git push"
    assert recorded["cwd"] == str(tmp_path)

    marker.unlink()
    err_payload = json.dumps(
        {
            "toolCall": {"name": "run_command", "args": {"CommandLine": "git push"}},
            "cwd": str(tmp_path),
            "error": "exit status 1",
        }
    )
    monkeypatch.setattr(sys, "stdin", io.StringIO(err_payload))
    assert claude_hook_adapter.main(["post", "stub-post.sh"]) == 0
    assert not marker.exists()


@pytest.mark.parametrize(
    "verdict",
    [
        {"decision": "block", "reason": "stub says no"},
        {
            "hookSpecificOutput": {
                "permissionDecision": "deny",
                "permissionDecisionReason": "stub says no",
            }
        },
    ],
)
def test_claude_adapter_denies_on_an_exit_zero_json_verdict(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    verdict: dict,
) -> None:
    monkeypatch.syspath_prepend(str(HOOKS_DIR))
    import claude_hook_adapter

    stub = tmp_path / "stub-pre.sh"
    stub.write_text(f"echo '{json.dumps(verdict)}'\n", encoding="utf-8")
    monkeypatch.setattr(claude_hook_adapter, "CLAUDE_HOOKS_DIR", tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("BASH_ENV", raising=False)
    payload = {
        "toolCall": {"name": "run_command", "args": {"CommandLine": "ls"}},
        "cwd": str(tmp_path),
    }
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    assert claude_hook_adapter.main(["pre", "stub-pre.sh"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out == {"decision": "deny", "reason": "stub says no"}


@pytest.mark.parametrize("cwd", [None, "/no/such/dir"])
def test_claude_adapter_names_a_bad_cwd_when_it_does_not_fail_closed(
    tmp_path: Path, cwd: str | None
) -> None:
    payload: dict = {"toolCall": {"name": "run_command", "args": {"CommandLine": "ls"}}}
    if cwd is not None:
        payload["cwd"] = cwd
    out, err = run_hook(
        HOOKS_DIR / "claude_hook_adapter.py",
        payload,
        "pre",
        "block-footguns.sh",
        home=tmp_path,
    )
    assert out == {"decision": "allow"}
    assert "block-footguns.sh runs outside the agent's cwd" in err


def _pre(tmp_path, monkeypatch, body, fail_closed):
    monkeypatch.syspath_prepend(str(HOOKS_DIR))
    import claude_hook_adapter

    (tmp_path / "stub.sh").write_text(body, encoding="utf-8")
    event = {
        "toolCall": {"name": "run_command", "args": {"CommandLine": "ls"}},
        "cwd": str(tmp_path),
    }
    return claude_hook_adapter._run_pre(
        tmp_path / "stub.sh", event, fail_closed=fail_closed, timeout=10
    )


def test_a_fail_closed_hook_that_prints_non_json_on_exit_zero_is_denied(
    tmp_path, monkeypatch
):
    body = 'echo \'{"systemMessage": "guard did not ru\'\n'
    assert _pre(tmp_path, monkeypatch, body, True)["decision"] == "deny"
    assert _pre(tmp_path, monkeypatch, body, False) == {"decision": "allow"}


def test_a_string_rule_list_leaves_a_command_unwrapped_and_says_it_cannot_be_read(
    tmp_path: Path,
) -> None:
    settings = tmp_path / ".gemini" / "antigravity-cli" / "settings.json"
    settings.parent.mkdir(parents=True)
    settings.write_text(json.dumps({"permissions": {"ask": "command(ls)"}}))
    out, _ = run_hook(
        HOOKS_DIR / "claude_hook_adapter.py",
        {
            "toolCall": {
                "id": "call_1234567890",
                "name": "run_command",
                "args": {"CommandLine": "sleep 30", "WaitMsBeforeAsync": 500},
            },
            "conversationId": "conv-1",
            "rootConversationId": "conv-1",
            "artifactDirectoryPath": str(tmp_path / "artifacts"),
            "cwd": str(tmp_path),
        },
        "pre",
        "wrap-background-jobs.sh",
        home=tmp_path,
    )
    assert out == {"decision": "allow"}
    queued, _ = run_hook(
        HOOKS_DIR / "inject_context.py",
        {
            "conversationId": "conv-1",
            "artifactDirectoryPath": str(tmp_path / "artifacts"),
        },
        home=tmp_path,
    )
    notes = [s["systemMessage"]["systemMessage"] for s in queued["injectSteps"]]
    assert "not wrapped" in notes[0] and "cannot be read" in notes[0], notes


def test_drain_keeps_the_good_notes_around_a_bad_line(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(HOOKS_DIR))
    import context_queue

    event = {"artifactDirectoryPath": str(tmp_path), "conversationId": "c"}
    path = tmp_path / "scratch" / "claude-context-c.jsonl"
    path.parent.mkdir()
    path.write_text('"note one"\n{bad\n"note two"\n')
    assert context_queue.drain(event) == ["note one", "note two"]
    assert not path.exists() and list(path.parent.iterdir()) == []

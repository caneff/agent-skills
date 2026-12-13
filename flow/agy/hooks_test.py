"""Contract tests for the Antigravity CLI (`agy`) global plugin in `flow/agy/`."""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import sys
import warnings
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "common"))
import fixture_identity

AGY_DIR = Path(__file__).resolve().parent
HOOKS_DIR = AGY_DIR / "hooks"
CLAUDE_HOOKS_DIR = AGY_DIR.parent / "claude" / "hooks"
QUILL_SOURCE = AGY_DIR.parent / "claude" / "output-styles" / "quill.md"
RULES_FILE = AGY_DIR / "rules" / "AGENTS.md"
CLAUDE_RULES = AGY_DIR.parent / "claude" / "CLAUDE.md"
SHARED_RULES = AGY_DIR.parent / "RULES.md"
DIFF_REVIEWER_AGENT = AGY_DIR / "agents" / "diff-reviewer.md"
HOOKS_JSON = AGY_DIR / "hooks.json"
PLUGIN_JSON = AGY_DIR / "plugin.json"

ENV_SCRUB = (
    "BASH_ENV",
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
)


def _isolated_env(home: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in ENV_SCRUB}
    env["HOME"] = str(home)
    env["XDG_CACHE_HOME"] = str(home / ".cache")
    return env


def _run_hook(
    script: Path,
    payload: dict | str,
    *args: str,
    home: Path,
) -> tuple[dict, str]:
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
    return json.loads(res.stdout), res.stderr


def test_plugin_manifest_rules_and_agent_definition() -> None:
    manifest = json.loads(PLUGIN_JSON.read_text(encoding="utf-8"))
    assert manifest["name"] == "chris-flow"
    own = RULES_FILE.stat().st_size
    included = _included(RULES_FILE.read_text(encoding="utf-8"))
    size = own + sum(path.stat().st_size for path in included)
    assert own > 1000, f"AGENTS.md is only {own} bytes"
    assert size < 24_000, f"AGENTS.md and its includes, {size} bytes, exceed 24,000"

    rules_text = RULES_FILE.read_text(encoding="utf-8")
    assert "implement/SKILL.md" in rules_text
    assert "/multi-axis-code-review" in rules_text
    assert "implement/fix-check.sh" in rules_text

    agent_text = DIFF_REVIEWER_AGENT.read_text(encoding="utf-8")
    assert "name: diff-reviewer" in agent_text
    assert "subagent: true" in agent_text
    assert "mainAgent: false" in agent_text
    assert "edit_file" not in agent_text.split("---", 2)[1]


# The rules both harnesses share live once, in SHARED_RULES, and the Quill voice
# once, in QUILL_SOURCE; the agy file imports both and restates neither.
REPO_PREFIX = "/home/caneff/.agents/skills/"
CLAUDE_IMPORT = "@/home/caneff/.agents/skills/flow/RULES.md"
AGY_INCLUDE = re.compile(r"^@\[[^\]]+\]\(([^)]+)\)$", re.MULTILINE)
# Names of a tool or guard one harness has and the other does not.
HARNESS_ONLY_WORDS = (
    "Agent call",
    "agent-model guard",
    "background-job guard",
    "invoke_subagent",
)
VOICE_MARKER = "These rules govern conversational prose only"


def _in_tree(target: str) -> Path:
    """An include target as a path: under this repo's prefix, the same file in
    this tree; anywhere else (the vault), as written."""
    if target.startswith(REPO_PREFIX):
        return REPO_ROOT / target[len(REPO_PREFIX) :]
    return Path(target)


def _included(agy: str) -> list[Path]:
    """The files of this repo the agy rules text includes, as paths in this tree."""
    return [_in_tree(t) for t in AGY_INCLUDE.findall(agy) if t.startswith(REPO_PREFIX)]


def _flat(text: str) -> str:
    """The whole text on one line, bullet markers and bold dropped, whitespace
    collapsed, so a re-wrapped or re-bolded copy still matches."""
    lines = (re.sub(r"^- ", "", line.strip()) for line in text.splitlines())
    return " ".join(" ".join(lines).replace("**", "").split())


def _sentences(text: str) -> list[str]:
    """Each sentence of five words or more outside headings and comments."""
    text = re.sub(r"<!--.*?-->", " ", text, flags=re.DOTALL)
    body = "\n".join(line for line in text.splitlines() if not line.startswith("#"))
    return [s for s in re.split(r"(?<=[.!?])\s+", _flat(body)) if len(s.split()) >= 5]


def test_both_harnesses_import_the_shared_rules_and_restate_none() -> None:
    shared = SHARED_RULES.read_text(encoding="utf-8")
    assert "# Hard rules" in shared and len(_sentences(shared)) > 30, (
        "flow/RULES.md no longer carries the shared rules"
    )
    for word in HARNESS_ONLY_WORDS:
        assert word not in shared, f"flow/RULES.md names a one-harness tool: {word!r}"

    claude = CLAUDE_RULES.read_text(encoding="utf-8")
    assert claude.splitlines().count(CLAUDE_IMPORT) == 1, (
        f"CLAUDE.md does not import the shared rules as a bare {CLAUDE_IMPORT!r} line"
    )
    agy = RULES_FILE.read_text(encoding="utf-8")
    included = _included(agy)
    assert included.count(SHARED_RULES) == 1, (
        f"agy rules do not include flow/RULES.md exactly once: {included}"
    )

    for name, text in (("CLAUDE.md", claude), ("agy AGENTS.md", agy)):
        flat = _flat(text)
        restated = [s for s in _sentences(shared) if s in flat]
        assert not restated, f"{name} restates shared rules: {restated}"


def test_agy_rules_import_the_quill_voice_and_restate_none() -> None:
    quill = QUILL_SOURCE.read_text(encoding="utf-8")
    assert VOICE_MARKER in quill, "quill.md no longer carries the voice"
    voice = quill[quill.index(VOICE_MARKER) :]
    assert len(_sentences(voice)) > 30, "quill.md no longer carries the voice"

    agy = RULES_FILE.read_text(encoding="utf-8")
    included = _included(agy)
    assert included.count(QUILL_SOURCE) == 1, (
        f"agy rules do not include quill.md exactly once: {included}"
    )

    flat = _flat(agy)
    restated = [s for s in _sentences(voice) if s in flat]
    assert not restated, f"agy AGENTS.md restates Quill rules: {restated}"


# Phrases the Antigravity backend is known to refuse in a prompt; it answers every
# model with HTTP 429 "model unavailable" while quota is left (reference note, § 8).
REFUSED_PHRASES = ("You are Claude Code",)


def _loaded_rules() -> tuple[dict[str, str], list[str]]:
    """Every file of the text `agy` loads as rules, keyed by name: AGENTS.md and
    each file it includes, followed through the @[NAME](path) lines. A file under
    this repo's prefix is read from this tree; one outside it (the vault) is read
    when it exists and is named in the second result when it does not."""
    texts: dict[str, str] = {}
    skipped: list[str] = []
    pending = [RULES_FILE]
    while pending:
        path = pending.pop()
        if str(path) in texts:
            continue
        if not path.exists():
            skipped.append(str(path))
            continue
        text = path.read_text(encoding="utf-8")
        texts[str(path)] = text
        pending.extend(_in_tree(t) for t in AGY_INCLUDE.findall(text))
    return texts, skipped


def test_agy_rules_hold_no_phrase_the_backend_refuses() -> None:
    texts, skipped = _loaded_rules()
    assert str(RULES_FILE) in texts and str(QUILL_SOURCE) in texts, (
        f"the guard did not reach AGENTS.md and quill.md: {sorted(texts)}"
    )
    for name in skipped:
        warnings.warn(
            f"agy rules guard skipped a missing include: {name}", stacklevel=2
        )
    hits = [
        (name, phrase)
        for name, text in texts.items()
        for phrase in REFUSED_PHRASES
        if phrase.lower() in re.sub(r"[`*_>]", "", _flat(text)).lower()
    ]
    assert not hits, (
        f"agy rules hold a phrase the backend rejects as 'model unavailable': {hits}; "
        "see docs/research/agy-headless-cli-reference.md, section 8"
    )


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


def _argv(command: str) -> list[str]:
    """A hook command's words, less a guard's `|| printf` fallback."""
    return command.split(" || ")[0].split()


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
    git_cmd = _argv(git_pre[0]["hooks"][0]["command"])
    assert "--fail-closed" in git_cmd
    assert git_cmd[-1] == "block-dangerous-git.sh"

    footguns_pre = hooks_cfg["footguns"]["PreToolUse"]
    assert footguns_pre[0]["matcher"] == "run_command"
    footguns_cmd = _argv(footguns_pre[0]["hooks"][0]["command"])
    assert footguns_cmd[-1] == "block-footguns.sh"
    assert "--fail-closed" in footguns_cmd

    hazards_pre = hooks_cfg["host-hazards"]["PreToolUse"]
    assert hazards_pre[0]["matcher"] == "run_command"
    hazards_cmd = _argv(hazards_pre[0]["hooks"][0]["command"])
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
                    parts = _argv(handler["command"])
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


def test_claude_adapter_denies_dangerous_git_and_passes_benign(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    env = _isolated_env(tmp_path)
    subprocess.run(["git", "init", "-q", str(repo)], env=env, check=True)
    adapter = HOOKS_DIR / "claude_hook_adapter.py"

    blocked, _ = _run_hook(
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

    safe, _ = _run_hook(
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
        out, _ = _run_hook(
            adapter,
            payload,
            "pre",
            "--fail-closed",
            "block-dangerous-git.sh",
            home=tmp_path,
        )
        assert out["decision"] == "deny", f"expected deny for {payload!r}, got {out}"
        assert out.get("reason")

    missing_script, _ = _run_hook(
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
    out, _ = _run_hook(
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

    # Exercise main(["post", ...]) -> _run_post with a stub script to witness execution.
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

    # Erroring tool calls skip post hooks without running the script.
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
    out, err = _run_hook(
        HOOKS_DIR / "claude_hook_adapter.py",
        payload,
        "pre",
        "block-footguns.sh",
        home=tmp_path,
    )
    assert out == {"decision": "allow"}
    assert "block-footguns.sh runs outside the agent's cwd" in err


def test_ask_host_hazards_blocks_hazards_and_malformed_inputs(tmp_path: Path) -> None:
    hook = HOOKS_DIR / "ask_host_hazards.py"
    for dangerous in (
        "./e2e.sh --main-monitor",
        "taskkill /IM obs64.exe /F",
        "taskkill /IM obs.exe /F",
        "powershell.exe -c 'Stop-Process -Name obs -Force'",
        "powershell.exe -c 'Stop-Process -Name obs64 -Force'",
        "powershell.exe -c 'Stop-Process -Name stream-rig -Force'",
        "powershell.exe -c 'Get-Process obs64 | Stop-Process -Force'",
    ):
        out, _ = _run_hook(
            hook,
            {"toolCall": {"name": "run_command", "args": {"CommandLine": dangerous}}},
            home=tmp_path,
        )
        assert out["decision"] == "force_ask", f"expected force_ask for {dangerous!r}"

    for malformed in ("", "{bad-json", "null", "[]", {"toolCall": {"args": {}}}):
        out, err = _run_hook(hook, malformed, home=tmp_path)
        assert out["decision"] == "deny", f"expected deny for {malformed!r}"
        assert out.get("reason")
        assert err.strip()

    for safe in (
        "./e2e.sh --only penpa",
        "git status",
    ):
        out, _ = _run_hook(
            hook,
            {"toolCall": {"name": "run_command", "args": {"CommandLine": safe}}},
            home=tmp_path,
        )
        assert out == {"decision": "allow"}, f"expected allow for {safe!r}"


WORKER_BRIEF = '/implement 42 --tier heavy --controller "drain"'


def _step(source: str, kind: str, content: str) -> dict:
    return {"source": source, "type": kind, "content": content}


def _write_transcript(path: Path, *steps: dict) -> None:
    path.write_text("".join(json.dumps(s) + "\n" for s in steps), encoding="utf-8")


@pytest.mark.parametrize(
    ("payload", "logged"),
    [
        ("", "empty-stdin"),
        ({"cwd": "/no/such/dir"}, "no-termination-reason"),
        (
            {
                "cwd": "/no/such/dir",
                "terminationReason": "NO_TOOL_CALL",
                "transcriptPath": "/no/such/transcript.jsonl",
            },
            "transcript-unreadable",
        ),
    ],
)
def test_worker_dirty_stop_names_what_it_could_not_read(
    tmp_path: Path, payload: dict | str, logged: str
) -> None:
    out, err = _run_hook(HOOKS_DIR / "worker_dirty_stop.py", payload, home=tmp_path)
    assert out == {}
    log = (tmp_path / ".gemini" / "worker-dirty-stop.log").read_text(encoding="utf-8")
    assert logged in log
    assert err.strip()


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
    clean, _ = _run_hook(
        hook,
        {
            "cwd": str(wt),
            "terminationReason": "NO_TOOL_CALL",
            "lastUserInput": WORKER_BRIEF,
            "continuationActive": False,
        },
        home=tmp_path,
    )
    assert clean == {}

    # Dirty worktree forces continuation with the exit-1 uncommitted-work message.
    (wt / "a.txt").write_text("dirty\n", encoding="utf-8")
    dirty, _ = _run_hook(
        hook,
        {
            "cwd": str(wt),
            "terminationReason": "NO_TOOL_CALL",
            "lastUserInput": WORKER_BRIEF,
            "continuationActive": False,
        },
        home=tmp_path,
    )
    assert dirty["decision"] == "continue"
    assert "uncommitted work" in dirty["reason"]
    assert "a.txt" in dirty["reason"]

    # Second consecutive stop passes and logs under the isolated scratch HOME.
    looped, _ = _run_hook(
        hook,
        {
            "cwd": str(wt),
            "terminationReason": "NO_TOOL_CALL",
            "lastUserInput": WORKER_BRIEF,
            "continuationActive": True,
        },
        home=tmp_path,
    )
    assert looped == {}
    log_file = tmp_path / ".gemini" / "worker-dirty-stop.log"
    assert log_file.is_file()
    assert "passed-dirty" in log_file.read_text(encoding="utf-8")

    # A dirty linked worktree alone does not make a worker.
    bystander, _ = _run_hook(
        hook,
        {"cwd": str(wt), "terminationReason": "NO_TOOL_CALL"},
        home=tmp_path,
    )
    assert bystander == {}

    # Worker prompt with missing cwd forces continuation instead of silently passing.
    missing_cwd, _ = _run_hook(
        hook,
        {
            "cwd": str(tmp_path / "gone"),
            "terminationReason": "NO_TOOL_CALL",
            "continuationActive": False,
            "lastUserInput": '/implement 123 --controller "drain"',
        },
        home=tmp_path,
    )
    assert missing_cwd["decision"] == "continue"

    # Dirty primary checkout with non-worker prompt passes unless transcript has /implement.
    (primary / "a.txt").write_text("primary dirty\n", encoding="utf-8")
    non_worker, _ = _run_hook(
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

    transcript = tmp_path / "transcript.jsonl"
    brief = WORKER_BRIEF
    _write_transcript(
        transcript,
        _step("SYSTEM", "SYSTEM_MESSAGE", "a message"),
        _step(
            "USER_EXPLICIT",
            "USER_INPUT",
            f"<USER_REQUEST>\n{brief}\n</USER_REQUEST>",
        ),
    )
    turn2_worker, _ = _run_hook(
        hook,
        {
            "cwd": str(primary),
            "terminationReason": "NO_TOOL_CALL",
            "continuationActive": False,
            "lastUserInput": "continue",
            "transcriptPath": str(transcript),
        },
        home=tmp_path,
    )
    assert turn2_worker["decision"] == "continue"
    assert "uncommitted work" in turn2_worker["reason"]
    assert "send a corrected one naming the new sha" in turn2_worker["reason"]

    # A mention that is not the user's brief does not make a worker (#2392).
    for mention in (
        _step("MODEL", "VIEW_FILE", f"<USER_REQUEST>\n{brief}\n</USER_REQUEST>"),
        _step("SYSTEM", "SYSTEM_MESSAGE", brief),
        # One wrong field each, so each filter has its own witness.
        _step("SYSTEM", "USER_INPUT", brief),
        _step("USER_EXPLICIT", "SYSTEM_MESSAGE", brief),
        _step("USER_EXPLICIT", "USER_INPUT", "should I run /implement 42 later?"),
        _step("USER_EXPLICIT", "USER_INPUT", "/implement 42"),
        _step("USER_EXPLICIT", "USER_INPUT", f"should I run {brief} later?"),
        _step("USER_EXPLICIT", "USER_INPUT", '/implement next --controller "x"'),
        _step(
            "USER_EXPLICIT",
            "USER_INPUT",
            '<USER_REQUEST>\n/implement 42\n</USER_REQUEST>\n--controller "x"',
        ),
    ):
        _write_transcript(transcript, mention)
        passed, _ = _run_hook(
            hook,
            {
                "cwd": str(primary),
                "terminationReason": "NO_TOOL_CALL",
                "lastUserInput": "thanks, done",
                "transcriptPath": str(transcript),
            },
            home=tmp_path,
        )
        assert passed == {}, f"{mention} read as a worker brief"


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

    monkeypatch.setattr(sys, "stdin", io.StringIO("{}"))
    assert session_start.main() == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out) == {}
    assert marker.read_text(encoding="utf-8").splitlines() == ["sync"]
    assert "backup-sync.sh exited 1: sync boom" in captured.err

    # Missing script logs loudly to stderr and still emits {}.
    sync_sh.unlink()
    backup_sh.unlink()
    monkeypatch.setattr(sys, "stdin", io.StringIO("{}"))
    assert session_start.main() == 0
    missing_cap = capsys.readouterr()
    assert json.loads(missing_cap.out) == {}
    assert "missing script" in missing_cap.err


# `agy` runs the tool call after any hook failure; only exit 0 with a `deny` blocks
# it (docs/research/agy-headless-cli-reference.md, section 9). So each guard's own
# hooks.json command is run here as `agy` runs it, `sh -c` from the plugin folder.
GUARDS = ("git-guard", "footguns", "host-hazards")


def _guard_handler(name: str) -> dict:
    cfg = json.loads(HOOKS_JSON.read_text(encoding="utf-8"))
    return cfg[name]["PreToolUse"][0]["hooks"][0]


def _plugin_copy(tmp_path: Path) -> Path:
    """This plugin beside the Claude hooks it wraps, copied where a test may break it."""
    flow = tmp_path / "flow"
    shutil.copytree(AGY_DIR, flow / "agy")
    shutil.copytree(CLAUDE_HOOKS_DIR, flow / "claude" / "hooks")
    return flow / "agy"


def _run_handler(
    command: str, plugin: Path, home: Path, command_line: str = "git status --short"
) -> subprocess.CompletedProcess:
    payload = {
        "toolCall": {"name": "run_command", "args": {"CommandLine": command_line}},
        "cwd": str(home),
    }
    return subprocess.run(
        ["sh", "-c", command],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        cwd=plugin,
        env=_isolated_env(home),
        timeout=30,
        check=False,
    )


def _assert_denies(res: subprocess.CompletedProcess, case: str) -> None:
    assert res.returncode == 0, f"{case}: exit {res.returncode}, which agy allows"
    out = json.loads(res.stdout)
    assert out["decision"] == "deny", f"{case}: {out}"
    assert "failed closed" in out["reason"], f"{case}: {out}"


BROKEN_GUARD = {
    "exits non-zero": "import sys\nsys.exit(1)\n",
    "prints malformed JSON": "print('{not json')\n",
    "prints nothing": "",
    "prints no decision": "print('{}')\n",
    "prints an unknown decision": 'print(\'{\\"decision\\": \\"maybe\\"}\')\n',
    "prints two answers": 'print(\'{\\"decision\\": \\"allow\\"}\\n{}\')\n',
    "denies and exits non-zero": 'import sys\nprint(\'{\\"decision\\": \\"deny\\"}\')\nsys.exit(3)\n',
    "runs past its time limit": "import subprocess\nsubprocess.run(['sleep', '5'])\nprint('{\\\"decision\\\": \\\"allow\\\"}')\n",
    "does not parse": "def (\n",
}


@pytest.mark.parametrize("name", GUARDS)
@pytest.mark.parametrize("case", BROKEN_GUARD)
def test_every_guard_denies_when_it_fails(tmp_path: Path, name: str, case: str) -> None:
    plugin = _plugin_copy(tmp_path)
    command = _guard_handler(name)["command"]
    script = re.search(r"\./(hooks/\w+\.py)", command).group(1)
    (plugin / script).write_text(BROKEN_GUARD[case], encoding="utf-8")
    # One second stands in for the guard's limit, so the hang case stays short.
    command = re.sub(r"(guard\.sh) \d+", r"\1 1", command)
    _assert_denies(_run_handler(command, plugin, tmp_path), case)


@pytest.mark.parametrize("name", GUARDS)
def test_every_guard_denies_when_its_wrapper_is_missing(
    tmp_path: Path, name: str
) -> None:
    plugin = _plugin_copy(tmp_path)
    (plugin / "hooks" / "guard.sh").unlink()
    res = _run_handler(_guard_handler(name)["command"], plugin, tmp_path)
    _assert_denies(res, "missing guard.sh")


@pytest.mark.parametrize("name", GUARDS)
def test_every_healthy_guard_allows_a_benign_command(tmp_path: Path, name: str) -> None:
    res = _run_handler(_guard_handler(name)["command"], AGY_DIR, tmp_path)
    assert json.loads(res.stdout) == {"decision": "allow"}, res.stderr


@pytest.mark.parametrize("name", GUARDS)
def test_guard_time_limits_nest_inside_the_agy_timeout(name: str) -> None:
    handler = _guard_handler(name)
    parts = _argv(handler["command"])
    limit = int(parts[parts.index("./hooks/guard.sh") + 1])
    # guard.sh kills one second after its limit; agy kills at `timeout` and allows.
    assert limit + 1 < handler["timeout"]
    if "--timeout" in parts:
        assert int(parts[parts.index("--timeout") + 1]) < limit


def test_the_git_guard_refuses_a_forced_removal_of_a_dirty_worktree(
    tmp_path: Path,
) -> None:
    """Through the command `hooks.json` wires, so an unwired guard fails it."""
    repo, worktree = tmp_path / "repo", tmp_path / "wt"
    env = _isolated_env(tmp_path)
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t.invalid"]
    subprocess.run(["git", "init", "-q", str(repo)], env=env, check=True)
    for args in (
        ["commit", "-q", "--allow-empty", "-m", "init"],
        ["worktree", "add", "-q", "--detach", str(worktree)],
    ):
        subprocess.run([*git, *args], env=env, check=True)
    (worktree / "untracked").write_text("work\n", encoding="utf-8")

    res = _run_handler(
        _guard_handler("git-guard")["command"],
        AGY_DIR,
        tmp_path,
        f"git -C {repo} worktree remove --force {worktree}",
    )
    out = json.loads(res.stdout)
    assert out["decision"] == "deny", out
    assert f"! git worktree remove --force {worktree}" in out["reason"], out


@pytest.mark.parametrize("footguns_py", [None, "import sys\n"])
def test_footguns_guard_that_did_not_run_denies(
    tmp_path: Path, footguns_py: str | None
) -> None:
    plugin = _plugin_copy(tmp_path)
    py = plugin.parent / "claude" / "hooks" / "block-footguns.py"
    if footguns_py is None:
        py.unlink()
    else:
        # The guard's own crash handler: a systemMessage and exit 0.
        py.write_text(
            'print(\'{\\"systemMessage\\": \\"guard did not run\\"}\')\n',
            encoding="utf-8",
        )
    res = _run_handler(_guard_handler("footguns")["command"], plugin, tmp_path)
    out = json.loads(res.stdout)
    assert out["decision"] == "deny", out
    assert "did not run" in out["reason"]


def test_the_background_wrapper_runs_after_every_other_pre_hook() -> None:
    """`agy` runs hooks in name order and a later hook sees an earlier one's
    `overwrite`, so a guard after the wrapper would read the wrapped command."""
    cfg = json.loads(HOOKS_JSON.read_text(encoding="utf-8"))
    pre = [name for name, spec in cfg.items() if "PreToolUse" in spec]
    assert max(pre) == "zz-wrap-background-jobs", sorted(pre)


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
    env = _isolated_env(tmp_path)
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
    out, _ = _run_hook(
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
        ("flag-masked-exit.sh", "bash tests/all.sh | tail -5", "Exit-status flag"),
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
    out, _ = _run_hook(
        HOOKS_DIR / "claude_hook_adapter.py",
        payload,
        "post",
        "warn-ci-download.sh",
        home=tmp_path,
    )
    assert out == {}
    texts = _injected(tmp_path)
    assert len(texts) == 1 and "downloads a tool on every run" in texts[0], texts


def test_the_wrapped_job_drops_the_memory_cap_where_there_is_no_user_bus(
    tmp_path: Path,
) -> None:
    """`agy` runs commands with no user systemd bus, where `job-run`'s default
    cap refuses the job (reference note, section 10)."""
    out = _pre(tmp_path, "wrap-background-jobs.sh", "sleep 30", IsDaemon=True)
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    # A uid with no /run/user directory stands in for the missing bus.
    for name, body in (("id", "echo 999999"), ("job-run", 'echo "$@"')):
        (stubs / name).write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        (stubs / name).chmod(0o755)
    env = _isolated_env(tmp_path)
    env["PATH"] = f"{stubs}{os.pathsep}{env['PATH']}"
    res = subprocess.run(
        ["bash", "-c", out["overwrite"]["CommandLine"]],
        capture_output=True,
        text=True,
        env=env,
        timeout=10,
        check=True,
    )
    assert res.stdout.startswith("--memory 0 --name "), res.stdout


def test_an_edit_that_names_no_file_is_said_to_be_unchecked(tmp_path: Path) -> None:
    """`sed_file` and the other edit tools' arguments were never seen."""
    payload = _agy_event(tmp_path, "")
    payload["toolCall"] = {"name": "sed_file", "args": {"Unknown": "x.yml"}}
    _run_hook(
        HOOKS_DIR / "claude_hook_adapter.py",
        payload,
        "post",
        "warn-ci-download.sh",
        home=tmp_path,
    )
    texts = _injected(tmp_path)
    assert len(texts) == 1 and "was not checked" in texts[0], texts

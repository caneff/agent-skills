"""Closing test of spec #3331: each acceptance criterion of its slices, driven through the hook,
command or module a session reaches, or through the slice's own sandbox test run again here.

Not covered by a green run: anything a human reads rather than a test asserts (whether a model
follows a skill's prose, whether a present `SKILL.md` instruction is also unambiguous) and the
harness behaviours around them (a hook denying a step, a worker spinning on no-op tool calls).
Also not here: `implement-dispatch` with no `flock` on PATH, which the Rust suite
`refusals::runs_with_no_flock_on_path` runs in the same seam; the net line count in the PR; and
the three "Live check after merge" items.
"""

import ast
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import fixture_identity
import pytest

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / "flow/claude/hooks/fast-forward-primary.sh"


def run(args, cwd=ROOT, stdin=None, **env):
    return subprocess.run(
        [str(a) for a in args],
        cwd=cwd,
        input=stdin,
        capture_output=True,
        text=True,
        env={**os.environ, **env},
    )


def git(cwd, *args):
    done = run(
        ["git", "-c", "init.defaultBranch=main", *args],
        cwd,
        GIT_CONFIG_GLOBAL="/dev/null",
        **fixture_identity.env("a", "a@example.invalid"),
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def behind_repo(base):
    """A primary checkout one commit behind its own origin."""
    base.mkdir()
    git(base, "init", "-q", "--bare", "origin.git")
    git(base, "clone", "-q", "origin.git", "primary")
    primary = base / "primary"
    git(primary, "commit", "-q", "--allow-empty", "-m", "one")
    git(primary, "push", "-q", "origin", "HEAD:main")
    git(primary, "remote", "set-head", "origin", "main")
    git(base, "clone", "-q", "origin.git", "other")
    git(base / "other", "commit", "-q", "--allow-empty", "-m", "two")
    git(base / "other", "push", "-q", "origin", "main")
    return primary


def pushed(cwd, command):
    event = {
        "hook_event_name": "PostToolUse",
        "tool_name": "Bash",
        "cwd": str(cwd),
        "tool_input": {"command": command},
        "tool_response": {"stderr": "To origin\n   a..b  HEAD -> main\n"},
    }
    done = run(["bash", HOOK], stdin=json.dumps(event))
    assert done.returncode == 0, done.stderr
    said = done.stdout.strip()
    return json.loads(said)["hookSpecificOutput"]["additionalContext"] if said else ""


@pytest.mark.parametrize(
    "form",
    [
        "{{ cd {b}; git push origin main; }}",
        "if true; then cd {b}; git push origin main; fi",
        "cd {b} && git push origin main",
    ],
)
def test_3332_a_push_never_syncs_another_repo(tmp_path, form):
    a, b = behind_repo(tmp_path / "a"), behind_repo(tmp_path / "b")
    heads = git(a, "rev-parse", "HEAD"), git(b, "rev-parse", "HEAD")
    said = pushed(a, form.format(b=b))
    assert git(a, "rev-parse", "HEAD") == heads[0], said
    synced = git(b, "rev-parse", "HEAD") != heads[1]
    assert synced or "could not parse" in said, said


@pytest.mark.parametrize(
    "command",
    [
        "X=0 git push origin main",
        "time git push origin main",
        "if git push origin main; then :; fi",
        "x=$(git push origin main)",
    ],
)
def test_3332_a_prefixed_push_gives_one_line(tmp_path, command):
    said = pushed(behind_repo(tmp_path / "a"), command)
    assert said.count("fast-forward-primary:") == 1, said


def test_3333_resume_reads_run_files_by_whose_they_are(tmp_path):
    cache, repo = tmp_path / "cache", behind_repo(tmp_path / "a")
    cache.mkdir()
    env = {"SPEC_RUN_CACHE_DIR": str(cache)}
    runfile = ROOT / "implement-spec/runfile.py"
    assert run([sys.executable, runfile, "start", "r1", "--repo", repo], **env).stdout
    (repo / ".claude/worktrees/agent-a1").mkdir(parents=True)
    clump = ["clump", "r1", "--tickets", "7", "--agent", "a1"]
    done = run([sys.executable, runfile, *clump], **env)
    assert done.returncode == 0, done.stderr
    stored = json.loads((cache / "r1.json").read_text())
    stored["controller"] = "old-controller"
    (cache / "r1.json").write_text(json.dumps(stored))
    (cache / "r1.json.lock").unlink()
    (cache / "mine.json").write_text(json.dumps({"run_id": "mine", "repo": str(repo)}))
    (cache / "theirs.json").write_text('{"run_id": "theirs", "repo": "/elsewhere"}')
    (cache / "tool.json").write_text("[")
    out = run([sys.executable, runfile, "resume", "--repo", repo], **env).stdout
    assert "subagent   a1  #7" in out, out
    assert "unreadable   mine.json" in out and "theirs" not in out, out
    assert "owner unknown   tool.json" in out, out


def slice_tests(*nodes):
    """The slice's own sandbox tests, each run again: a node that is gone fails the run."""
    return run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *nodes])


def test_3334_the_hand_over_comment_names_each_prompt_restart_and_rerun():
    done = slice_tests(
        "drain/drain_work_test.py::test_the_comment_says_the_idle_worker_was_resumed",
        "drain/drain_work_test.py::test_the_comment_says_the_failed_checks_were_rerun",
        "drain/drain_host_test.py::test_a_host_lost_a_second_time_is_a_failed_build",
    )
    assert done.returncode == 0, done.stdout + done.stderr


def test_3335_audits_record_the_real_failure_on_both_backends():
    done = slice_tests(
        "all-audits/sweep_record_test.py::test_record_names_exit_137_for_a_claude_audit",
        "all-audits/agy_only_test.py::test_an_agy_audit_exiting_137_is_indexed_with_that_reason",
        "error-handling/shell_audit_test.py::test_a_missing_pinned_shellcheck_fails_the_audit_naming_uv_sync",
    )
    assert done.returncode == 0, done.stdout + done.stderr


def tracked(*patterns):
    return git(ROOT, "ls-files", *patterns).splitlines()


def imported(path):
    for node in ast.walk(ast.parse((ROOT / path).read_text())):
        if isinstance(node, ast.Import):
            yield from (a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            yield node.module


def test_3335_no_audit_skill_imports_from_tests():
    test_modules = {Path(p).stem for p in tracked("tests/*.py")}
    audits = {p.split("/")[0] for p in tracked("*/audit.py", "*/*_audit.py")}
    assert "error-handling" in audits, audits
    bad = [
        (path, name)
        for path in tracked(*[f"{a}/*.py" for a in audits - {"tests"}])
        if not path.endswith("_test.py")
        for name in imported(path)
        if name in test_modules
    ]
    assert bad == []


def test_3336_the_report_has_no_dollar_columns_and_counts_stored_verification_rows(
    tmp_path,
):
    row = {
        "row_id": "v1",
        "repo": "skills",
        "ticket": 1,
        "type": "verification",
        "round": 1,
        "findings": [],
        "status": {"fields": {"findings": {"status": "known"}}},
        "cost": {"tokens": {"status": "unknown", "reason": "n/a"}},
    }
    ledger = tmp_path / "ledger.jsonl"
    ledger.write_text(json.dumps(row) + "\n")
    cli = [sys.executable, ROOT / "multi-axis-code-review/review_ledger.py"]
    cli += ["report", "--ledger", ledger, "--format", "json"]
    done = run(cli, HOME=str(tmp_path))
    assert done.returncode == 0, done.stderr
    types = {t["type"]: t for t in json.loads(done.stdout)["types"]}
    assert types["verification"]["unknown_cost_rows"] == 1, done.stdout
    assert "dollars" not in done.stdout, done.stdout
    for flag in ("--prices", "--weights", "--split"):
        assert run([*cli, flag, "x"], HOME=str(tmp_path)).returncode == 2, flag


def test_3337_only_implement_spec_imports_the_ticket_writer():
    done = slice_tests(
        "implement-spec/closing_ticket_test.py::test_only_implement_spec_imports_the_ticket_writer",
        "implement-spec/closing_ticket_declaration_test.py",
        "drain/drain_spec_test.py::test_a_one_slice_spec_lands_on_main_with_its_closing_check_and_closes",
    )
    assert done.returncode == 0, done.stdout + done.stderr


@pytest.mark.parametrize(
    ("windows", "cell"),
    [
        (
            {"seven_day": (42.1, 2 * 86400), "five_hour": (12.9, 3 * 3600)},
            "42% 2d · 12% 3h",
        ),
        ({"five_hour": (7, 3600)}, "7% 1h"),
        ({}, ""),
    ],
    ids=["full", "partial", "empty"],
)
def test_3338_the_usage_cell(tmp_path, windows, cell):
    now = time.time()
    limits = {
        k: {"used_percentage": pct, "resets_at": now + left + 600}
        for k, (pct, left) in windows.items()
    }
    session = {"cwd": str(tmp_path), "rate_limits": limits}
    script = ROOT / "flow/ccstatusline-table/table-statusline.py"
    done = run([sys.executable, script], stdin=json.dumps(session), HOME=str(tmp_path))
    assert done.returncode == 0, done.stderr
    assert (cell in done.stdout) if cell else ("%" not in done.stdout), done.stdout


def test_3338_an_unread_gemini_figure_raises():
    done = slice_tests(
        "implement/gemini_usage_gate_test.py::test_a_malformed_live_reading_raises_and_never_returns_none",
        "implement/gemini_usage_gate_test.py::test_a_failed_live_read_raises_and_leaves_the_cache_alone",
    )
    assert done.returncode == 0, done.stdout + done.stderr


DELETED = [
    "automode-entry",
    "issue-counts",
    "repo-hygiene",
    "repo_hygiene",
    "session-retro",
    "setup-python-deep-modules",
    "extract-coding-standards",
    "run_summary",
    "count_automode_denials_test",
    "usage-segment",
]


def test_3339_nothing_still_names_a_deleted_tool():
    kept = [":!docs/research", ":!.out-of-scope", ":!.audit-ignore.md"]
    kept.append(":!tests/spec_3331_e2e_test.py")
    done = run(["git", "grep", "-nE", "|".join(DELETED), "--", ".", *kept])
    assert done.returncode == 1, done.stdout
    assert (done.stdout, done.stderr) == ("", ""), done.stderr


def test_3339_a_gate_fixture_writes_no_real_run_record():
    done = run(["bash", ROOT / "tests/wall-summary.test.sh"])
    assert done.returncode == 0, done.stdout + done.stderr
    assert "ok   no flow/install.sh under the repo root" in done.stdout, done.stdout

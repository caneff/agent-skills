"""`flow/harness_cost.py` through its command line, over fixture transcripts, a
fixture repo and a `gh` that answers from a file."""

import json
import os
import subprocess
import sys
from pathlib import Path

import fixture_identity
import pytest

SCRIPT = Path(__file__).resolve().parent / "harness_cost.py"
HOOKS = "flow/claude/hooks"


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def commit(repo, subject, date, files):
    for name, text in files.items():
        write(repo / name, text)
    env = {**os.environ, **fixture_identity.env(), "GIT_CONFIG_GLOBAL": os.devnull}
    env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = f"{date}T12:00:00Z"
    for args in (["add", "-A"], ["commit", "-qm", subject]):
        subprocess.run(["git", "-C", str(repo), *args], check=True, env=env)


def settings():
    def entry(name):
        return {"type": "command", "command": f"bash /x/{HOOKS}/{name}"}

    pre = [{"matcher": "Bash", "hooks": [entry("guard.sh"), entry("flag.sh")]}]
    post = [{"matcher": "Bash", "hooks": [entry("after.sh")]}]
    return json.dumps({"hooks": {"PreToolUse": pre, "PostToolUse": post}})


@pytest.fixture
def repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull}
    subprocess.run(["git", "init", "-q", str(repo)], check=True, env=env)
    commit(
        repo,
        "add the hooks",
        "2026-11-01",
        {
            "flow/claude/settings.json": settings(),
            f"{HOOKS}/guard.sh": '. "$d/guard-lib.sh"\n',
            f"{HOOKS}/guard-lib.sh": "exit 2\n",
            f"{HOOKS}/guard.test.sh": "x\n",
            f"{HOOKS}/flag.sh": 'echo "Masked exit status (#1): $1"\n',
            f"{HOOKS}/after.sh": "x\n",
            "test-audit/SKILL.md": "x\n",
            "tests/all.sh": "echo gate/one.test.sh\n",
            "gate/one.test.sh": "x\n",
            "docs/agents/friction-log.md": "# Friction log\n",
        },
    )
    commit(
        repo,
        "fix: guard library",
        "2026-12-03",
        {f"{HOOKS}/guard-lib.sh": "exit 2 # y\n"},
    )
    commit(
        repo,
        "widen the guard",
        "2026-12-04",
        {f"{HOOKS}/guard.sh": '. "$d/guard-lib.sh"\nz\n'},
    )
    commit(repo, "fix the gate", "2026-12-04", {"gate/one.test.sh": "y\n"})
    commit(repo, "audit prose", "2026-12-05", {"test-audit/SKILL.md": "y\n"})
    commit(
        repo,
        "friction: two lines",
        "2026-12-06",
        {
            "docs/agents/friction-log.md": "# Friction log\n\n"
            "- 2026-11-01, r: guard.sh refused something old.\n"
            "- 2026-12-02, r: guard.sh refused a push,\n"
            "  then test-audit reported it. Cost: a turn.\n"
            "- 2026-12-09, r: vanguard is not the hook.\n"
        },
    )
    return repo


def record(ts, content, kind="user", uid=None):
    message = {"content": content}
    return json.dumps({"type": kind, "uuid": uid, "timestamp": ts, "message": message})


def refusal(ts, tool_id, command, reason, hook="guard.sh"):
    where = f"[bash /x/{HOOKS}/{hook}]: " if hook else ""
    use = {"type": "tool_use", "id": tool_id, "input": {"command": command}}
    result = {
        "type": "tool_result",
        "tool_use_id": tool_id,
        "is_error": True,
        "content": f"PreToolUse:Bash hook error: {where}{reason}",
    }
    return record(ts, [use], "assistant") + "\n" + record(ts, [result]) + "\n"


def pushes(tool_id, ts, command):
    reason = f"BLOCKED: '{command}' pushes, and this guard cannot tell where to (a cd). Do X."
    return refusal(ts, tool_id, command, reason)


@pytest.fixture
def projects(tmp_path):
    projects = tmp_path / "projects"
    one = pushes("t1", "2026-12-02T01:00:00Z", "git push 'a b' x")
    typed = "<command-message>test-audit</command-message>\n<command-name>/test-audit</command-name>"
    write(
        projects / "p" / "a.jsonl",
        one
        + pushes("t2", "2026-12-03T01:00:00Z", "cd q && git push")
        + pushes("t3", "2026-11-30T23:59:59Z", "git push")
        + refusal(
            "2026-12-04T01:00:00Z",
            "t4",
            "pytest | tail",
            "Masked exit status (#1): piped.",
            hook=None,
        )
        + record("2026-12-05T01:00:00Z", typed, uid="u1")
        + "\n",
    )
    # The same records again, as a resumed session's copy holds them.
    write(
        projects / "p" / "s" / "subagents" / "b.jsonl",
        one + record("2026-12-05T01:00:00Z", typed, uid="u1") + "\n",
    )
    return projects


def issue(number, state, reason, line):
    return {
        "number": number,
        "state": state,
        "state_reason": reason,
        "body": f"Text.\n\nFiled from: {line}\n",
    }


ISSUES = {
    "total_count": 4,
    "incomplete_results": False,
    "items": [
        issue(1, "closed", "completed", "/test-audit run, 2026-12-05."),
        issue(2, "closed", "not_planned", "test-audit sweep."),
        issue(3, "open", None, "test-audit sweep."),
        issue(4, "open", None, "conversation."),
    ],
}


@pytest.fixture
def gh(tmp_path):
    """A `gh` that prints `answer.json`, or fails when there is none."""
    bin_dir = tmp_path / "bin"
    answer = bin_dir / "answer.json"
    write(
        bin_dir / "gh",
        f'#!/bin/sh\n[ -f "{answer}" ] || {{ echo "API rate limit exceeded" >&2; exit 1; }}\n'
        f'cat "{answer}"\n',
    )
    (bin_dir / "gh").chmod(0o755)
    write(answer, json.dumps(ISSUES))
    return bin_dir


def run(repo, projects, gh, since="2026-12-01", until="2026-12-15"):
    env = {**os.environ, "PATH": f"{gh}:{os.environ['PATH']}"}
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    args = [sys.executable, str(SCRIPT), "--since", since, "--until", until]
    args += ["--repo", str(repo), "--projects", str(projects)]
    return subprocess.run(args, capture_output=True, text=True, env=env)


def row(out, component):
    """One table row as {column: cell}, read under the table's own header."""
    lines = out.splitlines()
    head = [x for x in lines if x.startswith("| component |")]
    body = [x for x in lines if x.startswith(f"| {component} |")]
    assert len(head) == 1 and len(body) == 1, out
    cells = [[c.strip() for c in x.strip("|").split("|")] for x in (head[0], body[0])]
    return dict(zip(*cells, strict=True))


def picked(out, component, *columns):
    cells = row(out, component)
    return [cells[c] for c in columns]


TICKETS = ("filed", "fixed", "wontfix", "open")


def test_a_hook_row_counts_blocks_commits_and_friction(repo, projects, gh):
    done = run(repo, projects, gh)
    assert done.returncode == 0, done.stderr
    columns = ("kind", "blocks", "runs", "commits (fix)", "friction")
    expected = ["hook", "2", "-", "2 (1)", "1"]
    assert picked(done.stdout, "guard.sh", *columns) == expected


def test_like_reasons_group_whatever_the_command(repo, projects, gh):
    out = run(repo, projects, gh).stdout
    assert "- 2 × pushes, and this guard cannot tell where to (a cd)\n" in out


def test_a_truncated_echo_of_part_of_the_command_is_removed(repo, projects, gh):
    echo = "rg -n 'a' b | head; rg -n x"
    command = f"cd /w && {echo} tests/all.sh"
    reason = f"BLOCKED: '{echo}' runs rg with no path: why. More."
    write(
        projects / "p" / "c.jsonl",
        refusal("2026-12-06T01:00:00Z", "t9", command, reason),
    )
    out = run(repo, projects, gh).stdout
    assert "- 1 × runs rg with no path: why\n" in out


def test_backticked_words_survive_and_backticked_commands_do_not(repo, projects, gh):
    reason = "Masked: `pytest` is piped into `tail`, after `rm a b`. More."
    write(
        projects / "p" / "c.jsonl",
        refusal("2026-12-06T01:00:00Z", "t9", "x", reason, hook="flag.sh"),
    )
    out = run(repo, projects, gh).stdout
    assert "- 1 × Masked: `pytest` is piped into `tail`, after `…`\n" in out


def test_a_deny_that_names_no_hook_goes_to_the_hook_holding_its_words(
    repo, projects, gh
):
    assert row(run(repo, projects, gh).stdout, "flag.sh")["blocks"] == "1"


def test_a_hook_that_cannot_refuse_shows_no_block_count(repo, projects, gh):
    assert row(run(repo, projects, gh).stdout, "after.sh")["blocks"] == "-"


def test_an_audit_row_shows_runs_and_ticket_outcomes(repo, projects, gh):
    out = run(repo, projects, gh).stdout
    columns = ("kind", "runs", *TICKETS, "commits (fix)", "friction")
    expected = ["audit", "1", "3", "1", "1", "1", "1 (0)", "1"]
    assert picked(out, "test-audit", *columns) == expected


def test_a_gate_suite_with_commits_has_a_row(repo, projects, gh):
    assert (
        row(run(repo, projects, gh).stdout, "gate/one.test.sh")["commits (fix)"]
        == "1 (1)"
    )


def test_a_quiet_gate_suite_is_only_counted(repo, projects, gh):
    commit(repo, "add a suite", "2026-12-07", {"gate/one.test.sh": "z\n"})
    out = run(repo, projects, gh, since="2026-12-05").stdout
    assert "| gate/one.test.sh |" not in out
    assert (
        "1 gate suites had under 5 commits, none fix-like, and no friction entry" in out
    )


def test_a_failed_github_search_is_never_a_zero_count(repo, projects, gh):
    (gh / "answer.json").unlink()
    done = run(repo, projects, gh)
    assert done.returncode == 0, done.stderr
    assert picked(done.stdout, "test-audit", *TICKETS) == ["?", "?", "?", "?"]
    assert "ticket counts unavailable: API rate limit exceeded" in done.stdout


def test_a_short_github_search_is_marked_partial(repo, projects, gh):
    write(gh / "answer.json", json.dumps({**ISSUES, "incomplete_results": True}))
    out = run(repo, projects, gh).stdout
    assert picked(out, "test-audit", *TICKETS) == ["≥3", "≥1", "≥1", "≥1"]
    assert "ticket counts are partial" in out


def test_an_empty_window_says_so_and_fails(repo, projects, gh):
    done = run(repo, projects, gh, since="2026-10-01", until="2026-10-02")
    assert done.returncode == 1
    assert done.stdout == (
        "harness-cost: no transcript records from 2026-10-01 to 2026-10-02; "
        "nothing to report.\n"
    )


def test_a_gate_suite_with_many_plain_commits_is_listed(repo, projects, gh):
    for n in range(5):
        commit(repo, f"edit {n}", "2026-12-07", {"gate/one.test.sh": f"{n}\n"})
    out = run(repo, projects, gh, since="2026-12-05").stdout
    assert row(out, "gate/one.test.sh")["commits (fix)"] == "5 (0)"


def test_a_missing_transcript_directory_is_named(repo, tmp_path, gh):
    done = run(repo, tmp_path / "nowhere", gh)
    assert done.returncode == 2
    assert f"no transcript directory at {tmp_path / 'nowhere'}" in done.stderr


def test_a_closed_ticket_with_no_close_reason_is_not_fixed(repo, projects, gh):
    items = [issue(1, "closed", None, "test-audit sweep.")]
    write(gh / "answer.json", json.dumps({**ISSUES, "total_count": 1, "items": items}))
    out = run(repo, projects, gh).stdout
    assert picked(out, "test-audit", *TICKETS) == ["1", "0", "0", "0"]


def test_fewer_results_than_github_found_is_partial(repo, projects, gh):
    write(gh / "answer.json", json.dumps({**ISSUES, "total_count": 500}))
    out = run(repo, projects, gh).stdout
    assert row(out, "test-audit")["filed"].startswith("≥")
    assert "results fetched" in out


def test_a_window_with_nothing_recognised_reads_unknown_not_zero(repo, projects, gh):
    for path in projects.rglob("*.jsonl"):
        path.write_text(record("2026-12-02T01:00:00Z", "hello") + "\n")
    done = run(repo, projects, gh)
    assert done.returncode == 0, done.stderr
    assert row(done.stdout, "guard.sh")["blocks"] == "?"
    assert row(done.stdout, "test-audit")["runs"] == "?"
    assert "No PreToolUse refusal was recognised" in done.stdout


def test_a_hook_that_never_denies_shows_no_block_count(repo, projects, gh):
    commit(repo, "teach only", "2026-11-02", {f"{HOOKS}/flag.sh": "echo hi\n"})
    write(projects / "p" / "a.jsonl", pushes("t1", "2026-12-02T01:00:00Z", "x"))
    (projects / "p" / "s" / "subagents" / "b.jsonl").unlink()
    assert row(run(repo, projects, gh).stdout, "flag.sh")["blocks"] == "-"


def test_a_deny_two_hooks_could_have_said_is_not_named(repo, projects, gh):
    words = 'echo "Masked exit status (#1): x"\nexit 2\n'
    commit(repo, "same words", "2026-11-02", {f"{HOOKS}/guard.sh": words})
    out = run(repo, projects, gh).stdout
    assert row(out, "(hook not named)")["blocks"] == "1"


def test_a_hook_is_not_charged_for_another_hooks_own_files(repo, projects, gh):
    commit(
        repo,
        "flag calls the guard",
        "2026-11-02",
        {
            f"{HOOKS}/flag.sh": "python3 guard.py\n",
            f"{HOOKS}/guard.py": "x\n",
        },
    )
    commit(repo, "guard code", "2026-12-08", {f"{HOOKS}/guard.py": "y\n"})
    out = run(repo, projects, gh).stdout
    assert row(out, "flag.sh")["commits (fix)"] == "0 (0)"


def test_the_checks_a_hook_passes_on_are_its_own(repo, projects, gh):
    commit(
        repo,
        "pass on the tool's refusal",
        "2026-11-02",
        {
            f"{HOOKS}/flag.sh": 'r=$(tool --check x)\npermissionDecision "$r"\n',
            "flow/bin/tool-checks.sh": "this script polls and is refused\n",
        },
    )
    commit(
        repo,
        "a check",
        "2026-12-08",
        {"flow/bin/tool-checks.sh": "this script polls and is refused!\n"},
    )
    reason = "this script polls and is refused."
    write(
        projects / "p" / "c.jsonl",
        refusal("2026-12-06T01:00:00Z", "t9", "x", reason, hook=None),
    )
    out = run(repo, projects, gh).stdout
    assert picked(out, "flag.sh", "blocks", "commits (fix)") == ["1", "1 (0)"]


def test_a_quoted_command_with_no_tool_call_is_still_removed(repo, projects, gh):
    result = {
        "type": "tool_result",
        "tool_use_id": "t9",
        "is_error": True,
        "content": "PreToolUse:Bash hook error: [/x/guard.sh]: BLOCKED: 'a b' stops here.",
    }
    write(projects / "p" / "c.jsonl", record("2026-12-06T01:00:00Z", [result]))
    assert "- 1 × stops here\n" in run(repo, projects, gh).stdout


def test_quoted_text_is_neither_a_refusal_nor_a_run(repo, projects, gh):
    result = {
        "type": "tool_result",
        "tool_use_id": "t9",
        "content": "PreToolUse:Bash hook error: [/x/guard.sh]: BLOCKED: read from a log.",
    }
    quoted = "look: <command-name>/test-audit</command-name>"
    write(
        projects / "p" / "c.jsonl",
        record("2026-12-06T01:00:00Z", [result])
        + "\n"
        + record("2026-12-06T01:00:00Z", quoted, uid="u9"),
    )
    out = run(repo, projects, gh).stdout
    assert row(out, "guard.sh")["blocks"] == "2"
    assert row(out, "test-audit")["runs"] == "1"


def test_a_suite_label_with_no_path_is_named_not_dropped(repo, projects, gh):
    commit(repo, "odd label", "2026-11-02", {"tests/all.sh": "echo no/such.sh\n"})
    done = run(repo, projects, gh)
    assert done.returncode == 2
    assert "names no file or folder: no/such.sh" in done.stderr

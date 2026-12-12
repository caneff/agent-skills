"""`retro.py`, run as the skill runs it: a transcript tree in, a rendering and
friction-log lines out."""

import json
import re
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).with_name("retro.py")
CATEGORIES = [
    "navigation-pointers",
    "automated-checks",
    "coding-standards",
    "instruction-size",
    "tool-economy",
    "no-op-instructions",
    "information-access",
]


def retro(*args):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *map(str, args)],
        capture_output=True,
        text=True,
    )


def record(kind, content, **extra):
    return {"type": kind, "message": {"role": kind, "content": content}, **extra}


def write_jsonl(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in records))


def session(tmp_path, sid="abc-123"):
    projects = tmp_path / "projects"
    main = projects / "-repo" / f"{sid}.jsonl"
    write_jsonl(
        main,
        [
            {"type": "mode", "mode": "x"},
            record("user", "find the config", cwd="/repo"),
            record(
                "assistant",
                [
                    {"type": "text", "text": "Looking."},
                    {
                        "type": "tool_use",
                        "id": "t1",
                        "name": "Bash",
                        "input": {"command": "grep -r config ."},
                    },
                ],
            ),
            record(
                "user",
                [
                    {
                        "type": "tool_result",
                        "tool_use_id": "t1",
                        "is_error": True,
                        "content": "boom " + "x" * 5000,
                    }
                ],
            ),
            {
                "type": "attachment",
                "attachment": {"type": "nested_memory", "content": "y" * 900},
            },
        ],
    )
    sub = main.with_suffix("") / "subagents"
    write_jsonl(
        sub / "agent-a1.jsonl",
        [record("assistant", [{"type": "text", "text": "sub-agent finding"}])],
    )
    (sub / "agent-a1.meta.json").write_text(
        json.dumps({"agentType": "Explore", "description": "sweep the tree"})
    )
    return projects, main


def test_render_holds_turns_tool_calls_and_subagents(tmp_path):
    projects, _ = session(tmp_path)
    out = retro("render", "abc-123", "--projects", projects, "--out", tmp_path / "r")
    assert out.returncode == 0, out.stderr
    text = (tmp_path / "r").read_text()
    for wanted in (
        "find the config",
        "Looking.",
        "grep -r config .",
        "boom",
        "ERROR",
        "Explore",
        "sweep the tree",
        "sub-agent finding",
        "nested_memory",
    ):
        assert wanted in text
    assert "cwd: /repo" in out.stdout
    assert "sub-agents: 1" in out.stdout


def test_render_cuts_a_long_result_and_says_how_long_it_was(tmp_path):
    projects, _ = session(tmp_path)
    retro("render", "abc-123", "--projects", projects, "--out", tmp_path / "r")
    text = (tmp_path / "r").read_text()
    assert "x" * 1000 not in text
    assert "[5005 chars]" in text


def test_render_takes_a_transcript_path(tmp_path):
    _, main = session(tmp_path)
    out = retro("render", main, "--out", tmp_path / "r")
    assert out.returncode == 0, out.stderr
    assert "sub-agent finding" in (tmp_path / "r").read_text()


def test_render_counts_an_unreadable_line(tmp_path):
    projects, main = session(tmp_path)
    with main.open("a") as f:
        f.write('{"type": "assist\n')
    out = retro("render", "abc-123", "--projects", projects, "--out", tmp_path / "r")
    assert "unreadable lines: 1" in out.stdout


def test_render_refuses_a_session_it_cannot_find(tmp_path):
    projects, _ = session(tmp_path)
    out = retro("render", "nope", "--projects", projects, "--out", tmp_path / "r")
    assert out.returncode == 1
    assert "no transcript" in out.stderr
    assert not (tmp_path / "r").exists()


def test_render_refuses_a_transcript_with_no_turns(tmp_path):
    empty = tmp_path / "empty.jsonl"
    write_jsonl(empty, [{"type": "mode", "mode": "x"}])
    out = retro("render", empty, "--out", tmp_path / "r")
    assert out.returncode == 1
    assert "no turns" in out.stderr


def git(cwd, *args):
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True)


def repo(tmp_path):
    root = tmp_path / "myrepo"
    root.mkdir()
    git(root, "init", "-q")
    git(root, "config", "user.email", "t@example.com")
    git(root, "config", "user.name", "t")
    git(root, "commit", "-q", "--allow-empty", "-m", "init")
    return root


def log(root, category="tool-economy", what="ran grep twice", cost="one turn"):
    return retro(
        "log", "--repo", root, "--category", category, "--what", what, "--cost", cost
    )


def test_log_appends_one_tagged_line_to_the_audited_repo(tmp_path):
    root = repo(tmp_path)
    path = root / "docs" / "agents" / "friction-log.md"
    path.parent.mkdir(parents=True)
    path.write_text("# Friction log\n\n- old line")  # no trailing newline
    out = log(root, what="ran grep\ntwice.", cost="one turn.")
    assert out.returncode == 0, out.stderr
    lines = path.read_text().splitlines()
    assert lines[:3] == ["# Friction log", "", "- old line"]
    assert len(lines) == 4
    assert re.fullmatch(
        r"- \d{4}-\d\d-\d\d, myrepo: \[tool-economy\] ran grep twice\. "
        r"Cost: one turn\.",
        lines[3],
    )


def test_log_creates_the_log_where_the_repo_has_none(tmp_path):
    root = repo(tmp_path)
    assert log(root).returncode == 0
    text = (root / "docs" / "agents" / "friction-log.md").read_text()
    assert text.startswith("# Friction log\n")
    assert "[tool-economy]" in text


def test_log_from_a_worktree_writes_to_the_primary_checkout(tmp_path):
    root = repo(tmp_path)
    tree = tmp_path / "wt"
    git(root, "worktree", "add", "-q", str(tree))
    assert log(tree).returncode == 0
    assert (root / "docs" / "agents" / "friction-log.md").exists()
    assert not (tree / "docs").exists()


def test_log_takes_each_of_the_seven_categories_and_no_other(tmp_path):
    root = repo(tmp_path)
    for category in CATEGORIES:
        assert log(root, category=category).returncode == 0
    path = root / "docs" / "agents" / "friction-log.md"
    before = path.read_text()
    out = log(root, category="misc")
    assert out.returncode != 0
    assert "invalid choice" in out.stderr
    assert path.read_text() == before


def test_log_refuses_an_empty_what(tmp_path):
    root = repo(tmp_path)
    out = log(root, what="  ")
    assert out.returncode == 1
    assert not (root / "docs").exists()


def test_log_refuses_a_directory_that_is_no_repo(tmp_path):
    out = log(tmp_path)
    assert out.returncode == 1
    assert not (tmp_path / "docs").exists()

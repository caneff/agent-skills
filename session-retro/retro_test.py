"""`retro.py`, run as the skill runs it: a transcript tree in, a rendering and
friction-log lines out."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import fixture_identity
import pytest

SCRIPT = Path(__file__).with_name("retro.py")
# No git config of the machine's reaches the fixtures or the script under test.
ENV = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
CATEGORIES = [
    "navigation-pointers",
    "automated-checks",
    "coding-standards",
    "instruction-size",
    "tool-economy",
    "no-op-instructions",
    "information-access",
]


def retro(*args, env=ENV):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *map(str, args)],
        capture_output=True,
        text=True,
        env=env,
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


def test_render_cuts_injected_text_and_keeps_typed_text_whole(tmp_path):
    main = tmp_path / "s.jsonl"
    write_jsonl(
        main,
        [record("user", "i" * 900, isMeta=True), record("user", "t" * 900)],
    )
    assert retro("render", main, "--out", tmp_path / "r").returncode == 0
    text = (tmp_path / "r").read_text()
    assert "i" * 900 not in text
    assert "t" * 900 in text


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
    assert "Traceback" not in out.stderr, out.stderr
    assert "no transcript" in out.stderr
    assert not (tmp_path / "r").exists()


def test_render_refuses_a_transcript_with_no_turns(tmp_path):
    empty = tmp_path / "empty.jsonl"
    write_jsonl(empty, [{"type": "mode", "mode": "x"}])
    out = retro("render", empty, "--out", tmp_path / "r")
    assert out.returncode == 1
    assert "Traceback" not in out.stderr, out.stderr
    assert "no turns" in out.stderr


def git(cwd, *args):
    cmd = ["git", "-C", str(cwd), *args]
    subprocess.run(cmd, check=True, capture_output=True, env=ENV)


def repo(tmp_path):
    root = tmp_path / "myrepo"
    root.mkdir()
    git(root, "init", "-q")
    fixture_identity.configure(str(root), str(tmp_path), env=ENV)
    git(root, "commit", "-q", "--allow-empty", "-m", "init")
    return root


def log(root, skills, category="tool-economy", what="ran grep twice", cost="one turn"):
    """Run `log` with the skills repo's primary checkout pointed at `skills`."""
    return retro(
        "log",
        "--repo",
        root,
        "--category",
        category,
        "--what",
        what,
        "--cost",
        cost,
        env={**ENV, "SESSION_RETRO_SKILLS": str(skills)},
    )


def skills_repo(tmp_path):
    root = tmp_path / "skills"
    root.mkdir()
    git(root, "init", "-q")
    fixture_identity.configure(str(root), str(tmp_path), env=ENV)
    git(root, "commit", "-q", "--allow-empty", "-m", "init")
    return root, root / "docs" / "agents" / "friction-log.md"


def test_log_appends_one_tagged_line_to_the_skills_log(tmp_path):
    root = repo(tmp_path)
    skills, path = skills_repo(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text("# Friction log\n\n- old line")  # no trailing newline
    out = log(root, what="ran grep\ntwice.", cost="one turn.", skills=skills)
    assert out.returncode == 0, out.stderr
    lines = path.read_text().splitlines()
    assert lines[:3] == ["# Friction log", "", "- old line"]
    assert len(lines) == 4
    assert re.fullmatch(
        r"- \d{4}-\d\d-\d\d, myrepo: \[tool-economy\] ran grep twice\. "
        r"Cost: one turn\.",
        lines[3],
    )


def test_log_for_another_repo_names_it_and_writes_nothing_in_it(tmp_path):
    root = repo(tmp_path)
    git(root, "remote", "add", "origin", "git@github.com:other/thing.git")
    skills, path = skills_repo(tmp_path)
    out = log(root, skills=skills)
    assert out.returncode == 0, out.stderr
    lines = path.read_text().splitlines()
    assert lines[:2] == ["# Friction log", ""]  # the header, then exactly one line
    assert len(lines) == 3
    assert ", thing: [tool-economy]" in lines[2]
    assert [p.name for p in root.iterdir()] == [".git"]


def test_log_for_the_skills_repo_itself_appends_to_the_same_file(tmp_path):
    skills, path = skills_repo(tmp_path)
    git(skills, "remote", "add", "origin", "git@github.com:caneff/agent-skills.git")
    assert log(skills, skills=skills).returncode == 0
    assert ", agent-skills: [" in path.read_text()
    assert len(path.read_text().splitlines()) == 3


def test_log_creates_the_log_where_the_skills_repo_has_none(tmp_path):
    root = repo(tmp_path)
    skills, path = skills_repo(tmp_path)
    assert log(root, skills=skills).returncode == 0
    assert path.read_text().startswith("# Friction log\n")
    assert "[tool-economy]" in path.read_text()


def test_log_from_a_worktree_writes_to_the_skills_primary_checkout(tmp_path):
    root = repo(tmp_path)
    skills, path = skills_repo(tmp_path)
    tree = tmp_path / "wt"
    git(skills, "worktree", "add", "-q", str(tree))
    assert log(root, skills=tree).returncode == 0
    assert path.exists()
    assert not (tree / "docs").exists()


def test_log_names_the_repo_by_its_origin_not_its_folder(tmp_path):
    root = repo(tmp_path)
    git(root, "remote", "add", "origin", "git@github.com:caneff/sudokupad-scripts.git")
    skills, path = skills_repo(tmp_path)
    assert log(root, skills=skills).returncode == 0
    assert ", sudokupad-scripts: [" in path.read_text()


def test_log_reaches_the_skills_checkout_of_a_removed_worktree(tmp_path):
    root = repo(tmp_path)
    skills, path = skills_repo(tmp_path)
    gone = skills / ".claude" / "worktrees" / "implement-9" / "sub"
    out = log(root, skills=gone)
    assert out.returncode == 0, out.stderr
    assert path.exists()


def test_log_defaults_to_the_checkout_the_script_lives_in(tmp_path, monkeypatch):
    # No override, and run from a folder that is no repo: the destination is
    # still this script's own repo, never the audited one or the cwd's.
    monkeypatch.delenv("SESSION_RETRO_SKILLS", raising=False)
    monkeypatch.chdir(tmp_path)
    import retro as module

    expected = module.primary_checkout(SCRIPT.parent) / "docs/agents/friction-log.md"
    assert module.skills_log() == expected


def test_log_takes_each_of_the_seven_categories_and_no_other(tmp_path):
    root = repo(tmp_path)
    skills, path = skills_repo(tmp_path)
    for category in CATEGORIES:
        assert log(root, category=category, skills=skills).returncode == 0
    before = path.read_text()
    out = log(root, category="misc", skills=skills)
    assert out.returncode != 0
    assert "Traceback" not in out.stderr, out.stderr
    assert "invalid choice" in out.stderr
    assert path.read_text() == before


@pytest.mark.parametrize("empty", [{"what": "  "}, {"cost": " . "}])
def test_log_refuses_an_empty_what_or_cost(tmp_path, empty):
    root = repo(tmp_path)
    skills, path = skills_repo(tmp_path)
    out = log(root, skills=skills, **empty)
    assert out.returncode == 1
    assert "Traceback" not in out.stderr, out.stderr
    assert "must each say something" in out.stderr
    assert not path.exists()


def test_log_refuses_a_directory_that_is_no_repo(tmp_path):
    skills, path = skills_repo(tmp_path)
    (tmp_path / "plain").mkdir()
    out = log(tmp_path / "plain", skills=skills)
    assert out.returncode == 1
    assert "Traceback" not in out.stderr, out.stderr
    assert "not a git repository" in out.stderr
    assert not path.exists()


def test_a_leaked_git_dir_does_not_rename_the_repo(tmp_path):
    root = repo(tmp_path)
    git(root, "remote", "add", "origin", "git@github.com:other/thing.git")
    skills, path = skills_repo(tmp_path)
    out = retro(
        "log",
        "--repo",
        root,
        "--category",
        "tool-economy",
        "--what",
        "ran grep",
        "--cost",
        "one turn",
        env={
            **ENV,
            "SESSION_RETRO_SKILLS": str(skills),
            "GIT_DIR": str(skills / ".git"),  # a hook's leak: not root's
        },
    )
    assert out.returncode == 0, out.stderr
    assert ", thing: [tool-economy]" in path.read_text()

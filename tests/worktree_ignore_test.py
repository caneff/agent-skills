# all.sh: repo-wide (reads every tracked *.md)
"""Skill text that sends an agent to make a linked worktree under another repo's
`.claude/worktrees/` also says to ignore the path there. A repo that does not
ignore it stages the worktree as an embedded repo on `git add -A`."""

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
NAMES_PLACEHOLDER = re.compile(r"(<[^<>\n]+>|\$\{?\w+\}?|~/[^\s`]*)/\.claude/worktrees")
SAYS_IGNORE = re.compile(
    r"does not ignore `\.claude/worktrees/`, first add that line to its "
    r"`\.git/info/exclude`"
)
EXEMPT = {
    "GLOSSARY.md": "defines Workspace, makes none",
    "flow/claude/herdr-config.md": "says where herdr puts the ones it opens",
}


def blocks(text):
    start, lines = 1, []
    for number, line in enumerate([*text.split("\n"), ""], 1):
        new_item = re.match(r"\s*(\d+\.|[-*])\s", line)
        if lines and (not line.strip() or new_item):
            yield start, " ".join(" ".join(lines).split())
            lines = []
        if line.strip():
            if not lines:
                start = number
            lines.append(line)


def named(text):
    return [
        (number, block)
        for number, block in blocks(text)
        if NAMES_PLACEHOLDER.search(block)
        or ("git worktree add" in block and ".claude/worktrees/" in block)
    ]


def findings(text):
    return [number for number, block in named(text) if not SAYS_IGNORE.search(block)]


def skill_texts():
    listed = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "-z", "--", "*.md"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return {
        path: (ROOT / path).read_text()
        for path in listed.split("\0")
        if path and not path.startswith("docs/") and path not in EXEMPT
    }


def test_every_named_workspace_says_to_ignore_the_path():
    texts = skill_texts()
    # The scan sees the sites it was written for: an empty scan is not a pass.
    seen = {path for path, text in texts.items() if named(text)}
    assert seen >= {
        "prototype/SKILL.md",
        "wayfinder/SKILL.md",
        "research/SKILL.md",
        "all-audits/harness/VISUAL-PICKS.md",
    }, seen
    bad = [f"{path}:{n}" for path, text in texts.items() for n in findings(text)]
    assert not bad, (
        "names a worktree under another repo's .claude/worktrees/ and does not say "
        "to add that line to its .git/info/exclude where the repo does not ignore "
        f"it: {bad}"
    )


IGNORE = (
    "Where the repo does not ignore `.claude/worktrees/`, first\nadd that line "
    "to its `.git/info/exclude`."
)


@pytest.mark.parametrize(
    "text,lines",
    [
        ("Work in `<repo>/.claude/worktrees/x`.\n", [1]),
        ("Work in `$repo/.claude/worktrees/x`.\n", [1]),
        ("Work in `~/src/x/.claude/worktrees/y`.\n", [1]),
        ("Run `git worktree add` under `.claude/worktrees/x` there.\n", [1]),
        (f"Work in `<repo>/.claude/worktrees/x`.\n\n{IGNORE}\n", [1]),
        (f"1. Work in `<repo>/.claude/worktrees/x`.\n2. {IGNORE}\n", [1]),
        (f"Work in `<repo>/.claude/worktrees/x`. {IGNORE}\n", []),
        ("A run from a workspace under `.claude/worktrees/` opens nothing.\n", []),
    ],
    ids=[
        "placeholder path",
        "variable path",
        "home path",
        "git worktree add",
        "ignore in another paragraph",
        "ignore in another list item",
        "ignore in the same paragraph",
        "reads a path, makes none",
    ],
)
def test_findings(text, lines):
    assert findings(text) == lines

"""No live tracked file names the retired review engine (#2249, spec #2241).

# all.sh: repo-wide (scans every tracked file)

The name is built from two halves so this file does not carry it. The scan reads
file contents and paths, case-insensitively, over `git ls-files`. Exempt: dated
history, other people's skills that cover the product, and `node_modules`. Beyond
those, ALLOWED pins whole lines: the review ledger's one-time `migrate` has to
spell the row prefix it archives, and so do the tests that feed it an old row.
"""

import subprocess
from pathlib import Path

import pytest
from tracked_scan import GIT_ENV, hits

ROOT = str(Path(__file__).resolve().parent.parent)
NAME = "co" + "dex"
EXEMPT_DIRS = (
    "docs/research/",
    "docs/adr/",
    "prompt-master/",
    "humanizer/",
    "visual-plan/",
    "visual-recap/",
)
EXEMPT_FILES = ("docs/agents/friction-log.md", "docs/agents/ablations.md")
# path -> the whole lines, stripped, that may carry the name. An edited line loses
# its allowance, and test_every_pinned_line_is_still_there drops a stale one.
ALLOWED = {
    "multi-axis-code-review/review_ledger.py": (f'ARCHIVED_PREFIX = "{NAME}-"',),
    "tests/gemini_rationing_e2e_test.py": (f'RETIRED = "{NAME}"',),
    "tests/review_ledger_e2e_test.py": (f'RETIRED = "{NAME}"',),
}


def exempt(path):
    return (
        path in EXEMPT_FILES
        or path.startswith(EXEMPT_DIRS)
        or "node_modules" in path.split("/")[:-1]
    )


def offenders(root, allowed=ALLOWED):
    """`path:line` for each live mention under `root`; line 0 is the path itself."""
    return [
        f"{path}:{number}"
        for path, number, line in hits(root, NAME.encode())
        if not exempt(path)
        and not (
            number and line.decode(errors="replace").strip() in allowed.get(path, ())
        )
    ]


def test_no_live_file_names_the_retired_engine():
    bad = offenders(ROOT)
    assert bad == [], (
        f"the retired review engine ({NAME}) is named in live files, at file:line: "
        + ", ".join(bad)
    )


def test_every_pinned_line_is_still_there():
    found = {
        (path, line.decode(errors="replace").strip())
        for path, _, line in hits(ROOT, NAME.encode())
    }
    stale = [
        (path, line)
        for path, lines in ALLOWED.items()
        for line in lines
        if (path, line) not in found
    ]
    assert stale == [], f"an allowance names a line the tree no longer has: {stale}"


@pytest.fixture
def repo(tmp_path):
    def make(files):
        subprocess.run(["git", "init", "-q"], cwd=tmp_path, env=GIT_ENV, check=True)
        for rel, text in files.items():
            p = tmp_path / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
        subprocess.run(["git", "add", "-A"], cwd=tmp_path, env=GIT_ENV, check=True)
        return str(tmp_path)

    return make


def test_a_mention_is_reported_with_its_line_in_any_case(repo):
    root = repo({"a/SKILL.md": f"clean\nsee {NAME.title()}\n", "b.md": "clean\n"})
    assert offenders(root) == ["a/SKILL.md:2"]


def test_a_tracked_path_that_names_it_is_reported(repo):
    assert offenders(repo({f"x/{NAME}.md": "clean\n"})) == [f"x/{NAME}.md:0"]


def test_the_allow_list_passes(repo):
    paths = (
        "docs/research/r.md",
        "docs/adr/0001.md",
        "docs/agents/friction-log.md",
        "docs/agents/ablations.md",
        "prompt-master/SKILL.md",
        "humanizer/SKILL.md",
        "visual-plan/SKILL.md",
        "visual-recap/SKILL.md",
        "x/node_modules/y/z.js",
    )
    assert offenders(repo(dict.fromkeys(paths, NAME + "\n"))) == []


def test_a_neighbour_of_an_allowed_path_is_not_exempt(repo):
    root = repo(
        {"docs/agents/other.md": NAME + "\n", "x/humanizer/SKILL.md": NAME + "\n"}
    )
    assert offenders(root) == ["docs/agents/other.md:1", "x/humanizer/SKILL.md:1"]


def test_a_pinned_line_allows_only_that_line_in_that_file(repo):
    root = repo(
        {"a.py": f"PIN = '{NAME}'\n# {NAME} again\n", "b.py": f"PIN = '{NAME}'\n"}
    )
    assert offenders(root, {"a.py": (f"PIN = '{NAME}'",)}) == ["a.py:2", "b.py:1"]


def test_an_empty_listing_is_not_a_pass(repo):
    with pytest.raises(RuntimeError, match="lists nothing"):
        offenders(repo({}))

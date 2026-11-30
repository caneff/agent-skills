"""polish-audit's scripted parts: the lens plan, the fork-owned path rule, and
the findings check (#2083). The lens briefs are prose, and a test that greps prose
proves nothing (#1414), so none is written for them."""

import json
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import polish

GITATTRIBUTES = """\
# comment
/AGENTS.md merge=ours
docs/ui/** merge=ours
docs/js/recorder.js merge=ours
.github/scripts/file-issue-once.sh merge=ours
docs/js/class_p.js -text
"""


def _row(**over):
    row = {
        "bucket": "verified",
        "file": "a.user.js",
        "line": 3,
        "category": "text-vs-code",
        "summary": "tooltip says Ctrl+Z, code binds Alt+Z",
        "failure": "a user presses the documented key and nothing happens",
        "extra": {
            "lens": "users-read",
            "evidence": ["a.user.js:3", "README.md:12"],
            "change": "reword the tooltip",
            "size": "S",
            "adjacent_issue": None,
        },
    }
    extra = over.pop("extra", {})
    row.update(over)
    row["extra"] = {**row["extra"], **extra}
    return row


def _write(tmp_path, rows):
    path = tmp_path / "findings.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return str(path)


def test_a_repo_with_a_sibling_entry_runs_all_four_read_only_lenses():
    plan = dict(polish.lens_plan("sudokupad-scripts"))
    assert list(plan) == ["users-read", "siblings", "tooling", "docs"]
    assert set(plan.values()) == {None}


def test_a_repo_with_no_sibling_entry_skips_the_siblings_lens_with_a_reason():
    plan = dict(polish.lens_plan("not-a-polish-repo"))
    assert "not-a-polish-repo" in plan["siblings"]
    assert (
        plan["users-read"] is None and plan["tooling"] is None and plan["docs"] is None
    )


@pytest.mark.parametrize(
    "repo",
    [
        "sudokupad-scripts",
        "penpa-edit",
        "twitch-rules-scroller",
        "sudokumaker-custom-constraints",
    ],
)
def test_each_of_the_four_repos_has_a_sibling_entry_naming_its_reading(repo):
    entry = polish.SIBLINGS[repo]
    assert dict(polish.lens_plan(repo))["siblings"] is None
    assert entry["include"] and entry["what"]
    assert entry["read"], f"{repo}: the sibling set must say what was read"


def test_penpa_siblings_exclude_the_upstream_grid_type_classes():
    entry = polish.SIBLINGS["penpa-edit"]
    assert any(
        "file-upstream-triage" in g or ".github/scripts" in g for g in entry["include"]
    )
    assert "docs/js/class_*.js" in entry["exclude"]


def test_fork_owned_patterns_are_the_merge_ours_lines():
    assert polish.fork_owned_patterns(GITATTRIBUTES) == [
        "/AGENTS.md",
        "docs/ui/**",
        "docs/js/recorder.js",
        ".github/scripts/file-issue-once.sh",
    ]


@pytest.mark.parametrize(
    "path,owned",
    [
        ("AGENTS.md", True),
        ("docs/AGENTS.md", False),
        ("docs/ui/desk.js", True),
        ("docs/ui/deep/x.js", True),
        ("vendor/docs/ui/desk.js", False),
        ("docs/js/recorder.js", True),
        ("docs/js/class_p.js", False),
        (".github/scripts/file-issue-once.sh", True),
    ],
)
def test_a_path_is_fork_owned_when_a_pattern_matches_it(path, owned):
    patterns = polish.fork_owned_patterns(GITATTRIBUTES)
    assert polish.is_fork_owned(path, patterns) is owned


def test_a_valid_findings_file_has_no_problems(tmp_path):
    assert polish.check_findings(_write(tmp_path, [_row()])) == []


@pytest.mark.parametrize(
    "bad,fragment",
    [
        (_row(extra={"lens": "vibes"}), "lens"),
        (_row(bucket="cut"), "bucket"),
        (_row(extra={"evidence": ["a.user.js:3"]}), "two sides"),
        (_row(extra={"evidence": ["a.user.js", "README.md:12"]}), "path:line"),
        (_row(extra={"size": "XL"}), "size"),
        (_row(line="3"), "line"),
    ],
)
def test_a_malformed_row_is_named(tmp_path, bad, fragment):
    problems = polish.check_findings(_write(tmp_path, [bad]))
    assert len(problems) == 1 and fragment in problems[0], problems


def test_a_suspected_finding_may_cite_one_side(tmp_path):
    row = _row(bucket="suspected", extra={"evidence": ["a.user.js:3"]})
    assert polish.check_findings(_write(tmp_path, [row])) == []


def test_a_driven_finding_is_observed_and_carries_what_was_done_and_seen(tmp_path):
    row = _row(
        bucket="observed",
        category="dead-control",
        extra={
            "lens": "driven",
            "evidence": [],
            "did": "clicked Undo",
            "saw": "no change",
        },
    )
    assert polish.check_findings(_write(tmp_path, [row])) == []
    row["extra"].pop("saw")
    assert "saw" in polish.check_findings(_write(tmp_path, [row]))[0]


def test_a_driven_finding_outside_the_driven_categories_is_named(tmp_path):
    row = _row(
        bucket="observed",
        category="text-vs-code",
        extra={"lens": "driven", "did": "clicked", "saw": "nothing"},
    )
    problems = polish.check_findings(_write(tmp_path, [row]))
    assert len(problems) == 1 and "driven category" in problems[0], problems


def test_an_unparseable_line_is_a_problem_never_skipped(tmp_path):
    path = tmp_path / "findings.jsonl"
    path.write_text(json.dumps(_row()) + "\nnot json\n")
    problems = polish.check_findings(str(path))
    assert len(problems) == 1 and "line 2" in problems[0]


def test_an_empty_file_is_clean_and_a_missing_one_is_not(tmp_path):
    (tmp_path / "findings.jsonl").write_text("")
    assert polish.check_findings(str(tmp_path / "findings.jsonl")) == []
    with pytest.raises(OSError):
        polish.check_findings(str(tmp_path / "none.jsonl"))


def test_fork_owned_scope_flags_a_finding_outside_it(tmp_path):
    patterns = ["docs/ui/**"]
    inside = _row(
        file="docs/ui/desk.js",
        extra={"evidence": ["docs/ui/desk.js:1", "docs/ui/keys.js:2"]},
    )
    outside = _row(
        file="docs/js/class_p.js",
        extra={"evidence": ["docs/js/class_p.js:1", "docs/ui/keys.js:2"]},
    )
    path = _write(tmp_path, [inside, outside])
    problems = polish.check_findings(path, fork_owned=patterns)
    assert (
        len(problems) == 1 and "line 2" in problems[0] and "fork-owned" in problems[0]
    )


def test_the_cli_checks_a_file_and_exits_1_on_a_problem(tmp_path):
    good = _write(tmp_path, [_row()])
    run = lambda *a: subprocess.run(
        [sys.executable, os.path.join(HERE, "polish.py"), *a],
        capture_output=True,
        text=True,
    )
    assert run("check", good).returncode == 0
    bad = _write(tmp_path, [_row(bucket="cut")])
    r = run("check", bad)
    assert r.returncode == 1 and "bucket" in r.stdout
    assert run("lenses", "penpa-edit").returncode == 0

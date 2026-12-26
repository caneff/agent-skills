"""The lens briefs are prose, and a test that greps prose proves nothing, so none is written for them."""

import json
import subprocess
import sys

import polish
import polish_testlib as lib
import pytest
import shellcmd

GITATTRIBUTES = """\
# comment
# docs/old/** merge=ours
/AGENTS.md merge=ours
docs/ui/** merge=ours
docs/js/recorder.js merge=ours
.github/scripts/file-issue-once.sh merge=ours
docs/js/class_p.js -text
"""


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


def test_penpa_siblings_list_the_included_files_and_not_the_grid_type_classes(
    tmp_path,
):
    included = [
        "docs/ui/panel.js",
        "docs/js/recorder.js",
        ".github/scripts/file-issue-once.sh",
        ".github/scripts/nightly-seam-issue.sh",
        ".github/scripts/ui-corpus-issue.sh",
    ]
    root = tmp_path / "checkout"
    for name in [*included, "docs/js/class_p.js"]:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x\n")
    env = shellcmd.scrubbed_env()
    subprocess.run(["git", "init", "-q", str(root)], check=True, env=env)
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True, env=env)
    out = subprocess.run(
        [
            sys.executable,
            str(lib.HERE / "polish.py"),
            "siblings",
            "penpa-edit",
            str(root),
        ],
        capture_output=True,
        text=True,
        env=env,
    )
    assert out.returncode == 0, out.stderr
    assert sorted(out.stdout.splitlines()) == sorted(included)


def test_fork_owned_patterns_are_the_merge_ours_lines():
    assert polish.fork_owned_patterns(GITATTRIBUTES) == [
        "/AGENTS.md",
        "docs/ui/**",
        "docs/js/recorder.js",
        ".github/scripts/file-issue-once.sh",
    ]


def _fork(tmp_path, text=GITATTRIBUTES):
    """A git checkout whose `.gitattributes` is `text`: `git check-attr` reads
    the attributes of untracked paths, so nothing is committed."""
    root = tmp_path / "fork"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    (root / ".gitattributes").write_text(text)
    return str(root)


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
        ("docs/old/x.js", False),
        (".github/scripts/file-issue-once.sh", True),
    ],
)
def test_a_path_is_fork_owned_when_git_gives_it_merge_ours(tmp_path, path, owned):
    assert (polish.not_fork_owned([path], _fork(tmp_path)) == []) is owned


def test_a_valid_findings_file_has_no_problems(tmp_path):
    assert polish.check_findings(lib.write(tmp_path, [lib.row()])) == []


@pytest.mark.parametrize(
    "bad,fragment",
    [
        (lib.row(extra={"lens": "vibes"}), "lens"),
        (lib.row(bucket="cut"), "bucket"),
        (lib.row(extra={"evidence": ["a.user.js:3"]}), "two sides"),
        (lib.row(extra={"evidence": ["a.user.js", "README.md:12"]}), "path:line"),
        (lib.row(extra={"size": "XL"}), "size"),
        (lib.row(line="3"), "line"),
        (lib.row(line=True), "line"),
        (lib.row(extra={"change": ""}), "change"),
        (lib.row(bucket="observed"), "only the driven lens observes"),
        (
            lib.row(
                category="dead-control",
                extra={"lens": "driven", "evidence": None, "did": "c", "saw": "n"},
            ),
            "bucket is observed",
        ),
    ],
)
def test_a_malformed_row_is_named(tmp_path, bad, fragment):
    problems = polish.check_findings(lib.write(tmp_path, [bad]))
    assert len(problems) == 1 and fragment in problems[0], problems


def test_a_suspected_finding_may_cite_one_side(tmp_path):
    row = lib.row(bucket="suspected", extra={"evidence": ["a.user.js:3"]})
    assert polish.check_findings(lib.write(tmp_path, [row])) == []


def test_a_no_reason_found_item_is_a_suspected_row(tmp_path):
    row = lib.row(
        bucket="suspected",
        category="no-reason-found",
        failure="no reason found; removing it would break the saved layouts",
        extra={"evidence": ["a.user.js:3"], "change": "keep it, or remove it?"},
    )
    assert polish.check_findings(lib.write(tmp_path, [row])) == []


def test_a_driven_finding_is_observed_and_carries_what_was_done_and_seen(tmp_path):
    row = lib.row(
        bucket="observed",
        category="dead-control",
        extra={
            "lens": "driven",
            "evidence": None,
            "did": "clicked Undo",
            "saw": "no change",
        },
    )
    assert polish.check_findings(lib.write(tmp_path, [row])) == []
    row["extra"].pop("saw")
    assert "saw" in polish.check_findings(lib.write(tmp_path, [row]))[0]


def test_a_driven_finding_outside_the_driven_categories_is_named(tmp_path):
    row = lib.row(
        bucket="observed",
        category="text-vs-code",
        extra={"lens": "driven", "evidence": None, "did": "clicked", "saw": "nothing"},
    )
    problems = polish.check_findings(lib.write(tmp_path, [row]))
    assert len(problems) == 1 and "driven category" in problems[0], problems


def test_an_unparseable_line_is_a_problem_never_skipped(tmp_path):
    path = tmp_path / "findings.jsonl"
    path.write_text(json.dumps(lib.row()) + "\nnot json\n")
    problems = polish.check_findings(str(path))
    assert len(problems) == 1 and "line 2" in problems[0]


def test_an_empty_file_is_clean_and_a_missing_one_is_not(tmp_path):
    (tmp_path / "findings.jsonl").write_text("")
    assert polish.check_findings(str(tmp_path / "findings.jsonl")) == []
    with pytest.raises(OSError):
        polish.check_findings(str(tmp_path / "none.jsonl"))


def test_fork_owned_scope_flags_a_finding_outside_it(tmp_path):
    inside = lib.row(
        file="docs/ui/desk.js",
        extra={"evidence": ["docs/ui/desk.js:1", "docs/ui/keys.js:2"]},
    )
    outside = lib.row(
        file="docs/js/class_p.js",
        extra={"evidence": ["docs/js/class_p.js:1", "docs/ui/keys.js:2"]},
    )
    path = lib.write(tmp_path, [inside, outside])
    problems = polish.check_findings(path, _fork(tmp_path))
    assert (
        len(problems) == 1 and "line 2" in problems[0] and "fork-owned" in problems[0]
    )


def _driven(**extra):
    return lib.row(
        bucket="observed",
        category="dead-control",
        extra={
            "lens": "driven",
            "evidence": None,
            "did": "clicked Undo",
            "saw": "no change",
            **extra,
        },
    )


def test_a_driven_finding_is_not_held_to_the_fork_owned_paths(tmp_path):
    row = _driven(evidence="out/shot.png")
    row["file"] = "docs/index.html"
    assert polish.check_findings(lib.write(tmp_path, [row]), _fork(tmp_path)) == []


def test_a_driven_finding_cites_one_screenshot_path(tmp_path):
    problems = polish.check_findings(
        lib.write(tmp_path, [_driven(evidence=["a", "b"])])
    )
    assert len(problems) == 1 and "one screenshot path" in problems[0], problems


def test_the_cli_checks_a_file_and_exits_1_on_a_problem(tmp_path):
    assert lib.cli("check", lib.write(tmp_path, [lib.row()])).returncode == 0
    r = lib.cli("check", lib.write(tmp_path, [lib.row(bucket="cut")]))
    assert r.returncode == 1 and "bucket" in r.stdout
    assert lib.cli("lenses", "penpa-edit").returncode == 0


def test_the_cli_root_flag_holds_rows_to_the_fork(tmp_path):
    row = lib.row(
        file="docs/js/class_p.js", extra={"evidence": ["docs/js/class_p.js:1"]}
    )
    row["bucket"] = "suspected"
    r = lib.cli("check", lib.write(tmp_path, [row]), "--root", _fork(tmp_path))
    assert r.returncode == 1 and "class_p.js is not fork-owned" in r.stdout, r


def test_the_cli_refuses_any_other_argument_list(tmp_path):
    """A misspelt flag never reads as `ok` with the scope check skipped."""
    good = lib.write(tmp_path, [lib.row()])
    r = lib.cli("check", good, "--repo", _fork(tmp_path))
    assert r.returncode == 2 and r.stdout == "", r


@pytest.mark.parametrize(
    "text,fragment", [(None, "no .gitattributes"), ("* -text\n", "no path merge=ours")]
)
def test_the_cli_refuses_a_root_that_is_no_fork(tmp_path, text, fragment):
    """A root with no merge=ours line would flag every row."""
    root = tmp_path / "plain"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    if text is not None:
        (root / ".gitattributes").write_text(text)
    r = lib.cli("check", lib.write(tmp_path, [lib.row()]), "--root", str(root))
    assert r.returncode == 2 and fragment in r.stderr, r


def test_lenses_refuses_a_path_for_a_repo_name():
    """A path would plan a siblings skip that reads as deliberate."""
    r = lib.cli("lenses", "/home/x/src/penpa-edit")
    assert r.returncode == 2 and "repo name, not a path" in r.stderr, r


def test_a_designer_finding_is_an_opinion_in_any_category(tmp_path):
    row = lib.designer()
    row["file"] = "docs/js/class_p.js"
    assert polish.check_findings(lib.write(tmp_path, [row]), _fork(tmp_path)) == []


@pytest.mark.parametrize("key", ["trying", "saw", "change", "cost", "evidence"])
def test_a_designer_finding_missing_a_part_is_named(tmp_path, key):
    problems = polish.check_findings(lib.write(tmp_path, [lib.designer(**{key: ""})]))
    assert len(problems) == 1 and key in problems[0], problems


def test_a_designer_finding_cites_one_screenshot_path(tmp_path):
    row = lib.designer(evidence=["a.png", "b.png"])
    problems = polish.check_findings(lib.write(tmp_path, [row]))
    assert len(problems) == 1 and "evidence" in problems[0], problems


def test_a_designer_finding_says_whether_it_conflicts_with_a_ruling(tmp_path):
    """An absent `ruling` is a finding nobody compared with the rulings, which
    is not the same as the null that says none conflicts."""
    named = lib.designer(ruling="ADR 0004, 2026-11-10")
    assert polish.check_findings(lib.write(tmp_path, [named])) == []
    absent = lib.designer()
    del absent["extra"]["ruling"]
    for row in (absent, lib.designer(ruling="")):
        problems = polish.check_findings(lib.write(tmp_path, [row]))
        assert len(problems) == 1 and "ruling" in problems[0], problems


@pytest.mark.parametrize("lens_row", [lib.row(), _driven()])
def test_only_the_designer_lens_gives_opinions(tmp_path, lens_row):
    lens_row["bucket"] = "opinion"
    problems = polish.check_findings(lib.write(tmp_path, [lens_row]))
    assert len(problems) == 1 and "bucket" in problems[0], problems


def test_a_designer_finding_in_another_bucket_is_named(tmp_path):
    row = lib.designer()
    row["bucket"] = "observed"
    problems = polish.check_findings(lib.write(tmp_path, [row]))
    assert len(problems) == 1 and "bucket is opinion" in problems[0], problems


@pytest.mark.parametrize("bad", [0, 4, None, "1", True])
def test_a_designer_round_is_one_to_three(tmp_path, bad):
    problems = polish.check_findings(lib.write(tmp_path, [lib.designer(round=bad)]))
    assert len(problems) == 1 and "round" in problems[0], problems


def test_ten_designer_findings_a_round_are_the_most(tmp_path):
    rows = [lib.designer(round=n) for n in (1, 2, 3) for _ in range(10)]
    assert polish.check_findings(lib.write(tmp_path, rows)) == []
    problems = polish.check_findings(
        lib.write(tmp_path, [*rows, lib.designer(round=2)])
    )
    assert len(problems) == 1, problems
    assert "round 2" in problems[0] and "11" in problems[0], problems


@pytest.mark.parametrize("key", ["short_problem", "short_fix"])
@pytest.mark.parametrize("bad", ["", "   ", None, 7, " ".join(["word"] * 13)])
def test_a_designer_finding_needs_a_short_field_within_the_word_cap(tmp_path, key, bad):
    problems = polish.check_findings(lib.write(tmp_path, [lib.designer(**{key: bad})]))
    assert len(problems) == 1 and key in problems[0], problems


@pytest.mark.parametrize("key", ["short_problem", "short_fix"])
def test_a_designer_finding_with_no_short_field_is_refused_by_the_cli(tmp_path, key):
    row = lib.designer()
    del row["extra"][key]
    r = lib.cli("check", lib.write(tmp_path, [row]))
    assert r.returncode == 1 and key in r.stdout, r


def test_twelve_words_are_within_the_cap(tmp_path):
    row = lib.designer(short_fix=" ".join(["word"] * 12))
    assert polish.check_findings(lib.write(tmp_path, [row])) == []


def test_a_designer_finding_says_whether_an_earlier_run_raised_it(tmp_path):
    """The headline counts the new ones, so an absent `earlier` is not new."""
    returning = lib.designer(earlier="2026-12-03 run 1.4")
    assert polish.check_findings(lib.write(tmp_path, [returning])) == []
    absent = lib.designer()
    del absent["extra"]["earlier"]
    for row in (absent, lib.designer(earlier="")):
        problems = polish.check_findings(lib.write(tmp_path, [row]))
        assert len(problems) == 1 and "earlier" in problems[0], problems

"""polish-audit's scripted parts: the lens plan, the fork-owned path rule, and
the findings check (#2083). The lens briefs are prose, and a test that greps prose
proves nothing (#1414), so none is written for them."""

import json
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import polish

GITATTRIBUTES = """\
# comment
# docs/old/** merge=ours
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
        (_row(line=True), "line"),
        (_row(extra={"change": ""}), "change"),
        (_row(bucket="observed"), "only the driven lens observes"),
        (
            _row(
                category="dead-control",
                extra={"lens": "driven", "evidence": None, "did": "c", "saw": "n"},
            ),
            "bucket is observed",
        ),
    ],
)
def test_a_malformed_row_is_named(tmp_path, bad, fragment):
    problems = polish.check_findings(_write(tmp_path, [bad]))
    assert len(problems) == 1 and fragment in problems[0], problems


def test_a_suspected_finding_may_cite_one_side(tmp_path):
    row = _row(bucket="suspected", extra={"evidence": ["a.user.js:3"]})
    assert polish.check_findings(_write(tmp_path, [row])) == []


def test_a_no_reason_found_item_is_a_suspected_row(tmp_path):
    """The audit's name for this bucket comes from
    all-audits/harness/AUDIT-RUN.md § Whether it should exist."""
    row = _row(
        bucket="suspected",
        category="no-reason-found",
        failure="no reason found; removing it would break the saved layouts",
        extra={"evidence": ["a.user.js:3"], "change": "keep it, or remove it?"},
    )
    assert polish.check_findings(_write(tmp_path, [row])) == []


def test_a_driven_finding_is_observed_and_carries_what_was_done_and_seen(tmp_path):
    row = _row(
        bucket="observed",
        category="dead-control",
        extra={
            "lens": "driven",
            "evidence": None,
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
        extra={"lens": "driven", "evidence": None, "did": "clicked", "saw": "nothing"},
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
    inside = _row(
        file="docs/ui/desk.js",
        extra={"evidence": ["docs/ui/desk.js:1", "docs/ui/keys.js:2"]},
    )
    outside = _row(
        file="docs/js/class_p.js",
        extra={"evidence": ["docs/js/class_p.js:1", "docs/ui/keys.js:2"]},
    )
    path = _write(tmp_path, [inside, outside])
    problems = polish.check_findings(path, _fork(tmp_path))
    assert (
        len(problems) == 1 and "line 2" in problems[0] and "fork-owned" in problems[0]
    )


def _driven(**extra):
    return _row(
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
    """The driven lens reads no code: its file and its screenshot are not paths
    a lens read, so the fork scope is not asked of them (#1968 review C3)."""
    row = _driven(evidence="out/shot.png")
    row["file"] = "docs/index.html"
    assert polish.check_findings(_write(tmp_path, [row]), _fork(tmp_path)) == []


def test_a_driven_finding_cites_one_screenshot_path(tmp_path):
    problems = polish.check_findings(_write(tmp_path, [_driven(evidence=["a", "b"])]))
    assert len(problems) == 1 and "one screenshot path" in problems[0], problems


def _cli(*a):
    return subprocess.run(
        [sys.executable, str(HERE / "polish.py"), *a],
        capture_output=True,
        text=True,
    )


def test_the_cli_checks_a_file_and_exits_1_on_a_problem(tmp_path):
    assert _cli("check", _write(tmp_path, [_row()])).returncode == 0
    r = _cli("check", _write(tmp_path, [_row(bucket="cut")]))
    assert r.returncode == 1 and "bucket" in r.stdout
    assert _cli("lenses", "penpa-edit").returncode == 0


def test_the_cli_root_flag_holds_rows_to_the_fork(tmp_path):
    """The command the skill runs on penpa-edit (#1968 review C8)."""
    row = _row(file="docs/js/class_p.js", extra={"evidence": ["docs/js/class_p.js:1"]})
    row["bucket"] = "suspected"
    r = _cli("check", _write(tmp_path, [row]), "--root", _fork(tmp_path))
    assert r.returncode == 1 and "class_p.js is not fork-owned" in r.stdout, r


def test_the_cli_refuses_any_other_argument_list(tmp_path):
    """A misspelt flag never reads as `ok` with the scope check skipped (C2)."""
    good = _write(tmp_path, [_row()])
    r = _cli("check", good, "--repo", _fork(tmp_path))
    assert r.returncode == 2 and r.stdout == "", r


@pytest.mark.parametrize(
    "text,fragment", [(None, "no .gitattributes"), ("* -text\n", "no path merge=ours")]
)
def test_the_cli_refuses_a_root_that_is_no_fork(tmp_path, text, fragment):
    """A root with no merge=ours line would flag every row (C5)."""
    root = tmp_path / "plain"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    if text is not None:
        (root / ".gitattributes").write_text(text)
    r = _cli("check", _write(tmp_path, [_row()]), "--root", str(root))
    assert r.returncode == 2 and fragment in r.stderr, r


def test_lenses_refuses_a_path_for_a_repo_name():
    """A path would plan a siblings skip that reads as deliberate (C4)."""
    r = _cli("lenses", "/home/x/src/penpa-edit")
    assert r.returncode == 2 and "repo name, not a path" in r.stderr, r


def _designer(**extra):
    return _row(
        bucket="opinion",
        category="first-open",
        line=1,
        extra={
            "lens": "designer",
            "evidence": "out/round-1/first-open.png",
            "trying": "start the tool after installing it",
            "saw": "the page looks the same as before the install",
            "change": "show the button from the start",
            "cost": "one more button in the bar for everyone",
            "size": None,
            "round": 1,
            "ruling": None,
            "earlier": None,
            "short_problem": "nothing visible after install",
            "short_fix": "show the button from the start",
            **extra,
        },
    )


def test_a_designer_finding_is_an_opinion_in_any_category(tmp_path):
    row = _designer()
    row["file"] = "docs/js/class_p.js"
    assert polish.check_findings(_write(tmp_path, [row]), _fork(tmp_path)) == []


@pytest.mark.parametrize("key", ["trying", "saw", "change", "cost", "evidence"])
def test_a_designer_finding_missing_a_part_is_named(tmp_path, key):
    problems = polish.check_findings(_write(tmp_path, [_designer(**{key: ""})]))
    assert len(problems) == 1 and key in problems[0], problems


def test_a_designer_finding_cites_one_screenshot_path(tmp_path):
    row = _designer(evidence=["a.png", "b.png"])
    problems = polish.check_findings(_write(tmp_path, [row]))
    assert len(problems) == 1 and "evidence" in problems[0], problems


def test_a_designer_finding_says_whether_it_conflicts_with_a_ruling(tmp_path):
    """An absent `ruling` is a finding nobody compared with the rulings, which
    is not the same as the null that says none conflicts."""
    named = _designer(ruling="ADR 0004, 2026-11-10")
    assert polish.check_findings(_write(tmp_path, [named])) == []
    absent = _designer()
    del absent["extra"]["ruling"]
    for row in (absent, _designer(ruling="")):
        problems = polish.check_findings(_write(tmp_path, [row]))
        assert len(problems) == 1 and "ruling" in problems[0], problems


@pytest.mark.parametrize("lens_row", [_row(), _driven()])
def test_only_the_designer_lens_gives_opinions(tmp_path, lens_row):
    lens_row["bucket"] = "opinion"
    problems = polish.check_findings(_write(tmp_path, [lens_row]))
    assert len(problems) == 1 and "bucket" in problems[0], problems


def test_a_designer_finding_in_another_bucket_is_named(tmp_path):
    row = _designer()
    row["bucket"] = "observed"
    problems = polish.check_findings(_write(tmp_path, [row]))
    assert len(problems) == 1 and "bucket is opinion" in problems[0], problems


@pytest.mark.parametrize("bad", [0, 4, None, "1", True])
def test_a_designer_round_is_one_to_three(tmp_path, bad):
    problems = polish.check_findings(_write(tmp_path, [_designer(round=bad)]))
    assert len(problems) == 1 and "round" in problems[0], problems


def test_ten_designer_findings_a_round_are_the_most(tmp_path):
    """The cap is per round, so thirty over three rounds are clean."""
    rows = [_designer(round=n) for n in (1, 2, 3) for _ in range(10)]
    assert polish.check_findings(_write(tmp_path, rows)) == []
    problems = polish.check_findings(_write(tmp_path, [*rows, _designer(round=2)]))
    assert len(problems) == 1, problems
    assert "round 2" in problems[0] and "11" in problems[0], problems


@pytest.mark.parametrize("key", ["short_problem", "short_fix"])
@pytest.mark.parametrize("bad", ["", "   ", None, 7, " ".join(["word"] * 13)])
def test_a_designer_finding_needs_a_short_field_within_the_word_cap(tmp_path, key, bad):
    problems = polish.check_findings(_write(tmp_path, [_designer(**{key: bad})]))
    assert len(problems) == 1 and key in problems[0], problems


@pytest.mark.parametrize("key", ["short_problem", "short_fix"])
def test_a_designer_finding_with_no_short_field_is_refused_by_the_cli(tmp_path, key):
    row = _designer()
    del row["extra"][key]
    r = _cli("check", _write(tmp_path, [row]))
    assert r.returncode == 1 and key in r.stdout, r


def test_twelve_words_are_within_the_cap(tmp_path):
    row = _designer(short_fix=" ".join(["word"] * 12))
    assert polish.check_findings(_write(tmp_path, [row])) == []


def test_a_designer_finding_says_whether_an_earlier_run_raised_it(tmp_path):
    """The headline counts the new ones, so an absent `earlier` is not new."""
    returning = _designer(earlier="2026-12-03 run 1.4")
    assert polish.check_findings(_write(tmp_path, [returning])) == []
    absent = _designer()
    del absent["extra"]["earlier"]
    for row in (absent, _designer(earlier="")):
        problems = polish.check_findings(_write(tmp_path, [row]))
        assert len(problems) == 1 and "earlier" in problems[0], problems


class _Page(HTMLParser):
    """The report's table rows, each cell's text split by whether a reader sees
    it before clicking (outside `<details>`, or in its `<summary>`)."""

    def __init__(self, text):
        super().__init__()
        self.rows, self.shown, self.hidden = [], [], []
        self.open_details, self.in_summary, self.details = 0, False, []
        self.links, self.images = [], []
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "tr":
            self.rows.append({"shown": "", "hidden": "", "cells": 0})
        elif tag == "td":
            self.rows[-1]["cells"] += 1
        elif tag == "details":
            self.open_details += 1
            self.details.append("open" in attrs)
        elif tag == "summary":
            self.in_summary = True
        elif tag == "a":
            self.links.append(attrs.get("href"))
        elif tag == "img":
            self.images.append(attrs.get("src"))

    def handle_endtag(self, tag):
        if tag == "details":
            self.open_details -= 1
        elif tag == "summary":
            self.in_summary = False

    def handle_data(self, data):
        folded = self.open_details and not self.in_summary
        (self.hidden if folded else self.shown).append(data)
        if self.rows:
            self.rows[-1]["hidden" if folded else "shown"] += data + " "

    def finding_rows(self):
        return [r for r in self.rows if r["cells"]]


def _sample_log(tmp_path):
    (tmp_path / "shots").mkdir()
    for name in ("a b.png", "second.png", "third.png"):
        (tmp_path / "shots" / name).write_bytes(b"png")
    return _write(
        tmp_path,
        [
            _designer(
                round=2,
                evidence=str(tmp_path / "shots" / "third.png"),
                short_problem="third problem",
                earlier="2026-12-03 run 1.4",
            ),
            _designer(
                evidence="shots/a b.png",
                short_problem="first problem <b>",
                short_fix="first fix",
                saw="saw-one",
                change="change-one",
                cost="cost-one",
                ruling="ruling-one, 2026-12-03",
            ),
            _designer(evidence="shots/second.png", short_problem="second problem"),
        ],
    )


def test_the_report_is_one_row_per_finding_with_the_details_folded(tmp_path):
    r = _cli("render", _sample_log(tmp_path))
    assert r.returncode == 0, r
    report = tmp_path / "report.html"
    assert r.stdout.strip() == str(report)
    text = report.read_text()
    page = _Page(text)
    rows = page.finding_rows()
    assert [row["cells"] for row in rows] == [4, 4, 4]
    assert [row["shown"].split()[0] for row in rows] == ["1.1", "1.2", "2.1"]
    assert "first problem <b>" in rows[0]["shown"] and "first fix" in rows[0]["shown"]
    assert "ruled" in rows[0]["shown"] and "ruled" not in rows[1]["shown"]
    for full in ("saw-one", "change-one", "cost-one", "ruling-one"):
        assert full in rows[0]["hidden"] and full not in " ".join(page.shown)
    assert page.details == [False, False, False]
    assert "3 findings, 2 new" in " ".join(page.shown)
    shots = ["shots/a%20b.png", "shots/second.png", "shots/third.png"]
    assert page.images == shots and page.links == shots
    assert text.index("Round 1") < text.index("Round 2") < text.index("third problem")
    assert (tmp_path / "assets" / "base" / "base.css").is_file()


def test_the_report_keeps_the_run_notes_folded(tmp_path):
    """What the log cannot hold: not covered, did not fit, dropped."""
    notes = tmp_path / "notes.txt"
    notes.write_text("Not covered: <zoom> was not seen\n")
    r = _cli("render", _sample_log(tmp_path), "--notes", str(notes))
    assert r.returncode == 0, r
    page = _Page((tmp_path / "report.html").read_text())
    assert "<zoom> was not seen" in " ".join(page.hidden)
    assert "was not seen" not in " ".join(page.shown)


@pytest.mark.parametrize(
    "rows,fragment",
    [
        ([_designer(short_fix="")], "short_fix"),
        ([_row()], "not a designer finding"),
        ([_designer(evidence="shots/gone.png")], "no screenshot"),
    ],
)
def test_the_renderer_refuses_a_log_it_cannot_show_whole(tmp_path, rows, fragment):
    r = _cli("render", _write(tmp_path, rows))
    assert r.returncode == 1 and fragment in r.stdout, r
    assert not (tmp_path / "report.html").exists()


def test_a_report_with_no_notes_says_so_unfolded(tmp_path):
    """A forgotten `--notes` never reads as a run that covered everything."""
    assert _cli("render", _sample_log(tmp_path)).returncode == 0
    page = _Page((tmp_path / "report.html").read_text())
    assert "No run notes" in " ".join(page.shown)


def test_the_renderer_refuses_notes_it_cannot_read(tmp_path):
    r = _cli("render", _sample_log(tmp_path), "--notes", str(tmp_path / "gone.txt"))
    assert r.returncode == 1 and "cannot read the notes" in r.stdout, r
    assert "Traceback" not in r.stderr
    assert not (tmp_path / "report.html").exists()


def test_an_empty_log_with_no_notes_is_refused(tmp_path):
    """A run that never wrote its rows looks the same as one that found none."""
    r = _cli("render", _write(tmp_path, []))
    assert r.returncode == 1 and "no findings and no notes" in r.stdout, r
    assert not (tmp_path / "report.html").exists()


def test_an_empty_log_with_notes_renders_as_no_findings(tmp_path):
    notes = tmp_path / "notes.txt"
    notes.write_text("three rounds, nothing found")
    r = _cli("render", _write(tmp_path, []), "--notes", str(notes))
    assert r.returncode == 0, r
    page = _Page((tmp_path / "report.html").read_text())
    assert page.finding_rows() == [] and "0 findings, 0 new" in " ".join(page.shown)

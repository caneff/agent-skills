"""`implement/seam_gate.py`: the seam section's gate text and the extra runs a report vouches for."""

import ast
import re
import subprocess
import sys
from pathlib import Path

import pytest
import seam_gate
from selector_check_testlib import (
    SCRIPT,
    SEAM_HEAD,
    assert_differs,
    declared,
    init_repo,
    seam_section_run,
    two_revs,
)

ROOT = Path(__file__).resolve().parent.parent

# --- #1911: the seam-section comparison ------------------------------------


def test_an_edit_outside_the_seam_section_keeps_the_skip(tmp_path):
    base = "# Rules\n\n- one\n\n" + declared()
    root = two_revs(
        tmp_path,
        base,
        "# Rules\n\n- one\n- two\n\n" + declared() + "\n## Later\n\nnew prose\n",
    )
    r = seam_section_run(root)
    assert (r.returncode, r.stdout.strip()) == (0, "same")


def test_an_edit_inside_the_seam_section_forces_the_rerun(tmp_path):
    base = declared()
    root = two_revs(tmp_path, base, base.replace("origin/main", "origin/other"))
    r = seam_section_run(root)
    assert r.returncode == 1 and "differs" in r.stdout


def test_a_prose_line_in_the_seam_section_counts_as_a_change(tmp_path):
    root = two_revs(
        tmp_path,
        declared(),
        declared() + "\nA puzzle update runs only that puzzle's tests.\n",
    )
    assert_differs(root)


@pytest.mark.parametrize(
    "before, after, why",
    [
        ("# Notes\n", declared(), "no `## End-to-end seam` section at HEAD~1"),
        (declared(), "# Notes\n", "no `## End-to-end seam` section at HEAD"),
        (
            declared(),
            "```\n" + declared() + "```\n",
            "no `## End-to-end seam` section at HEAD",
        ),
    ],
)
def test_a_missing_section_on_either_side_keeps_the_rerun_and_says_why(
    tmp_path, before, after, why
):
    r = seam_section_run(two_revs(tmp_path, before, after))
    assert r.returncode == 2 and why in r.stderr and r.stdout == ""


def test_an_unreadable_rev_keeps_the_rerun(tmp_path):
    root = two_revs(tmp_path, declared(), declared())
    r = seam_section_run(root, a="no-such-rev")
    assert r.returncode == 2 and "no AGENTS.md could be read at no-such-rev" in r.stderr


def test_an_edit_in_a_subsection_of_the_seam_section_is_a_change(tmp_path):
    before = declared() + "\n### Scope\n\nA doc edit runs all suites.\n\n## Next\n\nx\n"
    root = two_revs(tmp_path, before, before.replace("all suites", "one suite"))
    assert_differs(root)


# --- #1975: only the commands the merge would run are compared --------------


def test_a_prose_only_edit_to_the_seam_section_reads_same(tmp_path):
    before = declared() + "\nThe gate is slow but thorough; see the history.\n"
    after = (
        declared()
        .replace("the live editor", "the live editor and the CDN")
        .replace("over the changed suites", "over every changed suite")
        + "\nThe gate is thorough but slow.\n"
    )
    r = seam_section_run(two_revs(tmp_path, before, after))
    assert (r.returncode, r.stdout.strip()) == (0, "same")


def test_a_changed_narrowed_command_reads_differs(tmp_path):
    root = two_revs(
        tmp_path,
        declared(),
        declared().replace("--changed origin/main", "--changed origin/dev"),
    )
    r = seam_section_run(root)
    assert r.returncode == 1 and "differs" in r.stdout


def test_a_changed_seam_command_reads_differs(tmp_path):
    root = two_revs(
        tmp_path,
        declared(),
        declared().replace("`bash tests/all.sh`", "`bash tests/other.sh`"),
    )
    assert_differs(root)


def test_an_added_extra_run_sentence_reads_differs(tmp_path):
    extra = "\nA change to `package.json` also runs `npm run test:live`.\n"
    root = two_revs(tmp_path, declared(), declared() + extra)
    assert_differs(root)


def test_a_removed_extra_run_sentence_reads_differs(tmp_path):
    extra = "\nA change to `package.json` also runs `npm run test:live`.\n"
    root = two_revs(tmp_path, declared() + extra, declared())
    assert_differs(root)


# --- #1975 review round: blocks, fences, and what counts as gate text -------

EXTRA = "\nA puzzle update runs only that puzzle's tests while it is\nbuilt, for a change confined to puzzles/<name>/.\n"


def test_an_edit_on_the_wrapped_second_line_of_a_run_sentence_reads_differs(tmp_path):
    root = two_revs(
        tmp_path,
        declared() + EXTRA,
        declared() + EXTRA.replace("puzzles/<name>/", "puzzles/ or rules/"),
    )
    assert_differs(root)


def test_a_rerun_sentence_counts_as_gate_text(tmp_path):
    root = two_revs(
        tmp_path,
        declared() + "\nA lib edit reruns the live suite.\n",
        declared() + "\nA lib edit reruns the full live suite.\n",
    )
    assert_differs(root)


def test_an_edit_to_a_command_inside_a_fence_reads_differs(tmp_path):
    before = declared() + "\n```sh\nnpm test live\n```\n"
    root = two_revs(tmp_path, before, before.replace("live", "e2e"))
    assert_differs(root)


def test_a_blind_to_edit_that_mentions_running_reads_same(tmp_path):
    before = declared().replace("the live editor", "what runs only in a browser")
    root = two_revs(tmp_path, before, before.replace("a browser", "Chrome"))
    assert (seam_section_run(root).returncode,) == (0,)


def test_an_edit_to_prose_naming_a_backticked_file_reads_same(tmp_path):
    before = declared() + "\nThe helper list lives in `tests/helpers.txt`.\n"
    root = two_revs(
        tmp_path, before, before.replace("tests/helpers.txt", "tests/other.txt")
    )
    assert (seam_section_run(root).returncode,) == (0,)


# --- #2066: an extra run the worker's report names ---------------------------

HEAD = "a" * 40
OTHER = "b" * 40
NPM = "npm run test:tampermonkey"


def extra_ran(report, command=NPM, head=HEAD):
    r = subprocess.run(
        [sys.executable, SCRIPT, "extra-ran", "--head", head, "--command", command],
        input=report,
        capture_output=True,
        text=True,
    )
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def test_an_extra_run_named_at_the_head_with_passes_and_no_failure_is_covered():
    report = f"Extra run at: {HEAD} | {NPM} | 19 pass, 0 fail\n"
    assert extra_ran(report) == (0, "19 pass, 0 fail", "")


def test_the_matching_line_is_found_among_other_report_lines_and_other_runs():
    report = (
        f"PR up: x\nSeam run at: {HEAD}\nExtra run at: {HEAD} | npm run test:fuzz:smoke | 90 pass, 0 fail\n"
        f"Extra run at: {HEAD} | {NPM} | 19 pass, 0 fail\n"
    )
    assert extra_ran(report) == (0, "19 pass, 0 fail", "")


@pytest.mark.parametrize(
    "report, why",
    [
        ("", "no `Extra run at:` line"),
        (f"Extra run at: {OTHER} | {NPM} | 19 pass, 0 fail\n", "not at"),
        (
            f"Extra run at: {HEAD} | npm run test:fuzz:smoke | 90 pass, 0 fail\n",
            "no `Extra run at:` line",
        ),
        (f"Extra run at: {HEAD} | {NPM} | 19 pass, 1 fail\n", "failure"),
        (f"Extra run at: {HEAD} | {NPM} | 0 pass, 0 fail\n", "no pass"),
        (f"Extra run at: {HEAD} | {NPM} | all green\n", "no pass count"),
        (
            f"Extra run at: {HEAD[:7]} | {NPM} | 19 pass, 0 fail\n",
            "not a full 40-character",
        ),
        (f"Extra run at: {HEAD} | {NPM} | 19 pass, 0 fail, 3 error\n", "no pass count"),
        (
            f"> Extra run at: {HEAD} | {NPM} | 19 pass, 0 fail\n",
            "no `Extra run at:` line",
        ),
        (
            f"Extra run at: {HEAD} | {NPM} | 19 pass, 0 fail\nExtra run at: {HEAD} | {NPM} | 19 pass, 2 fail\n",
            "failure",
        ),
    ],
)
def test_an_extra_run_the_report_does_not_vouch_for_keeps_the_rerun(report, why):
    code, out, err = extra_ran(report)
    assert (code, out) == (1, "") and why in err


def test_a_command_is_matched_whole_not_as_a_prefix():
    report = f"Extra run at: {HEAD} | {NPM}:extra | 19 pass, 0 fail\n"
    assert extra_ran(report)[0] == 1


NEVER = (
    declared()
    + f"\nA header change also runs `{NPM}`. The merge skip rule never skips it.\n"
)
NEVER_ALONE = declared() + "\nThe merge rule never skips it.\n"


def test_a_seam_section_that_never_skips_the_run_keeps_the_rerun_though_the_report_vouches(
    tmp_path,
):
    root, git = init_repo(tmp_path)
    (root / "AGENTS.md").write_text(NEVER)
    git("add", ".")
    git("commit", "-qm", "c")
    r = subprocess.run(
        [
            sys.executable,
            SCRIPT,
            "extra-ran",
            "--head",
            HEAD,
            "--command",
            NPM,
            "--root",
            str(root),
            "--rev",
            "HEAD",
        ],
        input=f"Extra run at: {HEAD} | {NPM} | 19 pass, 0 fail\n",
        capture_output=True,
        text=True,
    )
    assert r.returncode == 1 and "never skipped" in r.stderr
    assert "Traceback" not in r.stderr, r.stderr


def test_a_seam_section_without_that_sentence_lets_a_vouched_run_skip(tmp_path):
    root, git = init_repo(tmp_path)
    (root / "AGENTS.md").write_text(
        declared() + f"\nA header change also runs `{NPM}`.\n"
    )
    git("add", ".")
    git("commit", "-qm", "c")
    r = subprocess.run(
        [
            sys.executable,
            SCRIPT,
            "extra-ran",
            "--head",
            HEAD,
            "--command",
            NPM,
            "--root",
            str(root),
            "--rev",
            "HEAD",
        ],
        input=f"Extra run at: {HEAD} | {NPM} | 19 pass, 0 fail\n",
        capture_output=True,
        text=True,
    )
    assert (r.returncode, r.stdout.strip()) == (0, "19 pass, 0 fail")


def test_editing_the_never_skip_sentence_reads_differs_though_it_says_nothing_runs(
    tmp_path,
):
    root = two_revs(
        tmp_path,
        NEVER_ALONE,
        NEVER_ALONE.replace("never skips it", "skips it when the report names it"),
    )
    assert_differs(root)


def test_a_listing_line_is_not_gate_text():
    plain = seam_gate.gate_text(seam_gate.seam_section(SEAM_HEAD))
    with_listing = (
        SEAM_HEAD + "- **Listing**: `node t.mjs --list`, which runs nothing\n"
    )
    assert seam_gate.gate_text(seam_gate.seam_section(with_listing)) == plain


# --- #2959: no key documented as not gate text is gate text ----------------


def _classified(label):
    """The lowercased keys on closing-ticket.md's `<label>:` line."""
    doc = (ROOT / "implement-spec/references/closing-ticket.md").read_text()
    lines = [x for x in doc.splitlines() if x.startswith(f"{label}: ")]
    assert len(lines) == 1, f"closing-ticket.md needs one `{label}:` line"
    keys = {x.lower() for x in re.findall(r"`([^`]+)`", lines[0])}
    assert keys, f"the `{label}:` line names no key"
    return sorted(keys)


def _keys_read():
    """Every key `seam_declaration.py` looks up in a declaration, read from its
    source so a new one is seen with no list to update. A lookup this cannot
    read fails, never skips."""
    tree = ast.parse((ROOT / "implement/seam_declaration.py").read_text())
    loops = {}  # loop variable -> the literals its `for` gives it
    for node in ast.walk(tree):
        if isinstance(node, ast.For) and isinstance(node.iter, ast.Tuple):
            rows = ast.literal_eval(node.iter)
            for name, column in zip(node.target.elts, zip(*rows)):
                loops[name.id] = column
    keys = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            source = ast.unparse(node.value)
            if source.startswith(("declaration(", "section_keys(")):
                target = ast.unparse(node.targets[0]).strip("()")
                assert target.split(",")[0] == "found", source
        looked_up = []
        if isinstance(node, ast.Subscript) and ast.unparse(node.value) == "found":
            looked_up = [node.slice]
        elif isinstance(node, ast.Compare):
            if isinstance(node.ops[0], ast.In | ast.NotIn):
                if ast.unparse(node.comparators[0]) == "found":
                    looked_up = [node.left]
        elif isinstance(node, ast.Call) and ast.unparse(node.func) == "found.get":
            looked_up = node.args[:1]
        for key in looked_up:
            if isinstance(key, ast.Constant):
                keys.add(key.value)
            else:
                keys.update(loops[key.id])  # KeyError: an unreadable lookup
    return keys


def test_every_key_the_declaration_reader_reads_is_classified():
    read = _keys_read()
    assert {"seam", "narrowed", "advisory checks", "visual paths"} <= read
    gate, not_gate = set(_classified("Gate text")), set(_classified("Not gate text"))
    assert not gate & not_gate
    assert read - gate - not_gate == set()


def _gate_text_of(key):
    """The gate text of a section declaring only `key`, its prose holding a
    run word."""
    return seam_gate.gate_text(
        f"## End-to-end seam\n\n- **{key}**: `marker` (the PR fuzz runs it)\n"
    )


@pytest.mark.parametrize("key", _classified("Not gate text"))
def test_a_key_documented_as_not_gate_text_is_not_in_the_gate_text(key):
    assert "marker" not in _gate_text_of(key)


@pytest.mark.parametrize("key", _classified("Gate text"))
def test_a_key_documented_as_gate_text_is_in_the_gate_text(key):
    assert "marker" in _gate_text_of(key)

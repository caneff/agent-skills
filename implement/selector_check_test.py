"""`implement/selector_check.py`: `command` prints the repo's per-change
command, at a rev and against a base, and drops a slice's local run where CI
is declared. The listing step and its PR comment are `seam_listing_test.py`'s.

Seam: the real script as a subprocess against a throwaway repo whose
`AGENTS.md` declares a `Narrowed` line. What the seam modules' suites share is
`selector_check_testlib.py`. Every refusal case asserts the reason it names,
so a refusal for some other cause does not pass for the one under test
(`AGENTS.md` § Recurring defect classes, class 3).

(Also: `selector_check.py ci`: whether a repo declares that its CI runs the seam.)
"""

import subprocess
import sys

import pytest
import seam_declaration
from selector_check_testlib import (
    CI_LINE,
    SCRIPT,
    assert_differs,
    declared,
    init_repo,
    run_script,
    two_revs,
    verdict,
    with_ci,
)


def resolve(tmp_path, agents):
    root = tmp_path / "repo"
    root.mkdir()
    if agents is not None:
        (root / "AGENTS.md").write_text(agents)
    return subprocess.run(
        [sys.executable, SCRIPT, "command", "--root", str(root)],
        capture_output=True,
        text=True,
    )


SEAM_ONLY = "## End-to-end seam\n\n- **Seam**: `npm test` — every suite\n- **Blind to**: the live editor\n"


def test_command_prints_the_narrowed_command_when_one_is_declared(tmp_path):
    r = resolve(tmp_path, declared(narrowed=True))
    assert (r.returncode, r.stdout, r.stderr) == (
        0,
        "bash tests/all.sh --changed origin/main\n",
        "",
    )


def test_command_falls_back_to_the_seam_when_no_narrowed_line_is_declared(tmp_path):
    r = resolve(tmp_path, SEAM_ONLY)
    assert (r.returncode, r.stdout, r.stderr) == (0, "npm test\n", "")


@pytest.mark.parametrize(
    "agents, why",
    [
        (
            "## End-to-end seam\n\n- **Blind to**: everything\n",
            "declares neither a `Narrowed` nor a `Seam` line",
        ),
        ("# Notes\n\nno seam here\n", "has no `## End-to-end seam` section"),
        (None, "no AGENTS.md"),
        (
            "## End-to-end seam\n\n- **Seam**: `npm test`\n- **Narrowed**:\n",
            "the `Narrowed` line names no command",
        ),
        ("## End-to-end seam\n\n- **Seam**: **\n", "the `Seam` line names no command"),
    ],
)
def test_command_exits_non_zero_naming_the_gap_and_prints_no_command(
    tmp_path, agents, why
):
    r = resolve(tmp_path, agents)
    assert r.returncode == 1
    assert "Traceback" not in r.stderr, r.stderr
    assert r.stdout == ""
    assert why in r.stderr


def based_repo(tmp_path):
    """A git repo whose base commit (`HEAD~1`) declares `echo base` as its
    `Narrowed` command and whose tip, the PR merged in, declares `echo pr`."""
    root, git = init_repo(tmp_path)
    for name in ("base", "pr"):
        (root / "AGENTS.md").write_text(
            f"## End-to-end seam\n\n- **Seam**: `true`\n- **Narrowed**: `echo {name}`\n"
        )
        git("add", ".")
        git("commit", "-qm", name)
    return root


def test_command_at_a_rev_reads_that_revs_section_not_the_working_tree(tmp_path):
    # A PR that edits its own seam section must not choose the command that gates it.
    root = based_repo(tmp_path)
    r = subprocess.run(
        [sys.executable, SCRIPT, "command", "--root", str(root), "--rev", "HEAD~1"],
        capture_output=True,
        text=True,
    )
    assert (r.returncode, r.stdout, r.stderr) == (0, "echo base\n", "")


def test_command_at_a_rev_with_no_agents_file_names_the_rev(tmp_path):
    root = based_repo(tmp_path)
    r = subprocess.run(
        [sys.executable, SCRIPT, "command", "--root", str(root), "--rev", "HEAD~2"],
        capture_output=True,
        text=True,
    )
    assert (r.returncode, r.stdout) == (1, "")
    assert "no AGENTS.md could be read at HEAD~2" in r.stderr


def test_list_and_comment_at_a_rev_record_the_command_the_rev_declares(tmp_path):
    root = based_repo(tmp_path)
    state = str(tmp_path / "state.json")
    listed = subprocess.run(
        [
            sys.executable,
            SCRIPT,
            "list",
            "--root",
            str(root),
            "--state",
            state,
            "--rev",
            "HEAD~1",
        ],
        capture_output=True,
        text=True,
    )
    assert listed.returncode == 0, listed.stderr
    r = subprocess.run(
        [
            sys.executable,
            SCRIPT,
            "comment",
            "--root",
            str(root),
            "--state",
            state,
            "--rev",
            "HEAD~1",
        ],
        capture_output=True,
        text=True,
    )
    assert verdict(r).startswith("selector: listed 1 suite from `echo base --list`"), (
        r.stdout
    )


def test_the_resolvers_refusal_prefix_is_the_one_drain_reads(tmp_path):
    from selector_check import UNDECLARED

    assert resolve(tmp_path, None).stderr.startswith(UNDECLARED)


# --- #1895: the narrowed command diffs against the PR's base ---------------


def test_command_base_replaces_the_changed_ref_so_a_slice_diffs_against_its_spec_branch(
    tmp_path,
):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "AGENTS.md").write_text(declared(narrowed=True))
    r = run_script("command", "--root", str(root), "--base", "origin/spec-7")
    assert (r.returncode, r.stdout, r.stderr) == (
        0,
        "bash tests/all.sh --changed origin/spec-7\n",
        "",
    )


def test_command_base_leaves_a_command_with_no_changed_flag_alone(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "AGENTS.md").write_text(SEAM_ONLY)
    r = run_script("command", "--root", str(root), "--base", "origin/spec-7")
    assert (r.returncode, r.stdout) == (0, "npm test\n")


# --- #2277: a repo that declares its CI runs the seam drops the slice's local run


def test_the_ci_line_reads_declared():
    assert seam_declaration.ci_in(with_ci()) == (True, None)


@pytest.mark.parametrize(
    "agents, why",
    [
        (declared(), "no `CI` line"),
        (with_ci("- **CI**: runs the seam on PRs\n"), "not the declaration"),
        (with_ci("- **CI**:\n"), "not the declaration"),
        (
            with_ci("- **CI**: runs the seam on PRs into spec-<p>, sometimes\n"),
            "not the declaration",
        ),
        ("# Notes\n", "no `## End-to-end seam` section"),
        (declared() + "```\n" + CI_LINE + "```\n", "no `CI` line"),
    ],
)
def test_no_ci_line_or_a_malformed_one_reads_not_declared_with_its_reason(agents, why):
    declared_, reason = seam_declaration.ci_in(agents)
    assert declared_ is False
    assert why in reason


def slice_command(tmp_path, agents):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "AGENTS.md").write_text(agents)
    return subprocess.run(
        [
            sys.executable,
            SCRIPT,
            "command",
            "--root",
            str(root),
            "--slice",
            "--base",
            "origin/spec-9",
        ],
        capture_output=True,
        text=True,
    )


def test_a_declared_repo_prints_no_local_suite_command_for_a_slice(tmp_path):
    r = slice_command(tmp_path, with_ci())
    assert (r.returncode, r.stdout) == (0, "")
    assert "CI is declared" in r.stderr


def test_an_undeclared_repo_prints_todays_command_for_a_slice(tmp_path):
    r = slice_command(tmp_path, declared())
    assert (r.returncode, r.stdout) == (
        0,
        "bash tests/all.sh --changed origin/spec-9\n",
    )


def test_a_malformed_ci_line_prints_todays_command_for_a_slice(tmp_path):
    r = slice_command(tmp_path, with_ci("- **CI**: runs the seam\n"))
    assert (r.returncode, r.stdout) == (
        0,
        "bash tests/all.sh --changed origin/spec-9\n",
    )


def test_adding_the_ci_line_reads_differs_for_the_seam_skip(tmp_path):
    root = two_revs(tmp_path, declared(), with_ci())
    assert_differs(root)


def test_a_declared_repo_still_prints_the_command_when_the_run_is_not_a_slices(
    tmp_path,
):
    r = resolve(tmp_path, with_ci())
    assert (r.returncode, r.stdout) == (0, "bash tests/all.sh --changed origin/main\n")


@pytest.mark.parametrize(
    "value",
    [
        "runs the seam on PRs into spec-<p>.",
        "Runs  the seam\ton PRs into spec-<p>",
        "RUNS THE SEAM ON PRS INTO SPEC-<P>",
    ],
)
def test_the_ci_declaration_ignores_case_whitespace_and_a_trailing_period(value):
    assert seam_declaration.ci_in(declared() + f"- **CI**: {value}\n") == (True, None)


def test_rewording_the_ci_line_reads_differs_whatever_its_words(tmp_path):
    root = two_revs(
        tmp_path, declared() + "- **CI**: nightly\n", declared() + "- **CI**: weekly\n"
    )
    assert_differs(root)


# --- #2601: a `Slice` key declares a repo's slice scope, and `command --slice` prints it

SLICE_LINE = "- **Slice**: `npm test && bash scope.sh --changed origin/main`\n"


def test_a_slice_key_is_what_command_slice_prints_and_command_still_prints_narrowed(
    tmp_path,
):
    agents = declared() + SLICE_LINE
    r = slice_command(tmp_path, agents)
    assert (r.returncode, r.stdout) == (
        0,
        "npm test && bash scope.sh --changed origin/spec-9\n",
    )
    plain_dir = tmp_path / "plain"
    plain_dir.mkdir()
    plain = resolve(plain_dir, agents)
    assert (plain.returncode, plain.stdout) == (
        0,
        "bash tests/all.sh --changed origin/main\n",
    )


def test_a_slice_key_with_no_changed_flag_says_base_had_no_effect(tmp_path):
    r = slice_command(tmp_path, declared() + "- **Slice**: `npm test`\n")
    assert (r.returncode, r.stdout) == (0, "npm test\n")
    assert "--base origin/spec-9 had no effect" in r.stderr


def test_a_declared_ci_outranks_a_slice_key(tmp_path):
    r = slice_command(tmp_path, with_ci(CI_LINE + SLICE_LINE))
    assert (r.returncode, r.stdout) == (0, "")
    assert "CI is declared" in r.stderr


def test_a_slice_key_naming_no_command_is_refused_not_read_as_none(tmp_path):
    r = slice_command(tmp_path, declared() + "- **Slice**: **\n")
    assert (r.returncode, r.stdout) == (1, "")
    assert "`Slice` line names no command" in r.stderr


def test_a_slice_key_is_read_at_the_rev_not_the_working_tree(tmp_path):
    root, git = init_repo(tmp_path)
    (root / "AGENTS.md").write_text(declared() + "- **Slice**: `echo committed`\n")
    git("add", "AGENTS.md")
    git("commit", "-qm", "base")
    (root / "AGENTS.md").write_text(declared() + "- **Slice**: `echo edited`\n")
    r = run_script("command", "--root", str(root), "--slice", "--rev", "HEAD")
    assert (r.returncode, r.stdout) == (0, "echo committed\n")


def test_adding_a_slice_key_reads_differs_for_the_seam_skip(tmp_path):
    root = two_revs(tmp_path, declared(), declared() + SLICE_LINE)
    assert_differs(root)


def test_a_slice_line_with_several_spans_is_refused_not_cut_to_its_first(tmp_path):
    r = slice_command(
        tmp_path, declared() + "- **Slice**: `npm test`, `npm run lint`\n"
    )
    assert (r.returncode, r.stdout) == (1, "")
    assert "several backtick spans" in r.stderr


def slice_declared(tmp_path, agents):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "AGENTS.md").write_text(agents)
    return run_script("slice", "--root", str(root))


def test_the_slice_subcommand_says_declared_only_for_a_slice_key(tmp_path):
    r = slice_declared(tmp_path, declared() + SLICE_LINE)
    assert (r.returncode, r.stdout) == (0, "declared\n")


def test_the_slice_subcommand_refuses_with_no_key_or_a_broken_one(tmp_path):
    for name, agents in (
        ("none", declared()),
        ("empty", declared() + "- **Slice**: **\n"),
        ("many", declared() + "- **Slice**: `a`, `b`\n"),
    ):
        d = tmp_path / name
        d.mkdir()
        r = slice_declared(d, agents)
        assert (r.returncode, r.stdout) == (1, ""), name
        assert "selector_check.py slice: not declared" in r.stderr, name


def test_ci_subcommand_exits_0_declared_and_1_not_declared_with_why(tmp_path):
    root = two_revs(tmp_path, declared(), with_ci())
    ok = run_script("ci", "--root", str(root), "--rev", "HEAD", home=root.parent)
    no = run_script("ci", "--root", str(root), "--rev", "HEAD~1", home=root.parent)
    assert (ok.returncode, ok.stdout.strip()) == (0, "declared")
    assert no.returncode == 1 and "no `CI` line" in no.stderr
    assert "Traceback" not in no.stderr, no.stderr


def test_ci_subcommand_with_no_agents_file_is_not_declared(tmp_path):
    r = run_script("ci", "--root", str(tmp_path), home=tmp_path)
    assert r.returncode == 1 and "no AGENTS.md" in r.stderr
    assert "Traceback" not in r.stderr, r.stderr

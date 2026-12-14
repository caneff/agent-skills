"""`implement/selector_check.py`: `command` prints the repo's per-change
command, at a rev and against a base, and drops a slice's local run where CI
is declared. The listing step and its PR comment are `seam_listing_test.py`'s.

Seam: the real script as a subprocess against a throwaway repo whose
`AGENTS.md` declares a `Narrowed` line. The helpers the seam modules' suites
share live here. Every refusal case asserts the reason it names, so a refusal
for some other cause does not pass for the one under test (`AGENTS.md`
§ Recurring defect classes, class 3).
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
import fixture_identity

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import seam_declaration

SCRIPT = str(HERE / "selector_check.py")


def declared(narrowed=True):
    lines = [
        "## End-to-end seam",
        "",
        "- **Seam**: `bash tests/all.sh`",
        "- **Blind to**: the live editor",
    ]
    if narrowed:
        lines.append(
            "- **Narrowed**: `bash tests/all.sh --changed origin/main` over the changed suites"
        )
    return "\n".join(lines) + "\n"


def verdict(r):
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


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


def init_repo(tmp_path):
    """`(root, git)`: an empty repo under an isolated HOME and its git runner."""
    root = tmp_path / "repo"
    root.mkdir()
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(tmp_path),
        "GIT_CONFIG_NOSYSTEM": "1",
        **fixture_identity.env(),
    }

    def git(*args):
        subprocess.run(
            ["git", *args], cwd=root, env=env, check=True, capture_output=True
        )

    git("init", "-q")
    return root, git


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
    sys.path.insert(0, str(HERE))
    from selector_check import UNDECLARED

    assert resolve(tmp_path, None).stderr.startswith(UNDECLARED)


# --- #1895: the narrowed command diffs against the PR's base ---------------


def run_script(*args, home=None):
    env = (
        {**os.environ, "HOME": str(home), "GIT_CONFIG_NOSYSTEM": "1"} if home else None
    )
    return subprocess.run(
        [sys.executable, SCRIPT, *args], capture_output=True, text=True, env=env
    )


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


# Helpers the seam modules' suites share.
SEAM_HEAD = "## End-to-end seam\n\n- **Seam**: `npm test`\n- **Blind to**: x\n"


def two_revs(tmp_path, before, after):
    root, git = init_repo(tmp_path)
    for text in (before, after):
        if text is not None:
            (root / "AGENTS.md").write_text(text)
        git("add", ".")
        git("commit", "-qm", "c", "--allow-empty")
    return root


def seam_section_run(root, a="HEAD~1", b="HEAD"):
    return run_script(
        "seam-section",
        "--root",
        str(root),
        "--base-rev",
        a,
        "--head-rev",
        b,
        home=root.parent,
    )


def assert_differs(root):
    r = seam_section_run(root)
    assert r.returncode == 1 and r.stdout == "differs\n", r.stderr


# --- #2277: a repo that declares its CI runs the seam drops the slice's local run


CI_LINE = "- **CI**: runs the seam on PRs into spec-<p>\n"


def with_ci(line=CI_LINE):
    return declared() + line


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

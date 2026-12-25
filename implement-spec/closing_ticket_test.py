"""Tests for the spec's closing check.

One seam, named on the ticket: `body(...)` — the closing-check section's
generated body, asserted against a fixture repo that declares an end-to-end
seam and what that seam is blind to. On an earlier spec run the
then-separate closing ticket named no seam at all and the closing worker
stopped and asked; the seam that existed had already diverged from the
live editor inside that same spec, so naming it is necessary and not
sufficient.
"""
# ruff: noqa: F811  (`repo` is a fixture imported from closing_ticket_testlib)

import re
import subprocess
import sys

import closing_ticket as T
import pytest
from closing_ticket_testlib import DECLARED, GENERATOR, body, clean_env, repo  # noqa: F401


def test_the_body_is_a_section_for_the_integration_pr(repo):
    # A spec with more than one slice lands on main in one PR from its
    # integration branch, and the closing check runs there, not in the last
    # slice's body.
    got = body(repo(), spec=366, surfaces=[])
    assert got.startswith("## Closing check"), got
    assert "integration PR" in got, got
    assert "base `main`, head `spec-366`" in got, got
    assert "last slice" not in got, got
    assert "Close out the spec" not in got, got


def test_the_review_reads_the_integration_branch_and_no_sha_list(repo):
    # The integration branch holds this spec and current main, nothing else,
    # so the range is the review's own and the cherry-pick procedure is gone.
    got = body(repo(), spec=366, surfaces=[])
    review = got.split("### The spec-level review", 1)[1].split("###", 1)[0]
    assert "`origin/main...spec-366`" in review, review
    acceptance = got.split("### Acceptance criteria", 1)[1]
    assert "`origin/main...spec-366`" in acceptance, acceptance
    assert "/multi-axis-code-review origin/main" in got, got
    assert "gemini" not in got.lower(), got
    assert "git cherry-pick" not in got, got
    assert "merge shas" not in got, got
    assert not re.search(r"\b[0-9a-f]{7,40}\b", got), got


def test_the_review_is_keyed_on_the_spec_number(repo):
    got = body(repo(), spec=366, surfaces=[])
    assert "dispositions-366.jsonl" in got, got
    assert "fix-check.sh 366 origin/spec-366" in got, got


def test_the_fix_worker_runs_the_per_change_command_not_the_full_seam(repo):
    # The fix round runs what the resolver prints, as
    # `implement-spec/references/finish.md` step 4 says; the closing
    # check's run is the one full run besides the nightly backstop.
    got = body(repo(), spec=366, surfaces=[])
    review = got.split("### The spec-level review", 1)[1].split("###", 1)[0]
    assert "selector_check.py command --root ." in review, review
    assert "full seam" not in got, got


def test_main_is_merged_in_never_rebased(repo):
    got = body(repo(), spec=366, surfaces=[])
    assert "git merge --no-edit origin/main" in got, got
    assert "git rebase" not in got.split("```\n", 2)[1], got


def test_the_landed_slices_are_brought_in_before_main(repo):
    # The slices merge into origin/spec-366 on GitHub; the spec run's own
    # spec-366 stays where dispatch cut it until it takes them in, or
    # the review reads none of them.
    got = body(repo(), spec=366, surfaces=[])
    block = got.split("```\n", 2)[1]
    assert block.index("git merge --ff-only origin/spec-366") < block.index(
        "git merge --no-edit origin/main"
    ), block


def test_the_default_branch_is_never_assumed(repo):
    with pytest.raises(TypeError) as exc:
        T.body(repo(), spec=366, surfaces=[])
    assert "default" in str(exc.value), exc.value


def test_the_integration_pr_closes_every_slice_and_the_spec(repo):
    got = body(repo(), spec=366, surfaces=[])
    assert "`Closes #366`" in got, got
    assert "`Closes #<slice>`" in got, got


def test_a_spec_that_stays_open_refuses_the_spec_line_keeps_slice_lines(repo):
    # A spec that stays open must not get a demand for
    # `Closes #<spec>`: the section forbids it and still demands the slices'.
    got = body(repo(), spec=366, surfaces=[], keep_spec_open=True)
    assert "`Closes #<slice>`" in got, got
    assert "there is no `Closes #366`" in got, got
    assert "a bare `Closes #366`" not in got, got


def test_a_one_slice_spec_that_stays_open_refuses_the_spec_line(repo):
    got = body(repo(), spec=366, surfaces=[], one_slice=True, keep_spec_open=True)
    assert "there is no `Closes #366`" in got, got
    assert "The slice's own `Closes` line stays." in got, got
    assert "Add a bare `Closes #366`" not in got, got


def test_the_cli_takes_keep_spec_open(repo):
    out = subprocess.run(
        [
            sys.executable,
            GENERATOR,
            repo(),
            "366",
            "--one-slice",
            "--no-surface",
            "--keep-spec-open",
        ],
        capture_output=True,
        text=True,
    )
    assert out.returncode == 0, out.stderr
    assert "there is no `Closes #366`" in out.stdout, out.stdout


def test_the_default_branch_is_the_one_named(repo):
    got = body(repo(), spec=366, surfaces=[], default="trunk")
    assert "`origin/trunk...spec-366`" in got, got
    assert "base `trunk`" in got, got
    assert "origin/main" not in got, got


def test_a_one_slice_spec_gets_the_seam_in_its_slice_and_no_spec_review(repo):
    # A one-slice spec has no integration branch: its slice lands on
    # main with its own review wave, so the section goes in that slice's
    # body and names no spec-level review.
    got = body(repo(), spec=366, surfaces=[], one_slice=True)
    assert "grid rendering at 4x4 and 6x6" in got, got
    assert "`Closes #366`" in got, got
    assert "only slice" in got, got
    assert "spec-level review" not in got, got
    assert "spec-366" not in got, got
    assert "integration" not in got, got


def test_the_cli_reads_the_default_branch_off_the_repo(repo):
    root = repo()
    env = clean_env()
    for args in (
        ["init", "-q", "-b", "trunk"],
        ["remote", "add", "origin", root],
        ["symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/trunk"],
    ):
        subprocess.run(["git", "-C", root, *args], check=True, env=env)
    out = subprocess.run(
        [sys.executable, GENERATOR, root, "366", "--no-surface"],
        capture_output=True,
        text=True,
        env=env,
    )
    assert out.returncode == 0, out.stderr
    assert "`origin/trunk...spec-366`" in out.stdout, out.stdout


def test_the_cli_takes_a_one_slice_spec(repo):
    out = subprocess.run(
        [sys.executable, GENERATOR, repo(), "366", "--one-slice", "--no-surface"],
        capture_output=True,
        text=True,
    )
    assert out.returncode == 0, out.stderr
    assert "only slice" in out.stdout, out.stdout


def test_the_body_names_what_the_seam_is_blind_to(repo):
    got = body(repo(), spec=366, surfaces=[])
    assert "grid rendering at 4x4 and 6x6" in got, got
    assert "blind" in got.lower(), got


def test_a_surface_beyond_the_seam_buys_one_open_of_the_real_thing(repo):
    got = body(repo(), spec=366, surfaces=["the ring header in the live editor"])
    assert "the ring header in the live editor" in got, got
    assert "open of the real thing" in got, got


def test_with_no_surface_beyond_the_seam_the_body_asks_for_no_manual_open(repo):
    got = body(repo(), spec=366, surfaces=[])
    assert "open of the real thing" not in got, got


def test_the_cli_prints_the_body(repo):
    out = subprocess.run(
        [
            sys.executable,
            GENERATOR,
            repo(),
            "366",
            "--default",
            "main",
            "--surface",
            "the ring header in the live editor",
        ],
        capture_output=True,
        text=True,
    )
    assert out.returncode == 0, out.stderr
    assert "open of the real thing" in out.stdout, out.stdout
    assert "origin/main...spec-366" in out.stdout, out.stdout


def test_the_cli_fails_loud_when_no_seam_is_declared(repo):
    out = subprocess.run(
        [
            sys.executable,
            GENERATOR,
            repo(agents="# Fixture repo\n"),
            "366",
            "--default",
            "main",
            "--no-surface",
        ],
        capture_output=True,
        text=True,
    )
    assert out.returncode == 1, out.stdout
    assert "Traceback" not in out.stderr, out.stderr
    assert "End-to-end seam" in out.stderr, out.stderr


def test_the_surfaces_question_must_be_answered(repo):
    # Not "no surfaces by default": the failure this guards was a
    # surface nobody asked about. An unanswered question is refused, an
    # explicit none is fine.
    with pytest.raises(T.SeamError) as exc:
        body(repo(), spec=366)
    assert "surface" in str(exc.value), exc.value


def test_the_body_says_where_the_test_goes(repo):
    got = body(repo(), spec=366, surfaces=[])
    assert "`npm run test:e2e` over the headless solver bundle" in got, got
    assert "runs it" in got, got


def test_the_cli_takes_an_explicit_none_for_the_surfaces(repo):
    out = subprocess.run(
        [sys.executable, GENERATOR, repo(), "366", "--default", "main", "--no-surface"],
        capture_output=True,
        text=True,
    )
    assert out.returncode == 0, out.stderr
    assert "open of the real thing" not in out.stdout, out.stdout


def test_the_cli_refuses_an_unanswered_surfaces_question(repo):
    out = subprocess.run(
        [sys.executable, GENERATOR, repo(), "366", "--default", "main"],
        capture_output=True,
        text=True,
    )
    assert out.returncode != 0, out.stdout
    assert "Traceback" not in out.stderr, out.stderr
    assert "surface" in (out.stderr + out.stdout), out.stderr


# --- what becomes of the end-to-end test after it passes (#1957) ---


@pytest.mark.parametrize("one_slice", [False, True])
def test_the_body_says_what_becomes_of_the_test_after_it_passes(repo, one_slice):
    got = body(repo(), spec=366, surfaces=[], one_slice=one_slice)
    assert "### After it passes" in got, got
    # the stated test, not examples alone
    assert "Can ordinary later work make it false?" in got, got
    assert "It is removed." in got and "It is moved into the ordinary suite" in got, got
    assert "listed and green" in got, got
    assert "no spec number in the name" in got, got
    assert "names the stronger test" in got, got
    # evidence is recorded before the file goes
    assert "comment on spec #366" in got, got
    assert got.index("comment on spec #366") < got.index("Can ordinary"), got


@pytest.mark.parametrize("one_slice", [False, True])
def test_the_body_ends_with_no_spec_numbered_test_file(repo, one_slice):
    got = body(repo(), spec=366, surfaces=[], one_slice=one_slice)
    assert re.search(r"- \[ \] .*not left as a spec-numbered test file", got), got
    assert "grep -E 'spec[-_]?366(" in got, got


def test_the_integration_form_removes_it_in_the_integration_pr(repo):
    got = body(repo(), spec=366, surfaces=[])
    assert "integration PR" in got.split("### After it passes")[1], got


def test_the_one_slice_form_removes_it_in_the_slice_pr(repo):
    after = body(repo(), spec=366, surfaces=[], one_slice=True).split(
        "### After it passes"
    )[1]
    assert "this slice's PR" in after, after
    assert "integration" not in after, after


def test_the_integration_form_moves_checks_before_the_spec_level_review(repo):
    got = body(repo(), spec=366, surfaces=[])
    assert got.index("### After it passes") < got.index("### The spec-level review"), (
        got
    )


LONG_SEAM = """# Fixture repo

## End-to-end seam

- **Seam**: `bash tests/all.sh`
  (narrowed with `--changed origin/main` on a small diff; the full run
  covers every suite)

  A second paragraph that explains when the run widens.
- **Blind to**: the live app
"""


def _acceptance_line(got):
    return next(ln for ln in got.splitlines() if "runs it green" in ln)


def test_the_acceptance_line_carries_only_the_seam_command(repo):
    # The whole Seam bullet, paragraphs included, was quoted inside one
    # pair of backticks on the acceptance line (#2049).
    got = body(repo(agents=LONG_SEAM), spec=9, surfaces=[])
    line = _acceptance_line(got)
    assert "`bash tests/all.sh` runs it green" in line, line
    assert "narrowed" not in line and "second paragraph" not in line, line


def test_the_seam_section_keeps_the_full_bullet(repo):
    got = body(repo(agents=LONG_SEAM), spec=9, surfaces=[])
    assert "second paragraph that explains when the run widens" in got, got


def test_a_seam_with_no_leading_command_span_is_quoted_whole(repo):
    got = body(
        repo(
            agents=DECLARED.replace("`npm run test:e2e` over", "npm run test:e2e over")
        ),
        spec=9,
        surfaces=[],
    )
    assert (
        "`npm run test:e2e over the headless solver bundle` runs it green"
        in _acceptance_line(got)
    )


def test_a_seam_opening_with_prose_quotes_its_first_command_span(repo):
    # The reader the backstop runs the seam with takes the first span anywhere.
    got = body(
        repo(
            agents=LONG_SEAM.replace(
                "`bash tests/all.sh`", "Run `just test` over the bundle"
            )
        ),
        spec=9,
        surfaces=[],
    )
    assert "`just test` runs it green" in _acceptance_line(got)


def test_a_seam_whose_command_span_is_blank_is_refused(repo):
    with pytest.raises(T.SeamError, match="command is empty"):
        body(
            repo(agents=LONG_SEAM.replace("`bash tests/all.sh`", "` `")),
            spec=9,
            surfaces=[],
        )


def test_seam_command_adds_its_import_path_once(repo):
    # Every call used to insert the implement/ directory again (#3100).
    T.seam_command("`bash tests/all.sh` runs it")
    before = list(sys.path)
    T.seam_command("`bash tests/all.sh` runs it")
    T.seam_command("`bash tests/all.sh` runs it")
    assert sys.path == before


CI_DECLARED = DECLARED + "- **CI**: runs the seam on PRs into spec-<p>\n"


@pytest.mark.parametrize("one_slice", [False, True])
def test_a_repo_whose_ci_runs_the_seam_asks_for_no_full_local_run_3282(
    repo, one_slice
):
    got = body(repo(CI_DECLARED), spec=366, surfaces=[], one_slice=one_slice)
    acceptance = got.split("### Acceptance criteria", 1)[1]
    assert "npm run test:e2e" not in acceptance, acceptance
    assert "full seam is CI's run" in acceptance, acceptance
    assert "selector_check.py command --root ." in acceptance, acceptance
    assert "integration PR's" not in acceptance, acceptance
    assert "one full run" not in got, got
    if not one_slice:
        assert "selector_check.py command --root ." in got, got
        assert "the full seam is CI's run, never a local one" in got, got


def test_a_repo_without_the_ci_line_keeps_the_full_local_run_3282(repo):
    got = body(repo(), spec=366, surfaces=[])
    assert "`npm run test:e2e` runs it green before the file goes" in got, got
    assert "one full run besides the nightly backstop" in got, got
    assert "CI" not in got, got


def test_a_blank_seam_command_is_refused_where_ci_is_declared_3282(repo):
    blank = CI_DECLARED.replace("`npm run test:e2e`", "` `")
    with pytest.raises(T.SeamError):
        body(repo(blank), spec=366, surfaces=[])

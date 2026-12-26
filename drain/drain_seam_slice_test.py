"""The seam of a PR into `spec-<n>` in a repo that declares a `Slice` line."""

import subprocess
from pathlib import Path

import drain_config
import drain_seam
import pytest
from drain_seam_extra_test import extra_env, extra_judge_runs, set_extra
from drain_testlib import AT_HEAD, declare, merged_into, pr_comments


def test_a_slice_under_a_declared_slice_scope_owes_no_extra_run(sb):
    set_extra(sb)
    declare(sb, "- **Slice**: `true`")
    sb.spec_state()
    env = extra_env(SEAM_AT=AT_HEAD)
    r = sb.drain("--anchor", "1", "--once", env=env)
    assert merged_into(sb) == [["102", "spec-1"]], r.stdout
    assert sb.seam_runs() == [] and extra_judge_runs(sb) == []


def scoped(sb, value, narrowed="sh note.sh narrowed --changed origin/main"):
    """A repo whose `Slice` line is `value`; `note.sh` logs and lists by its arguments."""
    script = 'echo "$*" >> "$SEAM_LOG"\necho a.test.sh\ntest -z "$RED"\n'
    Path(sb.repo, "note.sh").write_text(script)
    sb.set_seam("sh note.sh full", narrowed=narrowed)
    declare(sb, f"- **Slice**: {value}")
    sb.spec_state()


def test_a_slice_with_no_green_run_runs_and_lists_the_slice_command(sb):
    scoped(sb, "`sh note.sh slice --changed origin/main`")
    r = sb.drain("--anchor", "1", "--once")
    assert merged_into(sb) == [["102", "spec-1"]], r.stdout
    ran = "slice --changed origin/spec-1"
    assert sb.seam_runs() == [f"{ran} --list", ran]
    (comment,) = pr_comments(sb)
    assert comment.startswith(
        f"selector: listed 1 suite from `sh note.sh {ran} --list`"
    )


def test_a_chained_slice_command_is_listed_by_the_listing_line(sb):
    scoped(sb, "`sh note.sh one && sh note.sh two`")
    declare(sb, "- **Listing**: `sh note.sh list --changed origin/main`")
    r = sb.drain("--anchor", "1", "--once")
    assert merged_into(sb) == [["102", "spec-1"]], r.stdout
    listing = "list --changed origin/spec-1"
    assert sb.seam_runs() == [listing, "one", "two"]
    (comment,) = pr_comments(sb)
    assert comment.startswith(f"selector: listed 1 suite from `sh note.sh {listing}`")
    # the command itself has no `--changed`: it is as wide as declared, and that is said
    assert "so it runs as declared, not against origin/spec-1" in r.stdout


def test_a_slice_listing_needs_no_narrowed_line(sb):
    scoped(sb, "`sh note.sh slice`", narrowed=None)
    sb.drain("--anchor", "1", "--once")
    (comment,) = pr_comments(sb)
    assert comment.startswith("selector: listed 1 suite from `sh note.sh slice --list`")


def test_a_red_slice_is_compared_by_the_slice_command_on_the_spec_branch(sb):
    scoped(sb, "`sh note.sh slice`")
    r = sb.drain("--anchor", "1", "--once", env={"RED": "1"})
    assert merged_into(sb) == []
    compared = "seam red: running `sh note.sh slice` on origin/spec-1 to compare"
    assert compared in r.stdout.splitlines(), r.stdout
    # the listing, the PR's run, the spec branch's run
    assert sb.seam_runs()[:3] == ["slice --list", "slice", "slice"]
    assert set(sb.seam_runs()) == {"slice --list", "slice"}


@pytest.mark.parametrize("at", [None, AT_HEAD], ids=["no-run", "worker-green"])
@pytest.mark.parametrize(
    ("value", "why"),
    [
        ("**", "the `Slice` line names no command"),
        ("`sh note.sh a`, `sh note.sh b`", "holds several backtick spans"),
    ],
)
def test_a_slice_line_that_names_no_one_command_merges_nothing(sb, value, why, at):
    scoped(sb, value)
    sb.drain("--anchor", "1", "--once", env={"SEAM_AT": at} if at else None)
    assert merged_into(sb) == []
    assert sb.seam_runs() == []
    assert why in sb.handed_comment(2)[0]


def test_a_slice_scope_is_run_when_the_declared_ci_ran_nothing(sb, monkeypatch):
    # `command --slice` prints no command here, and an empty one would pass as green
    scoped(sb, "`echo slice ran`")
    declare(sb, "- **CI**: runs the seam on PRs into spec-<p>")
    sb.git(sb.repo, "push", "-q", "origin", "main:spec-1")
    ran = []
    monkeypatch.setattr(
        drain_seam,
        "run_on_merged",
        lambda ctx, what, cmd, *_: ran.append(
            subprocess.run(
                ["sh", "-c", cmd], cwd=ctx.root, env=sb.env, capture_output=True
            )
        ),
    )
    ctx = drain_config.Ctx(sb.repo, "o/r", "origin/spec-1", sb.tmp, 2, 1, None, spec=1)
    drain_seam.seam(ctx, "h", Path(sb.tmp, "s.log"), 1, None, "implement-2")
    assert b"slice ran" in ran[0].stdout.splitlines()


def test_a_pr_into_main_runs_the_narrowed_command_whatever_the_slice_line_says(sb):
    scoped(sb, "**")
    sb.write_state({1: {}})
    r = sb.drain("--once")
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    ran = "narrowed --changed origin/main"
    assert sb.seam_runs() == [f"{ran} --list", ran]

"""Tests for `drain`: a spec run that fails. The seam and the sandbox:
`drain/drain_sandbox.py`.
"""

from drain_sandbox import read


def test_a_spec_run_that_fails_hands_the_spec_and_its_claimed_slices_over_and_closes_every_pane(
    sb,
):
    # Ticket 8 is another run's claim; 9's parent line names another repo, so its parent cannot be read.
    sb.spec_state(
        extra={
            8: {"labels": ["in-progress"]},
            9: {"labels": ["in-progress"], "body": "Part of other/repo#12\n"},
        }
    )
    sb.drain("--once", env={"SPEC_SLICES": "2 3", "FAIL_TICKETS": "1"})
    for n in (8, 9):
        assert sb.labels(n) == ["in-progress"], "not this spec's: left alone"
        assert ["agent", "get", f"repo-{n}"] not in sb.herdr_calls()
    for n in (1, 2, 3):
        assert "ready-for-human" in sb.labels(n)
        assert "in-progress" not in sb.labels(n)
        assert len(sb.handed_comment(n)) == 1
    assert "The worktree spec-1 is kept" in sb.handed_comment(1)[0]
    closes = [c for c in sb.herdr_calls() if c[:2] == ["pane", "close"]]
    assert len(closes) == 2, "each slice worker's pane, never the host session's"
    assert ["agent", "get", "repo-3"] in sb.herdr_calls()


def test_a_one_slice_spec_whose_run_lands_it_without_an_integration_pr_is_reported_landed(
    sb,
):
    sb.spec_state(slices=(2,))
    r = sb.drain("--once", env={"SPEC_SLICES": "2", "LIGHT": "1"})
    assert r.returncode == 0, r.stderr
    assert "#1  (landed on main, no PR)" in r.stdout
    assert "spec-1" in read(sb.cleanup_log)

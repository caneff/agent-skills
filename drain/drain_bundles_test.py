"""Tests for `drain_bundles`: the next pick, and how a bundle's end is filed."""

import drain_bundles
import drain_claims
import drain_config
import drain_errors
import drain_finish
import drain_shell
import drain_work


def test_the_consecutive_failure_stop_fires_at_the_counters_limit_and_names_the_log_dir():
    ctx = type("Ctx", (), {"log_dir": "/logs"})()
    assert (
        drain_bundles.consecutive_failure_stop(
            ctx, drain_config.MAX_CONSECUTIVE_FAILURES - 1
        )
        is None
    )
    stop = drain_bundles.consecutive_failure_stop(
        ctx, drain_config.MAX_CONSECUTIVE_FAILURES
    )
    assert (
        stop.startswith(
            f"{drain_config.MAX_CONSECUTIVE_FAILURES} bundles in a row went to Chris"
        )
        and "/logs" in stop
    )


def test_record_bundle_files_results_resets_failures_and_hands_a_failed_bundle_to_chris(
    monkeypatch,
):
    monkeypatch.setattr(drain_shell, "say", lambda text: None)
    ctx = type("Ctx", (), {"log_dir": "/logs"})()
    monkeypatch.setattr(
        drain_work,
        "hand_to_chris",
        lambda ctx, anchor, *_: [anchor, anchor + 1],
    )
    prog = drain_bundles.Progress(None)
    prog.started.append(1)
    prog.failures = 1
    ok = {
        "outcome": drain_finish.MERGED,
        "tickets": [1],
        "via": "PR #9",
        "sha": "abc",
        "note": "",
    }
    assert (
        drain_bundles.record_bundle(ctx, prog, 1, drain_config.TICKET, [ok], None)
        is None
    )
    assert (prog.merged, prog.done, prog.failures, prog.started) == ([ok], 1, 0, [])
    assert (
        drain_bundles.record_bundle(
            ctx, prog, 5, drain_config.TICKET, None, drain_errors.Failure("red seam")
        )
        is None
    )
    assert ([(b, str(r)) for b, r in prog.handed], prog.done, prog.failures) == (
        [([5, 6], "red seam")],
        3,
        1,
    )
    assert "in a row went to Chris" in drain_bundles.record_bundle(
        ctx, prog, 7, drain_config.TICKET, None, drain_errors.Failure("red seam")
    )


def test_next_anchor_says_why_an_empty_queue_has_no_anchor(monkeypatch):
    monkeypatch.setattr(drain_shell, "say", lambda text: None)
    monkeypatch.setattr(drain_claims, "resumable", lambda ctx, ended: (None, {}))
    monkeypatch.setattr(
        drain_work, "survey", lambda ctx, retry=True: ([], [], [], [], [], {})
    )
    prog = drain_bundles.Progress(None)
    assert drain_bundles.next_anchor(None, prog) is None
    assert prog.cause == "queue empty"


def test_next_anchor_keeps_the_tickets_a_resume_passed_over(monkeypatch):
    monkeypatch.setattr(drain_shell, "say", lambda text: None)
    monkeypatch.setattr(
        drain_claims, "resumable", lambda ctx, ended: (None, {7: "passed over"})
    )
    monkeypatch.setattr(
        drain_work, "survey", lambda ctx, retry=True: ([], [], [], [], [], {})
    )
    prog = drain_bundles.Progress(None)
    drain_bundles.next_anchor(None, prog)
    assert prog.mixed == {7: "passed over"}


def test_the_stop_line_names_what_a_red_seam_failure_had_red_on_main_3308():
    ctx = type("Ctx", (), {"log_dir": "/logs"})()
    red = drain_errors.Failure("seam red", on_main=("lint",), only_pr=("t",))
    plain = drain_errors.Failure("worker gone")
    handed = [([1], red), ([2], plain)]
    stop = drain_bundles.consecutive_failure_stop(ctx, 2, handed)
    assert "already red on main: lint" in stop and "red only on the PRs: t" in stop

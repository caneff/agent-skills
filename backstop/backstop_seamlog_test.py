"""What a night reports from the seam log: CPU overruns, the always-on count
and the time budget. Harness and seam: `backstop_sandbox`.
"""

import pytest
from backstop_core import Ctx
from backstop_sandbox import (
    FAKE_SEAM,
    failed_night,
    write,
)
from backstop_seamlog import seam_report


def test_green_night_reports_every_suite_over_its_cpu_budget(sb):
    """`tests/all.sh` does not fail an overrun, so the night's report
    is where one is read. The night stays green."""
    tip = sb.git(sb.repo, "rev-parse", "HEAD")
    out = sb.run("overbudget")
    assert out.returncode == 0, out.stderr
    assert sb.last_green() == tip
    for line in (
        "a/a_test.py: 30.1s cpu over its 25s budget",
        "c/c_test.py: 120.4s cpu over its 100s budget",
    ):
        assert line in out.stdout, out.stdout
    assert "b/b.test.sh" not in out.stdout
    [note] = sb.notes()
    assert note.startswith("backstop: me/repo green, 2 suites over their CPU budget|")
    assert "a/a_test.py" in note and "c/c_test.py" in note
    assert sb.tickets() == []


def test_green_night_reports_an_always_on_word_overrun(sb):
    """The always-on count is a reported number (#2016): the night names an
    overrun and notifies, and stays green."""
    tip = sb.git(sb.repo, "rev-parse", "HEAD")
    out = sb.run("alwayson")
    assert out.returncode == 0, out.stderr
    assert sb.last_green() == tip
    assert "backstop: always-on over budget: 1109 words against 1100" in out.stdout, (
        out.stdout
    )
    [note] = sb.notes()
    assert note.startswith(
        "backstop: me/repo green, always-on 1109 words over its 1100 budget|"
    ), note
    assert sb.tickets() == []


def test_green_night_counts_the_nights_in_a_row_the_time_budget_was_not_judged(sb):
    """Chris's ruling on #2071: a loaded box is not judged, and the nightly
    report counts those nights so a check that never judges is visible."""
    tip = sb.git(sb.repo, "rev-parse", "HEAD")
    for night in (1, 2):
        out = sb.run("unjudged")
        assert out.returncode == 0, out.stderr
        assert sb.last_green() == tip
        assert (
            f"backstop: time budget not judged, {night} "
            f"{'night' if night == 1 else 'nights'} in a row: load 12.3 at start"
        ) in out.stdout, out.stdout
    notes = sb.notes()
    assert [n.split("|")[0] for n in notes] == [
        "backstop: me/repo green, time budget not judged 1 night in a row",
        "backstop: me/repo green, time budget not judged 2 nights in a row",
    ], notes
    assert "load 12.3 at start" in notes[1]
    assert sb.tickets() == []


def test_a_judged_night_resets_the_count_and_a_night_without_the_line_keeps_it(sb):
    assert sb.run("unjudged").returncode == 0
    out = sb.run("green")  # a seam that prints no time-budget line
    assert out.returncode == 0 and "time budget" not in out.stdout, out.stdout
    assert "2 nights in a row" in sb.run("unjudged").stdout
    out = sb.run("judged")
    assert out.returncode == 0 and "time budget" not in out.stdout, out.stdout
    assert len(sb.notes()) == 2
    assert "not judged, 1 night in a row" in sb.run("unjudged").stdout


def test_an_unjudged_night_and_an_always_on_overrun_share_one_notice(sb):
    out = sb.run("unjudged_alwayson")
    assert out.returncode == 0, out.stderr
    [note] = sb.notes()
    assert note.startswith(
        "backstop: me/repo green, always-on 1109 words over its 1100 budget, "
        "time budget not judged 1 night in a row|"
    ), note


def test_green_night_names_an_always_on_count_that_was_not_taken(sb):
    out = sb.run("uncounted")
    assert out.returncode == 0, out.stderr
    assert "backstop: always-on word count was not taken" in out.stdout, out.stdout
    assert "over budget" not in out.stdout and sb.notes() == []


def test_always_on_overrun_is_read_past_a_comma_in_the_incomplete_reason(sb):
    out = sb.run("alwayson_comma")
    assert "backstop: always-on over budget: 1203 words against 1100" in out.stdout, (
        out.stdout
    )


def test_red_night_prints_the_overruns_of_the_suites_that_ran(sb):
    write(
        sb.repo / "seam.sh",
        FAKE_SEAM.replace(
            "  red)",
            '  red) echo "PASS a/a_test.py (30.1s cpu, over its 25s budget)"; echo "FAIL b/b.test.sh"; exit 1 ;;\n  red_old)',
        ),
    )
    sb.git(sb.repo, "commit", "-qam", "seam")
    sb.git(sb.repo, "push", "-q", "origin", "HEAD:main")
    out = failed_night(sb)
    assert "a/a_test.py: 30.1s cpu over its 25s budget" in out.stdout


def test_green_night_with_a_notifier_that_fails_exits_unsent(sb):
    write(sb.notify, "#!/bin/sh\nexit 1\n", 0o755)
    out = sb.run("overbudget")
    assert out.returncode == 3 and "notification not sent" in out.stderr
    assert sb.last_green(), "the night is still green"


def test_the_seam_report_reads_the_log_and_nothing_on_a_night_with_no_local_log(
    tmp_path,
):
    ctx = Ctx("/x", "o/r", "origin/main", tmp_path, None)
    write(
        tmp_path / "full-seam-o__r.log",
        "PASS a/a_test.py (30.1s cpu, over its 25s budget)\n"
        "always-on: total 1109 words, over its budget of 1100\n"
        "time budget: NOT JUDGED: load 12.3 at start\n",
    )
    report = seam_report(ctx, read_log=True)
    assert report.over == [("a/a_test.py", "30.1", "25")]
    assert report.words == ("1109", "1100") and not report.uncounted
    assert report.record_unjudged() == (1, "load 12.3 at start")
    empty = seam_report(ctx, read_log=False)
    assert (empty.over, empty.words, empty.uncounted) == ([], None, False)
    assert empty.record_unjudged() is None


@pytest.mark.parametrize(
    "overrun, uncounted",
    [("", True), ("always-on: total 1109 words, over its budget of 1100\n", False)],
)
def test_a_count_not_taken_is_reported_only_when_there_is_no_overrun(
    tmp_path, overrun, uncounted
):
    ctx = Ctx("/x", "o/r", "origin/main", tmp_path, None)
    write(
        tmp_path / "full-seam-o__r.log",
        overrun + "always-on: not counted (the checker failed)\n",
    )
    assert seam_report(ctx, read_log=True).uncounted is uncounted

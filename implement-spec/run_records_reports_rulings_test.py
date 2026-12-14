"""Tests for the run file: the writes that record worker reports (jobs, PR-up,
dispositions) and controller rulings (waive, hold)."""
# ruff: noqa: F811  (a test parameter naming an imported fixture)

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import runfile
from run_fixtures import drop_job
from runfile_testlib import (  # noqa: F401  (fixtures are requested by name)
    REPO,
    cache,
    cli,
    sidecar_file,
)


def test_a_clump_starts_with_a_none_job_on_record_1311(cache):
    """A worker starts with nothing out, so registration records `none`:
    otherwise `loop.py dispatch` refuses every tick until the worker's "PR up"
    declares a job, idling the free slots for an hour."""
    runfile.start("r-job", 3, "dc", cache, repo=REPO)
    run = runfile.clump("r-job", [351], "/w/351", "sm-351", cache)
    assert run["clumps"][0]["job"] == {"state": "none", "cores": 0}, run


def test_re_registering_a_clump_keeps_its_declared_job_1311(cache):
    runfile.start("r-job", 3, "dc", cache, repo=REPO)
    runfile.clump("r-job", [351], "/w/351", "sm-351", cache)
    runfile.job("r-job", 351, "running", 4, cache)
    run = runfile.clump("r-job", [351], "/w/351", "sm-351b", cache)
    assert run["clumps"][0]["job"] == {"state": "running", "cores": 4}, run


def test_a_declared_job_survives_a_restart(cache):
    """The whole point: a controller that restarts mid-run recovers the hold.
    The declaration lived in one argv before, so a resume dispatched into the
    resource contention the job had caused."""
    runfile.start("r-job2", 3, "dc", cache, repo=REPO)
    runfile.clump("r-job2", [351], "/w/351", "sm-351", cache)
    runfile.job("r-job2", 351, "running", 8, cache)
    # A fresh read stands in for the restart.
    run = runfile.load("r-job2", cache)
    assert run["clumps"][0]["job"] == {"state": "running", "cores": 8}, run
    runfile.job("r-job2", 351, "done", root=cache)
    assert runfile.load("r-job2", cache)["clumps"][0]["job"] == {
        "state": "done",
        "cores": 0,
    }


def test_a_worker_that_launched_no_job_is_recorded_as_having_said_so(cache):
    runfile.start("r-job3", 3, "dc", cache, repo=REPO)
    runfile.clump("r-job3", [351], "/w/351", "sm-351", cache)
    runfile.job("r-job3", 351, "none", root=cache)
    assert runfile.load("r-job3", cache)["clumps"][0]["job"] == {
        "state": "none",
        "cores": 0,
    }


@pytest.mark.parametrize(
    "state, cores",
    [("running", 0), ("running", "8"), ("spinning", 1), ("running", True), ("none", 4)],
)
def test_a_job_record_that_is_not_one_is_refused(cache, state, cores):
    runfile.start("r-job4", 3, "dc", cache, repo=REPO)
    runfile.clump("r-job4", [351], "/w/351", "sm-351", cache)
    with pytest.raises(runfile.RunFileError):
        runfile.job("r-job4", 351, state, cores, cache)


def test_a_job_must_name_a_clump_of_this_run(cache):
    runfile.start("r-job4", 3, "dc", cache, repo=REPO)
    runfile.clump("r-job4", [351], "/w/351", "sm-351", cache)
    with pytest.raises(runfile.RunFileError) as exc:
        runfile.job("r-job4", 999, "none", root=cache)
    assert "#999" in str(exc.value), exc.value


def test_a_run_file_written_before_jobs_existed_still_reads(cache):
    """The first run files have no `job` key. A controller resuming one of
    those must get its run back, not a refusal about a field that did not
    exist."""
    runfile.start("r-old", 2, "dc", cache, repo=REPO)
    runfile.clump("r-old", [401], "/w/401", "sm-401", cache)
    drop_job("r-old", cache, 401)
    run = runfile.load("r-old", cache)
    assert run["clumps"][0]["job"] is None, run


def test_the_cli_records_a_job_and_shows_it(cli):
    assert cli("start", "--repo", REPO, "r-job5", "--slots", "2").returncode == 0
    assert (
        cli(
            "clump",
            "r-job5",
            "--tickets",
            "351",
            "--workspace",
            "/w/351",
            "--agent",
            "sm-351",
        ).returncode
        == 0
    )
    got = cli("job", "r-job5", "--clump", "351", "--cores", "8")
    assert got.returncode == 0, got
    assert "8 cores" in got.stdout, got.stdout
    shown = cli("show", "r-job5")
    assert "8 cores" in shown.stdout, shown.stdout
    none = cli("job", "r-job5", "--clump", "351", "--none")
    assert none.returncode == 0, none
    assert "no parallel job" in cli("show", "r-job5").stdout


def test_a_clump_starts_with_no_pr_up_on_record(cache):
    runfile.start("r-pr", 3, "dc", cache, repo=REPO)
    run = runfile.clump("r-pr", [1095], "/w/1095", "skills-1095", cache)
    assert run["clumps"][0]["pr_up"] is None, run


def test_a_recorded_pr_up_survives_a_restart_and_a_re_register(cache):
    """A resumed controller's sweep reads this record, not its context: a
    `done` pane whose "PR up" was never recorded reads `stalled`."""
    runfile.start("r-pr2", 3, "dc", cache, repo=REPO)
    runfile.clump("r-pr2", [1095], "/w/1095", "skills-1095", cache)
    runfile.pr_up("r-pr2", 1095, 1160, cache)
    assert runfile.load("r-pr2", cache)["clumps"][0]["pr_up"] == 1160
    # The same worker's clump growing after a closure re-resolve keeps it.
    runfile.clump("r-pr2", [1095, 1096], "/w/1095", "skills-1095", cache)
    assert runfile.load("r-pr2", cache)["clumps"][0]["pr_up"] == 1160


def test_a_redispatch_to_a_new_agent_clears_pr_up_so_a_done_pane_is_stalled(cache):
    import loop

    runfile.start("r-pr9", 3, "dc", cache, repo=REPO)
    runfile.clump("r-pr9", [1095], "/w/1095", "skills-1095", cache)
    runfile.pr_up("r-pr9", 1095, 1160, cache)
    run = runfile.clump("r-pr9", [1095], "/w/1095", "skills-1095-b", cache)
    state = loop.sweep(
        run["clumps"],
        lambda agent, timeout: {"result": {"agent": {"agent_status": "done"}}},
    )
    assert state["workers"][0]["verdict"] == "stalled", state


@pytest.mark.parametrize("bad", [0, -1, "1160", True])
def test_a_pr_up_that_is_not_a_pr_number_is_refused(cache, bad):
    runfile.start("r-pr3", 3, "dc", cache, repo=REPO)
    runfile.clump("r-pr3", [1095], "/w/1095", "skills-1095", cache)
    with pytest.raises(runfile.RunFileError):
        runfile.pr_up("r-pr3", 1095, bad, cache)


def test_a_pr_up_record_must_name_a_clump_of_this_run(cache):
    runfile.start("r-pr3", 3, "dc", cache, repo=REPO)
    runfile.clump("r-pr3", [1095], "/w/1095", "skills-1095", cache)
    with pytest.raises(runfile.RunFileError) as exc:
        runfile.pr_up("r-pr3", 999, 1160, cache)
    assert "#999" in str(exc.value), exc.value


def test_a_run_file_written_before_pr_up_existed_still_reads(cache):
    runfile.start("r-pr4", 2, "dc", cache, repo=REPO)
    runfile.clump("r-pr4", [401], "/w/401", "sm-401", cache)
    target = runfile.path("r-pr4", cache)
    with Path(target).open() as fh:
        raw = json.load(fh)
    del raw["clumps"][0]["pr_up"]
    with Path(target).open("w") as fh:
        json.dump(raw, fh)
    assert runfile.load("r-pr4", cache)["clumps"][0]["pr_up"] is None


@pytest.mark.parametrize("bad", ["7", 0, True])
def test_a_run_file_holding_a_pr_up_that_is_not_a_pr_number_is_refused(cache, bad):
    runfile.start("r-pr6", 2, "dc", cache, repo=REPO)
    runfile.clump("r-pr6", [401], "/w/401", "sm-401", cache)
    target = runfile.path("r-pr6", cache)
    with Path(target).open() as fh:
        raw = json.load(fh)
    raw["clumps"][0]["pr_up"] = bad
    with Path(target).open("w") as fh:
        json.dump(raw, fh)
    with pytest.raises(runfile.RunFileError) as exc:
        runfile.load("r-pr6", cache)
    assert "PR number" in str(exc.value), exc.value


def test_the_cli_records_pr_up_and_shows_it(cli):
    assert cli("start", "--repo", REPO, "r-pr5", "--slots", "2").returncode == 0
    assert (
        cli(
            "clump",
            "r-pr5",
            "--tickets",
            "1095",
            "--workspace",
            "/w/1095",
            "--agent",
            "skills-1095",
        ).returncode
        == 0
    )
    assert "no PR up" in cli("show", "r-pr5").stdout
    got = cli("pr-up", "r-pr5", "--clump", "1095", "--pr", "1160")
    assert got.returncode == 0, got
    assert "PR #1160 up" in cli("show", "r-pr5").stdout


def test_a_cleared_pr_up_makes_a_done_pane_stalled_again(cache, cli):
    """The controller clears the record when it hands findings back, since
    the PR stays open through a fix round: a worker that then stops mid-fix
    must read `stalled`, not `done`."""
    import loop

    assert cli("start", "--repo", REPO, "r-pr7", "--slots", "2").returncode == 0
    assert (
        cli(
            "clump",
            "r-pr7",
            "--tickets",
            "1095",
            "--workspace",
            "/w/1095",
            "--agent",
            "skills-1095",
        ).returncode
        == 0
    )
    assert cli("pr-up", "r-pr7", "--clump", "1095", "--pr", "1160").returncode == 0
    cleared = cli("pr-up", "r-pr7", "--clump", "1095", "--clear")
    assert cleared.returncode == 0, cleared
    assert "no PR up" in cleared.stdout, cleared.stdout
    clumps = runfile.load("r-pr7", cache)["clumps"]
    assert clumps[0]["pr_up"] is None, clumps
    state = loop.sweep(
        clumps, lambda agent, timeout: {"result": {"agent": {"agent_status": "done"}}}
    )
    assert state["workers"][0]["verdict"] == "stalled", state


def test_pr_up_takes_a_pr_or_clear_but_not_both_and_not_neither(cache, cli):
    assert cli("start", "--repo", REPO, "r-pr8", "--slots", "2").returncode == 0
    assert (
        cli(
            "clump",
            "r-pr8",
            "--tickets",
            "1095",
            "--workspace",
            "/w/1095",
            "--agent",
            "skills-1095",
        ).returncode
        == 0
    )
    both = cli("pr-up", "r-pr8", "--clump", "1095", "--pr", "1160", "--clear")
    assert both.returncode != 0 and "not allowed with" in both.stderr, both
    assert "Traceback" not in both.stderr, both.stderr
    neither = cli("pr-up", "r-pr8", "--clump", "1095")
    assert neither.returncode != 0 and "required" in neither.stderr, neither
    assert "Traceback" not in neither.stderr, neither.stderr
    assert runfile.load("r-pr8", cache)["clumps"][0]["pr_up"] is None


def test_read_dispositions_reads_the_three_outcomes(sidecar_file):
    sidecar = sidecar_file(
        '{"id": "S1", "outcome": "fixed", "sha": "abc1234"}',
        '{"id": "P1", "outcome": "moved", "ticket": 12}',
        '{"id": "C1", "outcome": "disputed", "reason": "r"}',
    )
    got = [obj["outcome"] for _, obj in runfile.read_dispositions(sidecar)]
    assert got == ["fixed", "moved", "disputed"], got


@pytest.mark.parametrize(
    "outcome", ["leftover", "filed", "handed-back", "mystery", None]
)
def test_read_dispositions_refuses_a_removed_or_unknown_outcome_by_file_and_line(
    sidecar_file, outcome
):
    # `leftover`, `filed` and `handed-back` are gone; a reader that skipped
    # them would count low and exit clean.
    sidecar = sidecar_file(
        '{"id": "S1", "outcome": "fixed", "sha": "a"}',
        json.dumps({"id": "S2", "outcome": outcome}),
    )
    with pytest.raises(runfile.RunFileError) as exc:
        runfile.read_dispositions(sidecar)
    assert f"{sidecar}:2" in str(exc.value) and repr(outcome) in str(exc.value), (
        exc.value
    )


@pytest.mark.parametrize(
    "bad",
    [
        '{"id": "S1", "outcome": "fi',
        "[1, 2]",
        '{"outcome": "fixed"}',
        '{"id": 5, "outcome": "fixed"}',
    ],
)
def test_read_dispositions_refuses_a_line_that_is_not_a_json_object_or_has_no_id(
    sidecar_file, bad
):
    sidecar = sidecar_file(bad)
    with pytest.raises(runfile.RunFileError) as exc:
        runfile.read_dispositions(sidecar)
    assert f"{sidecar}:1" in str(exc.value), exc.value


def test_read_dispositions_refuses_a_second_line_with_the_same_id_naming_both_lines(
    sidecar_file,
):
    sidecar = sidecar_file(
        '{"id": "S1", "outcome": "fixed", "sha": "a"}',
        '{"id": "P1", "outcome": "disputed", "reason": "r"}',
        '{"id": "S1", "outcome": "moved", "ticket": 3}',
    )
    with pytest.raises(runfile.RunFileError) as exc:
        runfile.read_dispositions(sidecar)
    assert f"{sidecar}:3" in str(exc.value) and "line 1" in str(exc.value), exc.value


def test_waive_records_the_ruling_per_ticket_and_hold_2364(cache, cli):
    runfile.start("run-w", root=cache, repo=str(Path(__file__).resolve().parent))
    cli("waive", "run-w", "--ticket", "901", "--hold", "open-blocker", "--reason", "a")
    # The same ticket and hold again replaces the reason, never doubles it.
    cli("waive", "run-w", "--ticket", "901", "--hold", "open-blocker", "--reason", "b")
    assert runfile.load("run-w", cache)["waivers"] == [
        {"ticket": 901, "hold": "open-blocker", "reason": "b"},
    ]
    shown = cli("show", "run-w").stdout
    assert "waived #901  open-blocker  b" in shown, shown


def test_waive_refuses_the_shared_file_hold_2357(cache, cli):
    runfile.start("run-w", root=cache, repo=str(Path(__file__).resolve().parent))
    got = cli(
        "waive", "run-w", "--ticket", "901", "--hold", "shared-file", "--reason", "x"
    )
    assert got.returncode != 0, got
    assert got.stderr.startswith("usage: runfile.py waive"), got.stderr
    assert runfile.load("run-w", cache)["waivers"] == []


def test_waive_refuses_the_shared_file_hold_called_directly_2357(cache):
    # The CLI's `choices` refuses it first; this is the check inside `waive`.
    runfile.start("run-w", root=cache, repo=str(Path(__file__).resolve().parent))
    with pytest.raises(runfile.RunFileError, match="no hold a ruling waives"):
        runfile.waive("run-w", 901, "shared-file", "x", root=cache)
    assert runfile.load("run-w", cache)["waivers"] == []


def test_hold_records_the_ruling_per_ticket_2357(cache, cli):
    runfile.start("run-w", root=cache, repo=str(Path(__file__).resolve().parent))
    got = cli("hold", "run-w", "--ticket", "902", "--reason", "ruled: a")
    assert got.returncode == 0, got
    cli("hold", "run-w", "--ticket", "901", "--reason", "ruled: b")
    # The same ticket again replaces the reason, never doubles it.
    cli("hold", "run-w", "--ticket", "902", "--reason", "ruled: c")
    assert runfile.load("run-w", cache)["holds"] == [
        {"ticket": 901, "reason": "ruled: b"},
        {"ticket": 902, "reason": "ruled: c"},
    ]
    shown = cli("show", "run-w").stdout
    assert "hold #902  shared-file  ruled: c" in shown, shown


@pytest.mark.parametrize("reason", ["", "a\rb"])
def test_waive_refuses_a_reason_that_would_poison_the_run_file_2364(cache, reason):
    runfile.start("run-w", root=cache, repo=str(Path(__file__).resolve().parent))
    with pytest.raises(runfile.RunFileError, match="waiver reason"):
        runfile.waive("run-w", 901, "open-blocker", reason, root=cache)
    assert runfile.load("run-w", cache)["waivers"] == []


@pytest.mark.parametrize("reason", ["", "a\rb"])
def test_hold_refuses_a_reason_that_would_poison_the_run_file_2357(cache, reason):
    runfile.start("run-w", root=cache, repo=str(Path(__file__).resolve().parent))
    with pytest.raises(runfile.RunFileError, match="hold reason"):
        runfile.hold("run-w", 901, reason, root=cache)
    assert runfile.load("run-w", cache)["holds"] == []

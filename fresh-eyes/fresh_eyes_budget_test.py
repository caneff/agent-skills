"""`fresh_eyes.py`'s mid-run budget: the readings taken while `agy` runs, the
heartbeats, the timeouts and the tokens the note records.

The `Budget` unit tests and the timeout checks sit beside the command runs,
since the script's exit statuses only show the refusal a reading's failure
ends in.
"""

import importlib.util
import json
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
import agy_session
import pytest
from fresh_eyes_support import (
    RESETS,
    ROOT,
    SCRIPT,
    assert_refused,
    stream,
    usage,
)

ROW = "| {} | {} | {} | {} | {} |"


def two_messages(world):
    world.put("big.md", ("x" * 99 + "\n") * 2500)
    world.git("add", "big.md")


def test_note_records_each_messages_tokens_and_the_reading_around_the_run(world):
    two_messages(world)
    world.env["FAKE_AGY_SEQ"] = json.dumps([usage(5), usage(7.5)])
    proc = world.run()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    text = world.notes()[0].read_text()
    assert (
        ROW.format("message", "uncached input", "cached input", "output", "thinking")
        in text
    )
    assert ROW.format(1, 100, 7000, 40, 30) in text
    assert ROW.format(2, 100, 7000, 40, 30) in text
    assert ROW.format("total", 200, 14000, 80, 60) in text
    assert "- Gemini weekly quota remaining before the run: 95%\n" in text
    assert "- Gemini weekly quota remaining after the run: 92.5%\n" in text
    assert "- Weekly quota spent by the run: 2.5 points (budget 15)\n" in text


@pytest.mark.parametrize(
    "mode, second, total",
    [
        ("step-no-usage", ("unknown",) * 4, ("unknown",) * 4),
        ("step-active", ("unknown",) * 4, ("unknown",) * 4),
        # never the known step's figure alone
        ("step-second", ("unknown",) * 4, ("unknown",) * 4),
        ("step-part-usage", (100, 7000, 40, "unknown"), (200, 14000, 80, "unknown")),
    ],
)
def test_a_step_with_no_usage_is_unknown_never_zero(world, mode, second, total):
    two_messages(world)
    world.env["FAKE_MODE"] = mode
    proc = world.run()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    text = world.notes()[0].read_text()
    assert ROW.format(2, *second) in text
    assert ROW.format("total", *total) in text


def test_a_result_with_no_step_events_is_unknown_never_zero(world):
    # A sentinel-less stream cannot pass the checks, so the table is read off a refusal.
    world.env["FAKE_STREAM"] = stream(status="ERROR", error="model overloaded")
    proc = world.run()
    assert_refused(proc)
    assert ROW.format(1, *("unknown",) * 4) in proc.stderr


def budget_run(world, *readings, args=(), sleep="30"):
    """A run whose session lasts `sleep` seconds, read every 0.2 s: `readings` answer the
    reading before it and each one after."""
    world.env["FAKE_AGY_SEQ"] = json.dumps(list(readings))
    world.env["FAKE_SLEEP"] = sleep
    started = time.monotonic()
    proc = world.run("--budget-check-seconds", "0.2", *args)
    return proc, time.monotonic() - started


def test_a_run_over_its_budget_is_stopped_and_writes_no_note(world):
    proc, took = budget_run(world, usage(5), usage(8), usage(21))
    assert proc.returncode == 40, proc.stdout + proc.stderr
    assert (
        "spent 16 points of the weekly Gemini quota, over its budget of 15"
        in proc.stderr
    )
    assert took < 20, "the session was not stopped"
    assert world.notes() == []


def test_spend_of_exactly_the_budget_is_not_over_it(world):
    proc, _ = budget_run(world, usage(5), usage(20), sleep="0.5")
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_budget_flag_sets_the_budget(world):
    proc, _ = budget_run(world, usage(5), usage(8), args=("--budget", "2.5"))
    assert proc.returncode == 40, proc.stdout + proc.stderr
    assert "spent 3 points" in proc.stderr and "budget of 2.5" in proc.stderr


def test_a_run_that_ends_before_any_mid_run_reading_is_still_held_to_its_budget(world):
    world.env["FAKE_AGY_SEQ"] = json.dumps([usage(5), usage(30)])
    proc = world.run()
    assert proc.returncode == 40, proc.stdout + proc.stderr
    assert "spent 25 points" in proc.stderr
    assert world.notes() == []


def test_spend_is_carried_across_a_window_reset(world):
    old, new = time.time() + 3600, time.time() + 8 * 86400
    proc, _ = budget_run(
        world,
        usage(5, resets=old),
        usage(15, resets=old),
        usage(6, resets=new),
    )
    assert proc.returncode == 40, proc.stdout + proc.stderr
    assert "spent 16 points" in proc.stderr


def test_readings_that_keep_failing_stop_the_run(world):
    reason = "UsageUnread: `agy -p /usage` exited 1"
    proc, took = budget_run(world, usage(5), usage(7), "")
    assert proc.returncode == 50, proc.stdout + proc.stderr
    assert "3 weekly readings in a row failed" in proc.stderr
    assert proc.stderr.count(reason) == 3, proc.stderr
    assert "spent 2 points at the last good one, budget 15" in proc.stderr
    assert took < 20, "the session was not stopped"
    assert world.notes() == []


def scripted(*answers, every=1):
    queue = iter(answers)

    def read():
        answer = next(queue)
        if isinstance(answer, Exception):
            raise answer
        return answer

    return agy_session.Budget(15, (7.0, RESETS), read, every)


def test_the_refusal_names_each_kind_of_failed_reading_with_its_values():
    budget = scripted(None, ValueError("agy gave 'x'"), None)
    assert budget.take() is None and budget.take() is None
    refusal = budget.take()
    assert isinstance(refusal, agy_session.Unmetered)
    text = str(refusal)
    assert text.count("no reading") == 2
    assert "ValueError: agy gave 'x'" in text


def test_a_reading_below_the_highest_seen_is_stale_not_failed():
    # the weekly figure is not monotonic: one high reading, then lower ones
    budget = scripted((12.0, RESETS), (9.0, RESETS), (9.0, RESETS), (9.0, RESETS))
    assert [budget.take() for _ in range(4)] == [None] * 4
    assert budget.spent == 5  # the highest reading is the spend: 12 - 7
    assert budget.after == (12.0, RESETS)


def test_a_stale_reading_does_not_hide_an_overspend_the_highest_showed():
    budget = scripted((30.0, RESETS), (9.0, RESETS))
    assert isinstance(budget.take(), agy_session.OverBudget)
    assert isinstance(budget.take(), agy_session.OverBudget)


def test_a_lower_reading_in_a_new_window_is_not_stale():
    budget = scripted((12.0, RESETS), (2.0, RESETS + 8 * 86400))
    budget.take()
    budget.take()
    assert budget.spent == 7  # 5 in the old window, 2 in the new one


def test_a_good_reading_clears_the_reasons_of_the_failures_before_it():
    budget = scripted(None, (8.0, RESETS), ValueError("late"), None, None)
    assert [budget.take() for _ in range(4)] == [None] * 4
    text = str(budget.take())
    assert text.count("no reading") == 2 and "ValueError: late" in text


def test_job_runs_timeout_covers_the_print_timeout_and_its_margin():
    spec = importlib.util.spec_from_file_location("fresh_eyes_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.TIMEOUT_SECONDS == 1800
    text = (ROOT / "fresh-eyes" / "SKILL.md").read_text()
    wrapper = int(re.search(r"job-run[^\n`]*--timeout (\d+)", text).group(1))
    # the wait's 30 s grace, then the budget's LOST_READINGS last readings of 30 s each
    assert wrapper >= module.TIMEOUT_SECONDS + 30 + 3 * 30


def test_the_settling_refusal_lists_only_the_readings_that_tripped_it():
    budget = scripted(None, None, None, ValueError("x"), every=0)
    assert budget.take() is None  # one failure during the session ...
    with pytest.raises(agy_session.Unmetered) as caught:
        budget.settle()  # ... then settle's own three
    text = str(caught.value)
    assert text.count("no reading") == 2 and "ValueError: x" in text


def test_the_skill_runs_every_bundle_under_job_run_above_the_print_timeout():
    text = (ROOT / "fresh-eyes" / "SKILL.md").read_text()
    assert "keep it in the foreground" not in text and "ten-minute" not in text
    assert re.search(r"job-run[^\n`]*--timeout 2[0-9]{3}\b", text), text


def test_stale_readings_in_a_row_do_not_stop_the_run(world):
    proc, _ = budget_run(world, usage(5), usage(10), *[usage(2)] * 6, sleep="1.5")
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_a_finished_run_whose_spend_cannot_be_read_writes_no_note(world):
    world.env["FAKE_AGY_SEQ"] = json.dumps([usage(5), ""])
    proc = world.run("--budget-check-seconds", "0.2")
    assert proc.returncode == 50, proc.stdout + proc.stderr
    assert "no good one since the run began, budget 15" in proc.stderr
    assert world.notes() == []


def test_one_failed_reading_between_good_ones_does_not_stop_the_run(world):
    proc, _ = budget_run(
        world, usage(5), "", "", usage(6), "", "", usage(6), sleep="1.5"
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


@pytest.mark.parametrize("bad", ["0", "-1", "nan", "inf"])
def test_a_budget_that_guards_nothing_is_refused(world, bad):
    proc = world.run("--budget", bad)
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert world.calls() == []


@pytest.mark.parametrize(
    "mode, second",
    [
        ("step-tool", (100, 7000, 40, 30)),  # a tool step is no model call
        ("step-no-index", (200, 14000, 80, 60)),  # neither step hides the other
    ],
)
def test_a_messages_figure_counts_every_model_step_and_no_tool_step(
    world, mode, second
):
    two_messages(world)
    world.env["FAKE_MODE"] = mode
    proc = world.run()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert ROW.format(2, *second) in world.notes()[0].read_text()


def test_each_reading_prints_a_heartbeat_with_elapsed_limit_points_and_the_lag(capsys):
    done = threading.Event()
    answers = iter([(9.0, RESETS), ValueError("late"), (10.0, RESETS)])

    def read():
        try:
            answer = next(answers)
        except StopIteration:
            done.set()
            return (10.0, RESETS)
        if isinstance(answer, Exception):
            raise answer
        return answer

    budget = agy_session.Budget(15, (7.0, RESETS), read, 0)
    budget.watch(0, done, 1800, time.monotonic() - 100)
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 4 and all(l.startswith("heartbeat: ") for l in lines)
    assert re.match(r"heartbeat: 10\ds/1800s, 2 points of 15 \(points lag", lines[0])
    assert "reading failed: ValueError: late" in lines[1]
    assert "reading failed" not in lines[2]


def test_a_heartbeat_before_any_good_reading_says_so():
    budget = scripted(None)
    budget.take()
    assert "no good reading yet points of 15" in budget.heartbeat(5, 1800)


def test_a_closed_stdout_does_not_stop_the_readings(monkeypatch):
    done = threading.Event()
    answers = iter([(9.0, RESETS), (30.0, RESETS)])
    budget = agy_session.Budget(15, (7.0, RESETS), lambda: next(answers), 0)

    def closed(*args, **kwargs):
        raise BrokenPipeError

    monkeypatch.setattr("builtins.print", closed)
    # a breach kills the process group of `pid`: give it a session of its own, never ours
    victim = subprocess.Popen(["sleep", "60"], start_new_session=True)
    try:
        budget.watch(victim.pid, done, 1800, time.monotonic())
        assert isinstance(budget.breach, agy_session.OverBudget)
        assert victim.wait(timeout=5) == -9
    finally:
        victim.kill()


def test_a_run_prints_heartbeats_against_its_own_timeout_and_start(world):
    proc, _ = budget_run(
        world,
        usage(5),
        usage(6),
        *[usage(6)] * 6,
        sleep="1.5",
        args=("--timeout-seconds", "1234"),
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    beats = [l for l in proc.stdout.splitlines() if l.startswith("heartbeat: ")]
    assert beats, proc.stdout
    assert all(re.match(r"heartbeat: [0-5]s/1234s, ", b) for b in beats), beats

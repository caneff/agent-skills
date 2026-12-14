"""`fresh_eyes.py`: refuse below the weekly floor, bundle the files, ask Gemini
Neon, and write the answer as a dated `docs/research/` note.

Every run gets `HOME` set to a temporary directory and a stub `agy` as the
first thing on `PATH`, so no real `agy`, cache or login is ever reached.

Seam: the script as a command, run inside a temporary git repo. The
`Budget` unit tests and the timeout checks sit beside it, since the script's
exit statuses only show the refusal a reading's failure ends in.
"""

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "common"))
import agy_session
import fixture_identity

sys.path.insert(0, str(ROOT / "implement"))
from gemini_usage_fixtures import (
    CACHE_REL,
    EPOCH_ZERO,
    buckets,
    install_agy,
    reply,
    token_path,
    write_agy_token,
)

SCRIPT = str(ROOT / "fresh-eyes" / "fresh_eyes.py")
GIT = shutil.which("git")

ANSWER = "Two rules clash: `a.md` says always, `sub/b.md` says never."


def stream(status="SUCCESS", response=ANSWER, **extra):
    result = {"status": status, "response": response, **extra}
    return (
        json.dumps({"event": "init"})
        + "\n"
        + json.dumps({"event": "result", "result": result})
        + "\n"
    )


class World:
    def __init__(self, tmp: Path):
        self.home = tmp / "home"
        self.repo = tmp / "repo"
        self.bin = tmp / "bin"
        for d in (self.home, self.repo, self.bin):
            d.mkdir()
        install_agy(self.bin)
        write_agy_token(self.home)
        self.env = {
            "HOME": str(self.home),
            "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            "FAKE_AGY": json.dumps(reply(buckets(weekly=5))),
            "FAKE_ANSWER": ANSWER,
        }
        self.git("init", "-q")
        self.put("a.md", "A: always rebase.\n")
        self.put("sub/b.md", "B: never rebase.")
        self.put("docs/guide.md", "guide text\n")
        self.put("docs/research/old.md", "old research text\n")
        self.put("code.py", "print('not markdown')\n")
        self.git("add", "-A")
        fixture_identity.configure(str(self.repo), str(tmp), self.env)
        self.git("commit", "-qm", "fixture")
        self.put("untracked.md", "untracked text\n")

    def put(self, rel, text):
        path = self.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def git(self, *args):
        subprocess.run([GIT, *args], cwd=self.repo, check=True, env=self.env)

    def run(self, *args, question="Which rules contradict?", cwd=None):
        q = self.home / "question.txt"
        q.write_text(question)
        return subprocess.run(
            [
                sys.executable,
                SCRIPT,
                "--question-file",
                str(q),
                "--slug",
                "audit",
                *args,
            ],
            cwd=cwd or self.repo,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=60,
        )

    def calls(self):
        log = self.home / "agy-called"
        if not log.exists():
            return []
        return [json.loads(line) for line in log.read_text().splitlines()]

    def model_runs(self):
        return [c for c in self.calls() if "/usage" not in c]

    def review(self):
        return json.loads((self.home / "agy-review.json").read_text())

    def sent(self):
        return self.review()["sent"]

    def prompt(self):
        return "\n".join(self.sent())

    def notes(self):
        return sorted((self.repo / "docs" / "research").glob("*-fresh-eyes-*.md"))


def assert_refused(proc):
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "Traceback" not in proc.stderr, proc.stderr


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


# One window across a test's readings.
RESETS = time.time() + 3 * 86400


def usage(weekly, **kw):
    kw.setdefault("resets", RESETS)
    return json.dumps(reply(buckets(weekly=weekly, **kw)))


@pytest.mark.parametrize(
    "reading, status, said",
    [
        (usage(70.5), 20, "29.5% weekly remaining"),
        (usage(100), 20, " 0% weekly remaining"),
        ("", 30, "no weekly reading: `agy -p /usage` exited 1"),
        ("not json", 30, "no weekly reading: `agy -p /usage` gave an unparseable"),
        (
            usage(5, resets=EPOCH_ZERO),
            30,
            "no weekly reading: no current reading in gemini-weekly",
        ),
    ],
    ids=["below-floor", "capped", "no-reply", "not-json", "1970-reset"],
)
def test_refuses_below_the_floor_or_with_no_reading(world, reading, status, said):
    world.env["FAKE_AGY"] = reading
    proc = world.run()
    assert proc.returncode == status, proc.stdout + proc.stderr
    assert said in proc.stderr
    assert world.model_runs() == []
    assert world.notes() == []


def weekly_only(weekly=5):
    items = [
        b for b in buckets(weekly=weekly, resets=RESETS) if b["id"] == "gemini-weekly"
    ]
    return json.dumps(reply(items))


@pytest.mark.parametrize(
    "reading, status, said",
    [
        (usage(5, five_hour=100), 21, "five-hour window"),
        (usage(5, five_hour=96), 21, "4% five-hour remaining"),
        (weekly_only(), 30, "no five-hour reading"),
    ],
    ids=["empty", "just-under", "missing"],
)
def test_refuses_before_agy_when_the_five_hour_window_is_empty_or_unread(
    world, reading, status, said
):
    world.env["FAKE_AGY"] = reading
    proc = world.run()
    assert proc.returncode == status, proc.stdout + proc.stderr
    assert said in proc.stderr
    assert world.model_runs() == []
    assert world.notes() == []


def test_the_five_hour_refusal_names_its_reset_time(world):
    reset = time.time() + 3 * 3600
    world.env["FAKE_AGY"] = usage(5, five_hour=100, five_resets=reset)
    proc = world.run()
    assert proc.returncode == 21, proc.stdout + proc.stderr
    assert time.strftime("resets %Y-%m-%d %H:%M", time.localtime(reset)) in proc.stderr


def test_the_launch_reading_still_refreshes_the_status_line_cache(world):
    # A refused run, so no mid-run budget reading can be what wrote the file.
    world.env["FAKE_AGY"] = usage(5, five_hour=100)
    proc = world.run()
    assert proc.returncode == 21, proc.stdout + proc.stderr
    cached = json.loads((world.home / CACHE_REL).read_text())
    assert {"gemini-weekly", "gemini-5h"} <= set(cached["buckets"])


def test_runs_at_exactly_the_five_hour_threshold(world):
    world.env["FAKE_AGY"] = usage(5, five_hour=95)
    proc = world.run()
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_floor_flag_does_not_waive_the_five_hour_check(world):
    world.env["FAKE_AGY"] = usage(5, five_hour=100)
    proc = world.run("--floor", "0")
    assert proc.returncode == 21, proc.stdout + proc.stderr


def test_a_weekly_refusal_still_comes_first_when_both_windows_are_short(world):
    world.env["FAKE_AGY"] = usage(80, five_hour=100)
    proc = world.run()
    assert proc.returncode == 20, proc.stdout + proc.stderr


def test_runs_at_exactly_the_floor(world):
    world.env["FAKE_AGY"] = usage(70)
    proc = world.run()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert len(world.model_runs()) == 1


def test_floor_flag_lets_a_run_proceed_below_the_default_floor(world):
    world.env["FAKE_AGY"] = usage(80)
    proc = world.run("--floor", "10")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert len(world.model_runs()) == 1


def test_the_same_run_without_the_flag_still_exits_20_naming_the_default_floor(world):
    world.env["FAKE_AGY"] = usage(80)
    proc = world.run()
    assert proc.returncode == 20, proc.stdout + proc.stderr
    assert "under the 30% floor" in proc.stderr


def test_the_refusal_names_the_floor_that_refused(world):
    world.env["FAKE_AGY"] = usage(80)
    proc = world.run("--floor", "25")
    assert proc.returncode == 20, proc.stdout + proc.stderr
    assert "20% weekly remaining, under the 25% floor" in proc.stderr


def test_floor_zero_is_allowed(world):
    world.env["FAKE_AGY"] = usage(99)
    proc = world.run("--floor", "0")
    assert proc.returncode == 0, proc.stdout + proc.stderr


@pytest.mark.parametrize("bad", ["101", "-1", "nan", "abc"])
def test_a_floor_outside_0_to_100_is_refused(world, bad):
    proc = world.run("--floor", bad)
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert world.calls() == []


def test_default_bundle_is_tracked_markdown_outside_research(world):
    proc = world.run(cwd=world.repo / "sub")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    prompt = world.prompt()
    headers = [l for l in prompt.splitlines() if l.startswith("===== FILE: ")]
    assert headers == [
        "===== FILE: a.md =====",
        "===== FILE: docs/guide.md =====",
        "===== FILE: sub/b.md =====",
    ]
    assert "===== FILE: a.md =====\nA: always rebase.\n" in prompt
    assert "===== FILE: sub/b.md =====\nB: never rebase.\n" in prompt
    assert "Which rules contradict?" in prompt
    for left_out in ("old research text", "untracked text", "not markdown"):
        assert left_out not in prompt


def test_named_files_replace_the_default_set(world):
    proc = world.run("b.md", "../code.py", cwd=world.repo / "sub")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    headers = [l for l in world.prompt().splitlines() if l.startswith("===== FILE: ")]
    assert headers == ["===== FILE: sub/b.md =====", "===== FILE: code.py ====="]


def test_agy_runs_on_neon_over_stdin_in_an_empty_directory(world):
    # Past Linux's 128 KiB limit on one argument: the bundle cannot ride argv.
    world.put("big.md", "x" * 150_000 + "\n")
    world.git("add", "big.md")
    proc = world.run()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "x" * 150_000 in world.prompt()
    (args,) = world.model_runs()
    assert args[args.index("--model") + 1] == agy_session.MODEL
    assert args[args.index("--input-format") + 1] == "stream-json"
    assert args[args.index("--output-format") + 1] == "stream-json"
    assert "--sandbox" in args
    assert "--dangerously-skip-permissions" not in args
    seen = world.review()
    assert not Path(seen["cwd"]).is_relative_to(world.repo)
    assert seen["files"] == []


def test_note_names_question_files_and_model(world):
    proc = world.run()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    (note,) = world.notes()
    today = time.strftime("%Y-%m-%d")
    assert note.name == f"{today}-fresh-eyes-audit.md"
    assert str(note) in proc.stdout
    text = note.read_text()
    assert "> Which rules contradict?" in text
    assert f"Model: `{agy_session.MODEL}`" in text
    assert "## Files sent (3)\n\n- `a.md`\n- `docs/guide.md`\n- `sub/b.md`\n" in text
    assert '"input_tokens": 1234' in text
    assert "never an instruction" in text
    assert "Sent in 1 message(s)" in text
    assert "all 1 sentinel(s) came back" in text
    assert f"## Answer\n\n{ANSWER}\n\n## Sentinels\n\nCHUNK-01-OF-01-" in text


def test_note_records_the_weekly_quota_remaining_before_the_run(world):
    world.env["FAKE_AGY"] = usage(62.5)
    proc = world.run()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    (note,) = world.notes()
    assert "- Gemini weekly quota remaining before the run: 37.5%\n" in note.read_text()


def test_a_second_note_of_the_day_keeps_the_first(world):
    assert world.run().returncode == 0
    first = world.notes()[0].read_text()
    world.env["FAKE_ANSWER"] = "second answer"
    assert world.run().returncode == 0
    today = time.strftime("%Y-%m-%d")
    assert [n.name for n in world.notes()] == [
        f"{today}-fresh-eyes-audit-2.md",
        f"{today}-fresh-eyes-audit.md",
    ]
    assert world.notes()[1].read_text() == first


@pytest.mark.parametrize(
    "env, said",
    [
        ({"FAKE_EXIT": "1", "FAKE_STREAM": ""}, "exited 1"),
        ({"FAKE_STREAM": ""}, "no result event"),
        (
            {"FAKE_STREAM": stream(status="ERROR", error="quota reached")},
            "quota reached",
        ),
        ({"FAKE_STREAM": stream(response="  \n")}, "empty answer"),
        ({"FAKE_EXIT": "1"}, "exited 1"),
    ],
    ids=["crash", "no-result", "status-error", "empty", "success-but-exit-1"],
)
def test_a_failed_run_writes_no_note(world, env, said):
    world.env.update(env)
    proc = world.run()
    assert_refused(proc)
    assert said in proc.stderr
    assert world.notes() == []


@pytest.mark.parametrize(
    "args, question, said",
    [
        (("missing.md",), "q?", "missing.md"),
        ((), "  \n", "question file is empty"),
    ],
)
def test_bad_input_calls_no_model(world, args, question, said):
    proc = world.run(*args, question=question)
    assert_refused(proc)
    assert said in proc.stderr
    assert world.model_runs() == []


def test_a_bundle_too_big_for_one_message_goes_in_several(world):
    # agy kept 192,000 bytes of a 1.8 MB message and answered on the rest
    # (docs/research/2026-12-05-agy-headless-message-limit.md).
    world.put("c.md", "c" * 99 + "\n")
    world.put("big.md", ("x" * 99 + "\n") * 4000)  # 400,000 bytes
    world.git("add", "big.md", "c.md")
    proc = world.run()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    sent = world.sent()
    assert len(sent) == 3
    assert all(len(m.encode()) <= 180_000 for m in sent)
    assert world.prompt().count("x" * 99) == 4000
    assert "===== FILE: big.md (part 3) =====" in sent[2]
    ends = [re.findall(r"^CHUNK-0(\d)-OF-03-[0-9a-f]{8}$", m, re.M) for m in sent]
    assert ends == [["1"], ["2"], ["3"]]
    assert all("Reply with only the word OK" in m for m in sent[:2])
    assert "## Sentinels" in sent[2] and "## Sentinels" not in sent[0] + sent[1]
    (note,) = world.notes()
    assert "Sent in 3 message(s)" in note.read_text()


@pytest.mark.parametrize(
    "fault, said",
    [
        ("lost-sentinel", "lists 0 of 1 sentinels"),
        ("cut", "does not hold message 1 whole"),
        ("compaction", "has a CHECKPOINT step"),
        ("compaction-text", "shows a compaction in a GENERIC step"),
        ("cancelled", "status CANCELED"),
        ("tool-use", "the model used a tool (read_file)"),
        ("no-transcript", "cannot check the transcript"),
        ("missing-turn", "no result event"),
    ],
)
def test_a_run_the_model_may_not_have_seen_whole_writes_no_note(world, fault, said):
    world.env["FAKE_MODE"] = fault
    proc = world.run()
    assert_refused(proc)
    assert said in proc.stderr
    assert world.notes() == []


def test_a_turn_with_no_result_writes_no_note(world):
    world.put("big.md", ("x" * 99 + "\n") * 2500)
    world.git("add", "big.md")
    world.env["FAKE_MODE"] = "missing-turn"
    proc = world.run()
    assert_refused(proc)
    assert "answered 1 of 2 messages" in proc.stderr
    assert world.notes() == []


def test_a_message_quoting_the_compaction_heading_is_not_a_compaction(world):
    world.put("a.md", "# Resuming from a compaction\n")
    proc = world.run("a.md")
    assert proc.returncode == 0, proc.stdout + proc.stderr


@pytest.mark.parametrize("size, status", [(1_100_000, 0), (1_160_000, 1)])
def test_a_bundle_over_the_total_limit_is_refused(world, size, status):
    world.put("big.md", ("x" * 99 + "\n") * (size // 100))
    world.git("add", "big.md")
    proc = world.run("big.md")
    assert proc.returncode == status, proc.stdout + proc.stderr
    if status:
        assert "over the 1150000-byte limit" in proc.stderr
        assert "1,790,497 bytes compacted on 2026-12-05" in proc.stderr
        assert "no run has shown this limit fits" in proc.stderr
        assert world.model_runs() == []
        assert world.notes() == []


def test_an_answer_cut_off_by_the_print_timeout_writes_no_note(world):
    # At its print timeout agy cancels the turn and still reports SUCCESS, exit 0.
    world.env["FAKE_SLEEP"] = "1.2"
    world.env["FAKE_ANSWER"] = "half an answ"
    proc = world.run("--timeout-seconds", "1")
    assert_refused(proc)
    assert "1s print timeout" in proc.stderr
    assert world.notes() == []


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


def test_no_login_starts_no_agy_and_says_so(world):
    token_path(world.home).unlink()
    proc = world.run()
    assert proc.returncode == 30, proc.stdout + proc.stderr
    assert "agy not logged in: no refresh token in" in proc.stderr, proc.stderr
    assert "launch refused" not in proc.stderr, proc.stderr  # the plain login line
    assert world.calls() == []
    assert world.notes() == []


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


# --- --walk: Gemini reads with tools, walking a scenario (#2304) ---------------------------------

SCENARIO = (
    "You are a slice worker on spec-9: walk implement/SKILL.md and say where you stop."
)


def walked(world, mode="ok", *args):
    """`--walk` over `SCENARIO`, a `.env` in the repo."""
    (world.repo / ".env").write_text("KEY=value\n")
    world.env["FAKE_MODE"] = mode
    return world.run("--walk", *args, question=SCENARIO)


def test_a_walk_sends_the_scenario_and_the_repo_root_and_no_files(world):
    proc = walked(world)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    (sent,) = world.sent()
    assert SCENARIO in sent
    assert str(world.repo.resolve()) in sent
    assert "===== FILE:" not in sent


def test_a_walk_tells_the_model_to_read_with_its_tools_and_not_to_write(world):
    walked(world)
    (sent,) = world.sent()
    assert "read" in sent.lower() and "tools" in sent.lower()
    assert "Do not use tools" not in sent
    said = " ".join(sent.split())
    assert "audit and advisory role" in said
    assert "do not write, edit or create code or files" in said
    assert "may run read-only commands" in said


def test_a_bundle_tells_the_model_its_role_is_audit_only(world):
    world.run()
    said = " ".join(world.sent()[0].split())
    assert "audit and advisory role" in said
    assert "do not write, edit or create code or files" in said
    assert "Do not use tools" in said  # `verify` refuses a bundle run that calls one


def test_a_walk_runs_in_an_empty_directory_with_session_permissions(world):
    proc = walked(world)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    (args,) = world.model_runs()
    assert "--sandbox" in args and "--dangerously-skip-permissions" not in args
    seen = world.review()
    assert not Path(seen["cwd"]).is_relative_to(world.repo)
    assert seen["files"] == []
    perms = json.loads(args[args.index("--settings") + 1])["permissions"]
    assert perms["allow"] == ["read_file(*)"]
    deny = perms["deny"]
    assert all(r.startswith("read_file(") for r in deny)
    assert f"read_file({world.home}/.ssh)" in deny
    assert f"read_file({world.repo.resolve()}/.env)" in deny


def test_a_walk_may_read_outside_the_repo(world):
    proc = walked(world, "read-elsewhere")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert len(world.notes()) == 1


def test_a_walk_that_reads_a_secret_writes_no_note(world):
    proc = walked(world, "read-secret")
    assert_refused(proc)
    assert "a secret store" in proc.stderr
    assert world.notes() == []


def test_a_walk_is_not_refused_for_the_tools_it_called(world):
    proc = walked(world, "write-tool")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert len(world.notes()) == 1


def test_a_bundle_run_still_refuses_any_tool_call(world):
    world.env["FAKE_MODE"] = "read-elsewhere"
    proc = world.run()
    assert proc.returncode == 1 and "used a tool" in proc.stderr
    assert "Traceback" not in proc.stderr, proc.stderr
    assert world.notes() == []


def test_a_walk_below_the_floor_is_refused_like_a_bundle(world):
    world.env["FAKE_AGY"] = usage(80)
    proc = walked(world)
    assert proc.returncode == 20 and world.model_runs() == []


def test_a_walk_takes_no_files(world):
    proc = walked(world, "ok", "a.md")
    assert proc.returncode == 2 and "--walk" in proc.stderr
    assert world.model_runs() == []


def test_the_walk_note_says_what_the_model_was_given_and_what_it_was_denied(world):
    walked(world)
    (path,) = world.notes()
    text = path.read_text()
    assert "Mode: walk" in text
    assert "secret stores" in text
    assert SCENARIO in text
    assert "## Files sent" not in text
    assert "no tool call" not in text  # the bundle note's claim is false here


def test_the_skill_points_at_a_verify_brief_with_the_note_shape_and_verdicts():
    skill = (ROOT / "fresh-eyes" / "SKILL.md").read_text()
    assert "](VERIFY.md)" in skill, "SKILL.md names no verify brief"
    brief = (ROOT / "fresh-eyes" / "VERIFY.md").read_text()
    assert "<raw-stem>-verified.md" in brief
    for verdict in ("CONFIRMED", "PARTIAL", "REJECTED"):
        assert f"- **{verdict}**:" in brief, f"{verdict} is not defined"
    for check in ("**Quote check.**", "**Already fixed or already filed.**"):
        assert check in brief, f"the brief lost {check}"

"""`fresh_eyes.py`: refuse below the weekly floor, bundle the files, ask Gemini
Neon, and write the answer as a dated `docs/research/` note.

Seam: the script as a command, run inside a temporary git repo
(`fresh_eyes_support.py`). The mid-run budget is `fresh_eyes_budget_test.py`;
`--walk` is `fresh_eyes_walk_test.py`.
"""

import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "implement"))
import agy_session
import pytest
from fresh_eyes_support import (
    ANSWER,
    RESETS,
    assert_refused,
    stream,
    usage,
)
from gemini_usage_fixtures import (
    CACHE_REL,
    EPOCH_ZERO,
    buckets,
    reply,
    token_path,
)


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
    assert "--sandbox" not in args
    assert args[args.index("--mode") + 1] == "accept-edits"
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


def test_no_login_starts_no_agy_and_says_so(world):
    token_path(world.home).unlink()
    proc = world.run()
    assert proc.returncode == 30, proc.stdout + proc.stderr
    assert "agy not logged in: no refresh token in" in proc.stderr, proc.stderr
    assert "launch refused" not in proc.stderr, proc.stderr  # the plain login line
    assert world.calls() == []
    assert world.notes() == []


def test_a_bundle_tells_the_model_its_role_is_audit_only(world):
    world.run()
    said = " ".join(world.sent()[0].split())
    assert "audit and advisory role" in said
    assert "do not write, edit or create code or files" in said
    assert "Do not use tools" in said  # `verify` refuses a bundle run that calls one


def test_a_bundle_run_still_refuses_any_tool_call(world):
    world.env["FAKE_MODE"] = "read-elsewhere"
    proc = world.run()
    assert proc.returncode == 1 and "used a tool" in proc.stderr
    assert "Traceback" not in proc.stderr, proc.stderr
    assert world.notes() == []

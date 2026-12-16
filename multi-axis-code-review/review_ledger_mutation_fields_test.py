"""#2114: what a mutation row records so worker mutation can be judged. Seams: `append`,
`disposition` and `report` on the command line over a throwaway ledger, and `read_ledger`."""

import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "review_ledger.py"
sys.path.insert(0, str(HERE))
import ledger_store
import review_ledger


def run(tmp_path, *args):
    env = dict(os.environ, HOME=str(tmp_path / "home"))
    return subprocess.run(
        [sys.executable, SCRIPT, *map(str, args)],
        capture_output=True,
        text=True,
        env=env,
    )


def mut(
    tmp_path,
    ledger,
    mid,
    outcome,
    *,
    kind="worker-mutation",
    ticket=7,
    extra=(),
    output=None,
):
    status = tmp_path / f"status-{mid}"
    status.write_text(outcome + "\n")
    args = [
        "append",
        "--repo",
        "skills",
        "--ticket",
        ticket,
        "--type",
        kind,
        "--mutation-id",
        mid,
        "--status-file",
        status,
        "--seconds",
        3,
        "--ledger",
        ledger,
        *extra,
    ]
    if output is not None:
        out = tmp_path / f"out-{mid}"
        out.write_text(output)
        args += ["--output-file", out]
    r = run(tmp_path, *args)
    assert r.returncode == 0, r.stderr
    return f"skills/{ticket}/{kind}/1/{mid}"


def rows(ledger):
    return {r["row_id"]: r for r in review_ledger.read_ledger(Path(ledger))}


def test_target_recorded(tmp_path):
    ledger = tmp_path / "l.jsonl"
    rid = mut(
        tmp_path,
        ledger,
        "a",
        "red",
        extra=["--mutated-file", "x/y.py", "--old-sha256", "ab" * 32],
    )
    t = rows(ledger)[rid]["target"]
    assert t == {"status": "known", "file": "x/y.py", "old_sha256": "ab" * 32}


def test_target_absent_is_unknown_not_empty(tmp_path):
    ledger = tmp_path / "l.jsonl"
    rid = mut(tmp_path, ledger, "a", "red")
    assert rows(ledger)[rid]["target"]["status"] == "unknown"


def test_failing_test_name_from_pytest_output(tmp_path):
    ledger = tmp_path / "l.jsonl"
    rid = mut(
        tmp_path,
        ledger,
        "a",
        "red",
        output="....\nFAILED tests/test_a.py::test_one - assert 1 == 2\n1 failed\n",
    )
    ft = rows(ledger)[rid]["failing_test"]
    assert ft == {"status": "known", "name": "tests/test_a.py::test_one"}


def test_import_error_red_is_told_apart(tmp_path):
    ledger = tmp_path / "l.jsonl"
    rid = mut(
        tmp_path,
        ledger,
        "a",
        "red",
        output="ERROR collecting tests/test_a.py\nModuleNotFoundError: No module named 'x'\n",
    )
    ft = rows(ledger)[rid]["failing_test"]
    assert ft["status"] == "unknown" and "import" in ft["reason"]


def test_green_has_no_failing_test(tmp_path):
    ledger = tmp_path / "l.jsonl"
    rid = mut(tmp_path, ledger, "a", "green")
    assert rows(ledger)[rid]["failing_test"]["status"] == "not-applicable"


def test_old_row_reads_unknown(tmp_path):
    ledger = tmp_path / "l.jsonl"
    old = {
        "row_id": "skills/1/worker-mutation/1/z",
        "type": "worker-mutation",
        "repo": "skills",
        "ticket": 1,
        "tickets": [1],
        "round": 1,
        "outcome": "green",
        "cost": {
            "tokens": {"status": "not-applicable", "reason": "x"},
            "wall_clock": {"status": "known", "seconds": 1},
        },
    }
    ledger.write_text(json.dumps(old) + "\n")
    r = rows(ledger)["skills/1/worker-mutation/1/z"]
    for f in ("target", "failing_test", "disposition"):
        assert r[f]["status"] == "unknown", f
    assert r["cost"]["tokens"]["status"] == "unknown"


def test_worker_green_disposition(tmp_path):
    ledger = tmp_path / "l.jsonl"
    rid = mut(tmp_path, ledger, "a", "green")
    assert rows(ledger)[rid]["disposition"]["status"] == "unknown"
    r = run(
        tmp_path,
        "disposition",
        "--repo",
        "skills",
        "--ticket",
        7,
        "--row",
        rid,
        "--disposition",
        "strengthened",
        "--reason",
        "added the missing assert",
        "--sha",
        "abc1234",
        "--ledger",
        ledger,
    )
    assert r.returncode == 0, r.stderr
    d = rows(ledger)[rid]["disposition"]
    assert d == {
        "status": "known",
        "disposition": "strengthened",
        "reason": "added the missing assert",
        "sha": "abc1234",
    }
    assert not any(r["type"] == "worker-disposition" for r in rows(ledger).values())


def test_disposition_refused_on_red_or_without_sha(tmp_path):
    ledger = tmp_path / "l.jsonl"
    red = mut(tmp_path, ledger, "r", "red")
    green = mut(tmp_path, ledger, "g", "green")
    base = [
        "disposition",
        "--repo",
        "skills",
        "--ticket",
        7,
        "--reason",
        "why",
        "--ledger",
        ledger,
    ]
    assert (
        run(tmp_path, *base, "--row", red, "--disposition", "accepted").returncode == 2
    )
    assert (
        run(tmp_path, *base, "--row", green, "--disposition", "rewrote").returncode == 2
    )
    assert (
        run(tmp_path, *base, "--row", green, "--disposition", "accepted").returncode
        == 0
    )


def test_worker_tokens(tmp_path):
    ledger = tmp_path / "l.jsonl"
    rid = mut(tmp_path, ledger, "a", "red", extra=["--tokens", "10,20,30,40"])
    assert rows(ledger)[rid]["cost"]["tokens"] == {
        "status": "known",
        "input": 10,
        "output": 20,
        "cache_write": 30,
        "cache_read": 40,
    }
    rid2 = mut(tmp_path, ledger, "b", "red")
    assert rows(ledger)[rid2]["cost"]["tokens"]["status"] == "unknown"
    rid3 = mut(tmp_path, ledger, "c", "red", kind="witness-mutation")
    assert rows(ledger)[rid3]["cost"]["tokens"]["status"] == "not-applicable"


def test_report_join_and_round_split(tmp_path):
    ledger = tmp_path / "l.jsonl"
    tgt = ["--mutated-file", "f.py", "--old-sha256", "cd" * 32]
    mut(tmp_path, ledger, "w", "red", ticket=7, extra=tgt)
    mut(tmp_path, ledger, "v", "green", kind="witness-mutation", ticket=7, extra=tgt)
    mut(
        tmp_path,
        ledger,
        "u",
        "green",
        kind="witness-mutation",
        ticket=8,
        extra=["--mutated-file", "g.py", "--old-sha256", "ef" * 32],
    )
    # review rounds: ticket 7 had worker mutations and 2 rounds; ticket 8 none and 1 round
    led = ledger_store.read_ledger_raw(ledger)
    for t, rnd in ((7, 1), (7, 2), (8, 1)):
        led.append(
            {
                "row_id": f"skills/{t}/standards/{rnd}",
                "type": "standards",
                "repo": "skills",
                "ticket": t,
                "tickets": [t],
                "round": rnd,
                "findings": [],
                "origin": "append",
                "status": {"fields": {"findings": {"status": "known"}}},
                "cost": {
                    "tokens": {"status": "unknown", "reason": "x"},
                    "wall_clock": {"status": "unknown", "reason": "x"},
                },
            }
        )
    ledger.write_text("".join(json.dumps(r) + "\n" for r in led))
    r = run(tmp_path, "report", "--ledger", ledger, "--format", "json")
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    j = out["worker_join"]
    assert j == {
        "worker_red_targets": 1,
        "reviewer_greens_at_worker_red": 1,
        "reviewer_greens_elsewhere": 1,
        "reviewer_greens_untargeted": 0,
    }
    s = out["rounds_split"]
    assert s["with_worker_mutations"] == {"tickets": 1, "rounds": 2, "mean": 2.0}
    assert s["without_worker_mutations"] == {"tickets": 1, "rounds": 1, "mean": 1.0}
    md = run(tmp_path, "report", "--ledger", ledger).stdout
    assert "worker-red targets" in md and "review rounds per ticket" in md


# --- the review's findings (#2114 fix round) ---


def disp(tmp_path, ledger, rid, *extra, ticket=7, repo="skills"):
    return run(
        tmp_path,
        "disposition",
        "--repo",
        repo,
        "--ticket",
        ticket,
        "--row",
        rid,
        "--reason",
        "why",
        "--ledger",
        ledger,
        *extra,
    )


def test_load_failure_beats_a_test_line(tmp_path):
    ledger = tmp_path / "l.jsonl"
    for mid, out in (
        ("a", "✖ foo.test.mjs\nERR_MODULE_NOT_FOUND\n"),
        ("b", "not ok 1 - /x/foo.test.mjs\nCannot find package 'y'\n"),
        ("c", "FAILED t::test_cli\nSyntaxError: bad\n"),
    ):
        rid = mut(tmp_path, ledger, mid, "red", output=out)
        assert rows(ledger)[rid]["failing_test"]["status"] == "unknown", mid


def test_shell_suite_fail_line_names_the_test(tmp_path):
    ledger = tmp_path / "l.jsonl"
    rid = mut(tmp_path, ledger, "a", "red", output="FAIL: k3's row target is wrong\n")
    assert rows(ledger)[rid]["failing_test"]["name"] == "k3's row target is wrong"


def test_timeout_red_says_so(tmp_path):
    ledger = tmp_path / "l.jsonl"
    rid = mut(tmp_path, ledger, "a", "red (timeout)", output="working...\n")
    assert "time limit" in rows(ledger)[rid]["failing_test"]["reason"]


def test_oom_red_is_red_with_oom_true(tmp_path):
    ledger = tmp_path / "l.jsonl"
    rid = mut(tmp_path, ledger, "a", "red (oom)", output="working...\n")
    row = rows(ledger)[rid]
    assert (row["outcome"], row.get("oom"), row.get("timeout")) == ("red", True, None)
    assert "memory cap" in row["failing_test"]["reason"]


def test_no_memory_is_unknown(tmp_path):
    ledger = tmp_path / "l.jsonl"
    rid = mut(tmp_path, ledger, "a", "unknown (no memory)", output="job-run: refused\n")
    row = rows(ledger)[rid]
    assert (row["outcome"], row.get("oom")) == ("unknown", None)


def test_tokens_refused_on_a_non_worker_row(tmp_path):
    status = tmp_path / "s"
    status.write_text("red\n")
    r = run(
        tmp_path,
        "append",
        "--repo",
        "skills",
        "--ticket",
        7,
        "--type",
        "witness-mutation",
        "--mutation-id",
        "a",
        "--status-file",
        status,
        "--seconds",
        1,
        "--tokens",
        "1,1,1,1",
        "--ledger",
        tmp_path / "l.jsonl",
    )
    assert r.returncode == 2 and "--tokens" in r.stderr


def test_target_flags_go_together_and_sha_is_hex(tmp_path):
    ledger = tmp_path / "l.jsonl"
    status = tmp_path / "s"
    status.write_text("red\n")
    base = [
        "append",
        "--repo",
        "skills",
        "--ticket",
        7,
        "--type",
        "worker-mutation",
        "--mutation-id",
        "a",
        "--status-file",
        status,
        "--seconds",
        1,
        "--ledger",
        ledger,
    ]
    assert run(tmp_path, *base, "--mutated-file", "f.py").returncode == 2
    assert (
        run(tmp_path, *base, "--mutated-file", "f.py", "--old-sha256", "zz").returncode
        == 2
    )
    assert run(tmp_path, *base, "--tokens", "1,2").returncode == 2


def test_disposition_guards(tmp_path):
    ledger = tmp_path / "l.jsonl"
    green = mut(tmp_path, ledger, "g", "green")
    assert (
        disp(
            tmp_path, ledger, green, "--disposition", "accepted", "--sha", "abc"
        ).returncode
        == 2
    )
    assert (
        disp(tmp_path, ledger, green, "--disposition", "accepted", ticket=8).returncode
        == 2
    )
    assert (
        disp(
            tmp_path, ledger, green, "--disposition", "accepted", repo="other"
        ).returncode
        == 2
    )
    assert (
        disp(
            tmp_path,
            ledger,
            "skills/7/worker-mutation/1/nope",
            "--disposition",
            "accepted",
        ).returncode
        == 2
    )


def test_latest_disposition_wins(tmp_path):
    ledger = tmp_path / "l.jsonl"
    green = mut(tmp_path, ledger, "g", "green")
    assert disp(tmp_path, ledger, green, "--disposition", "accepted").returncode == 0
    assert (
        disp(
            tmp_path, ledger, green, "--disposition", "rewrote", "--sha", "dead"
        ).returncode
        == 0
    )
    assert rows(ledger)[green]["disposition"]["disposition"] == "rewrote"


def test_disposition_follows_the_corrected_outcome(tmp_path):
    ledger = tmp_path / "l.jsonl"
    red = mut(tmp_path, ledger, "r", "red", output="FAILED t::x\n")
    green = mut(tmp_path, ledger, "g", "green")
    for rid, outcome in ((red, "green"), (green, "red")):
        c = run(
            tmp_path,
            "correct",
            "--repo",
            "skills",
            "--ticket",
            7,
            "--row",
            rid,
            "--outcome",
            outcome,
            "--reason",
            "r",
            "--ledger",
            ledger,
        )
        assert c.returncode == 0, c.stderr
    assert disp(tmp_path, ledger, red, "--disposition", "accepted").returncode == 0
    assert disp(tmp_path, ledger, green, "--disposition", "accepted").returncode == 2
    assert rows(ledger)[red]["failing_test"]["status"] == "unknown"


def test_dangling_disposition_fails_loud(tmp_path):
    ledger = tmp_path / "l.jsonl"
    ledger.write_text(
        json.dumps(
            {
                "row_id": "x/disposition/1",
                "type": "worker-disposition",
                "disposes": "gone",
                "disposition": "accepted",
                "reason": "r",
            }
        )
        + "\n"
    )
    try:
        review_ledger.read_ledger(ledger)
    except ValueError as e:
        assert "gone" in str(e)
    else:
        raise AssertionError(
            "a disposition naming no worker-mutation row read as nothing"
        )


def test_join_is_scoped_to_repo_and_ticket(tmp_path):
    ledger = tmp_path / "l.jsonl"
    tgt = ["--mutated-file", "SKILL.md", "--old-sha256", "ab" * 32]
    mut(tmp_path, ledger, "w", "red", ticket=7, extra=tgt)
    mut(tmp_path, ledger, "v", "green", kind="witness-mutation", ticket=99, extra=tgt)
    out = json.loads(
        run(tmp_path, "report", "--ledger", ledger, "--format", "json").stdout
    )
    assert out["worker_join"]["reviewer_greens_at_worker_red"] == 0
    assert out["worker_join"]["reviewer_greens_elsewhere"] == 1


def test_join_counts_only_worker_reds(tmp_path):
    ledger = tmp_path / "l.jsonl"
    tgt = ["--mutated-file", "f.py", "--old-sha256", "ab" * 32]
    mut(tmp_path, ledger, "w", "green", ticket=7, extra=tgt)
    mut(tmp_path, ledger, "v", "green", kind="witness-mutation", ticket=7, extra=tgt)
    out = json.loads(
        run(tmp_path, "report", "--ledger", ledger, "--format", "json").stdout
    )
    assert out["worker_join"]["worker_red_targets"] == 0
    assert out["worker_join"]["reviewer_greens_at_worker_red"] == 0


def test_rounds_split_leaves_skipped_axes_out(tmp_path):
    ledger = tmp_path / "l.jsonl"
    led = [
        {
            "row_id": f"skills/7/standards/{rnd}",
            "type": "standards",
            "repo": "skills",
            "ticket": 7,
            "tickets": [7],
            "round": rnd,
            "findings": [],
            "origin": "append",
            "status": {"fields": {"findings": {"status": st}}},
            "cost": {
                "tokens": {"status": "unknown", "reason": "x"},
                "wall_clock": {"status": "unknown", "reason": "x"},
            },
        }
        for rnd, st in ((1, "known"), (2, "skipped"))
    ]
    ledger.write_text("".join(json.dumps(r) + "\n" for r in led))
    out = json.loads(
        run(tmp_path, "report", "--ledger", ledger, "--format", "json").stdout
    )
    assert out["rounds_split"]["without_worker_mutations"]["rounds"] == 1

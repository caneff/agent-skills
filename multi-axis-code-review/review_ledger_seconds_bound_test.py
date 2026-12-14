"""`review_ledger.py append --seconds` refuses a duration over one day (#2113), and every reader
serves an already-written row over that bound as wall clock `unknown`, never summed. Seams: the
command line over a throwaway ledger, then `report` and `read_ledger` over the same ledger."""

import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "review_ledger.py"
sys.path.insert(0, str(HERE))
import review_ledger

UNIX_TIME = 1791145213  # the value two real rows held: "now minus 0"


def run(tmp_path, *args):
    env = dict(os.environ, HOME=str(tmp_path / "home"))
    return subprocess.run(
        [sys.executable, SCRIPT, *map(str, args)],
        capture_output=True,
        text=True,
        env=env,
    )


def append(tmp_path, ledger, mutation_id, seconds):
    status = tmp_path / f"status-{mutation_id}"
    status.write_text("red\n")
    return run(
        tmp_path,
        "append",
        "--repo",
        "skills",
        "--ticket",
        1413,
        "--type",
        "worker-mutation",
        "--mutation-id",
        mutation_id,
        "--status-file",
        status,
        "--seconds",
        seconds,
        "--tokens",  # a worker row with no token reading is unknown cost too (#2114)
        "1,1,1,1",
        "--ledger",
        ledger,
    )


def ledger_with_timestamp_row(tmp_path):
    """A ledger holding one honest 2s row and one row written before the bound existed."""
    ledger = tmp_path / "ledger.jsonl"
    assert append(tmp_path, ledger, "ok", 2).returncode == 0
    assert append(tmp_path, ledger, "bad", 5).returncode == 0
    rows = [json.loads(line) for line in ledger.read_text().splitlines()]
    for r in rows:
        if r["row_id"].endswith("/bad"):
            r["cost"]["wall_clock"]["seconds"] = UNIX_TIME
    ledger.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
    return ledger


def test_append_refuses_a_timestamp_naming_the_bound(tmp_path):
    ledger = tmp_path / "ledger.jsonl"
    r = append(tmp_path, ledger, "x", UNIX_TIME)
    assert r.returncode != 0
    assert "Traceback" not in r.stderr, r.stderr
    assert "86400" in r.stderr and "--seconds" in r.stderr
    assert not ledger.exists()


def test_append_accepts_exactly_one_day(tmp_path):
    assert append(tmp_path, tmp_path / "ledger.jsonl", "x", 86400).returncode == 0


def test_read_ledger_serves_an_over_bound_row_as_unknown_with_the_reason(tmp_path):
    ledger = ledger_with_timestamp_row(tmp_path)
    by_id = {
        r["row_id"].rsplit("/", 1)[1]: r for r in review_ledger.read_ledger(ledger)
    }
    assert by_id["ok"]["cost"]["wall_clock"] == {"status": "known", "seconds": 2}
    wall = by_id["bad"]["cost"]["wall_clock"]
    assert wall["status"] == "unknown"
    assert "86400" in wall["reason"] and str(UNIX_TIME) in wall["reason"]


def test_report_excludes_the_over_bound_row_from_the_total_and_counts_it_unknown(
    tmp_path,
):
    ledger = ledger_with_timestamp_row(tmp_path)
    r = run(tmp_path, "report", "--ledger", ledger, "--format", "json")
    assert r.returncode == 0, r.stderr
    t = {t["type"]: t for t in json.loads(r.stdout)["types"]}["worker-mutation"]
    assert t["wall_clock_seconds"] == 2
    assert t["unknown_cost_rows"] == 1

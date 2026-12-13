"""What the hold reads of a clump's closure, and malformed ones."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import holds as holds_mod
from loop_testlib import HOT, NO_JOB, candidates_781, loop_py, parked_455, picked_for
from run_fixtures import HOLD_ALL


def test_the_exclusion_reads_the_closure_and_not_the_named_files():
    # `closure.py` in closure mode emits both keys, and the closure is the
    # wider one: a candidate whose *named* files miss the live workspace
    # entirely still collides through the file that includes them. Reading
    # `files` here would under-detect exactly the collision the rule exists
    # to stop.
    candidates = [
        {
            "tickets": [452],
            "files": ["examples/thermo.js"],
            "closure": ["examples/thermo.js", HOT],
        }
    ]
    live = [
        {
            "tickets": [455],
            "workspace": "/w/implement-455",
            "agent": "run-455",
            "files": ["examples/renban.js"],
            "closure": ["examples/renban.js", HOT],
        }
    ]
    assert picked_for(candidates, live, 1, HOLD_ALL) == []


def test_picks_takes_nothing_for_a_free_count_below_zero():
    # A miscounted budget reads as a negative free count, and "fill every
    # free slot" must not read that as "fill them all".
    assert picked_for(candidates_781(), [], -1) == []


# A closure that failed to resolve is not an empty closure. Refused with
# nothing in flight too, where there is no live workspace to compare it
# against and the refusal would otherwise never fire.
@pytest.mark.parametrize("in_flight", [[], parked_455()])
def test_a_clump_with_no_files_is_refused_whatever_is_in_flight(in_flight):
    with pytest.raises(holds_mod.LoopError) as exc:
        picked_for([{"tickets": [452]}], in_flight, 1)
    assert "#452" in str(exc.value) and "files" in str(exc.value)


def test_the_frontier_itself_refuses_a_clump_with_no_files():
    # `picks` would also refuse it later; the frontier's own
    # check is what refuses it to a caller reading only the frontier.
    with pytest.raises(holds_mod.LoopError) as exc:
        holds_mod.frontier([{"tickets": [452]}], [])
    assert "#452" in str(exc.value) and "files" in str(exc.value)


@pytest.mark.parametrize(
    "content",
    [
        '[{"closure": ["a"]}]',
        "[[452]]",
        '{"tickets": [452]}',
        "not json at all",
        '[{"tickets": ["452"], "closure": ["a"]}]',
    ],
)
def test_a_malformed_clump_file_is_one_line_and_not_a_traceback(
    tmp, empty_live, content
):
    bad = str(Path(tmp, "candidates.json"))
    with Path(bad).open("w") as fh:
        fh.write(content)
    got = loop_py(
        "dispatch",
        "--in-flight",
        empty_live,
        "--candidates",
        bad,
        "--free",
        "1",
        "--processes",
        "2",
        "--committed-gb",
        "0",
    )
    assert got.returncode == 1, got
    assert "Traceback" not in got.stderr, got.stderr
    assert got.stderr.startswith("loop.py: "), got.stderr
    assert len(got.stderr.strip().splitlines()) == 1, got.stderr


# `set("shared.py")` is a set of six letters, which intersects no real
# path set — so a malformed closure would read as a clump that collides
# with nobody and dispatch a second worker into a held file.
@pytest.mark.parametrize("closure", ["shared.py", {"a": 1}, ["shared.py", 7], [""], []])
def test_a_closure_that_is_not_a_list_of_paths_is_refused(closure):
    with pytest.raises(holds_mod.LoopError) as exc:
        holds_mod.paths({"tickets": [1], "closure": closure})
    assert "#1" in str(exc.value)


@pytest.mark.parametrize("closure", ["shared.py", {"a": 1}, ["shared.py", 7]])
def test_a_malformed_closure_reaches_the_cli_as_one_line(tmp, closure):
    cand = str(Path(tmp, "candidates.json"))
    live = str(Path(tmp, "live.json"))
    with Path(live).open("w") as fh:
        json.dump(
            [
                {
                    "tickets": [2],
                    "workspace": "/w/2",
                    "closure": ["shared.py"],
                    "job": NO_JOB,
                }
            ],
            fh,
        )
    with Path(cand).open("w") as fh:
        json.dump([{"tickets": [1], "closure": closure}], fh)
    got = loop_py(
        "dispatch",
        "--candidates",
        cand,
        "--in-flight",
        live,
        "--free",
        "1",
        "--processes",
        "4",
        "--committed-gb",
        "4",
    )
    assert got.returncode == 1, got
    assert "dispatch" not in got.stdout, got.stdout
    assert "Traceback" not in got.stderr, got.stderr
    assert len(got.stderr.strip().splitlines()) == 1, got.stderr

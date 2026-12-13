"""Same-tick collisions, free slots and hub files."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import holds as holds_mod
from loop_testlib import HOT, candidates_781, loop_py, parked_455, picked_for
from run_fixtures import HOLD_ALL


def test_the_cli_names_a_same_tick_collision_as_a_held_line(tmp):
    cand = str(Path(tmp, "candidates.json"))
    live = str(Path(tmp, "live.json"))
    with Path(cand).open("w") as fh:
        json.dump(candidates_781(), fh)
    with Path(live).open("w") as fh:
        json.dump([], fh)
    got = loop_py(
        "dispatch",
        "--candidates",
        cand,
        "--in-flight",
        live,
        "--free",
        "4",
        "--processes",
        "4",
        "--committed-gb",
        "4",
    )
    assert got.returncode == 0, got
    assert "dispatch  #452" in got.stdout, got.stdout
    assert "dispatch  #501" in got.stdout, got.stdout
    # No hold requested: the overlap is said, and both still go out (#2357).
    assert "dispatch  #457" in got.stdout, got.stdout
    assert "dispatch  #458" in got.stdout, got.stdout
    assert (
        f"overlap   #457  dispatched past #452 this tick  over {HOT}"
    ) in got.stdout, got.stdout
    assert "held" not in got.stdout, got.stdout


def test_the_cli_holds_a_same_tick_collision_when_a_hold_was_requested(tmp):
    cand = str(Path(tmp, "candidates.json"))
    live = str(Path(tmp, "live.json"))
    Path(cand).write_text(json.dumps(candidates_781()))
    Path(live).write_text("[]")
    got = loop_py(
        "dispatch", "--candidates", cand, "--in-flight", live, "--free", "4",
        "--processes", "4", "--committed-gb", "4", holds=(457,),
    )  # fmt: skip
    assert got.returncode == 0, got
    assert "dispatch  #452" in got.stdout and "dispatch  #458" in got.stdout
    assert "dispatch  #457" not in got.stdout, got.stdout
    assert (
        "held      #457  by #452 this tick  over "
        f"{HOT}: ruled: wait for the live worker"
    ) in got.stdout, got.stdout


def test_picks_takes_nothing_when_no_slot_is_free():
    assert picked_for(candidates_781(), [], 0) == []


def test_a_landing_frees_its_slot_without_waiting_for_the_other_clump():
    # #501 lands while #455 is still parked: the recomputed frontier is the
    # blocked family, so the freed slot stays empty rather than colliding —
    # and the run drains out of ticket order.
    left = [c for c in candidates_781() if c["tickets"] != [501]]
    assert picked_for(left, parked_455(), 1, HOLD_ALL) == []
    # #455 lands too, and the same call now fills from the family it held.
    assert [c["tickets"] for c in picked_for(left, [], 1, HOLD_ALL)] == [[452]]


def test_a_clump_clumped_by_subtree_is_checked_on_its_named_files():
    # Subtree mode resolves no closure, so `closure.py` emits `files` and no
    # `closure` key. The exclusion still has to read something.
    candidates = [{"tickets": [601], "files": ["examples/thermo.js"]}]
    live = [
        {
            "tickets": [455],
            "workspace": "/w/implement-455",
            "agent": "run-455",
            "files": ["examples/thermo.js"],
        }
    ]
    assert picked_for(candidates, live, 1, HOLD_ALL) == []


def test_the_hot_shared_file_is_the_only_hub():
    # A hub is a file in two or more candidates' closures. `tests/all.sh` sits
    # in one, so it is not a hub however central it looks.
    assert holds_mod.hubs(candidates_781() + parked_455()) == {HOT}


def test_a_landing_that_touched_a_hub_asks_for_full_re_exploration():
    assert (
        holds_mod.hub_landing(
            ["examples/renban.js", HOT], holds_mod.hubs(candidates_781())
        )
        is True
    )


def test_a_landing_that_touched_no_hub_does_not():
    assert (
        holds_mod.hub_landing(["tests/all.sh"], holds_mod.hubs(candidates_781()))
        is False
    )
    assert holds_mod.hub_landing([], holds_mod.hubs(candidates_781())) is False

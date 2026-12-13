"""The frontier and the picks: which clumps are dispatchable."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import holds as holds_mod
from loop_testlib import HOT, candidates_781, loop_py, parked_455, picked_for
from run_fixtures import HOLD_ALL


def test_a_clump_sharing_a_file_with_a_live_workspace_is_off_the_frontier():
    state = holds_mod.frontier(candidates_781(), parked_455(), HOLD_ALL)
    assert [c["tickets"] for c in state["dispatchable"]] == [[501]]
    held = {tuple(h["clump"]["tickets"]): h for h in state["held"]}
    assert sorted(held) == [(452,), (457,), (458,)]
    assert held[(452,)]["workspace"] == "/w/implement-455"
    assert held[(452,)]["over"] == [HOT]


def test_the_freed_slot_goes_outside_the_blocked_family():
    # One slot free, three candidates in the blocked family and one outside.
    # A controller reading only "open, unblocked, unclaimed" dispatches #452
    # into the collision; with a hold requested the loop takes #501.
    picked = picked_for(candidates_781(), parked_455(), 1, HOLD_ALL)
    assert [c["tickets"] for c in picked] == [[501]]


def test_picks_fills_every_free_slot_widest_first_ticket_ties():
    # No wave: two slots free and nothing in flight, so both go at once.
    # #452, #457 and #458 tie at closure size 2 (widest); #501 is narrower at
    # 1. With a hold requested, the same-tick guard holds #457 and #458 over
    # #452's shared file, so #452 and the untied #501 are what goes out —
    # this fixture cannot tell widest-first from lowest-ticket-first on its own; the
    # untied case is `test_picks_takes_the_widest_closure_first`.
    picked = picked_for(candidates_781(), [], 2, HOLD_ALL)
    assert [c["tickets"] for c in picked] == [[452], [501]]


def test_picks_names_a_same_tick_collision_and_its_picked_blocker():
    # The evidence: `closure.py --json` piped a hub family (452, 457,
    # 458) and one independent ticket (501) into `dispatch --free 4` with
    # nothing in flight. #452 is picked first and takes the hub file; #457
    # and #458 collide with it this same tick and must not vanish silently.
    picked, held = holds_mod.picks(
        holds_mod.frontier(candidates_781(), [], HOLD_ALL), 4, HOLD_ALL
    )
    assert [c["tickets"] for c in picked] == [[452], [501]]
    by_ticket = {tuple(h["clump"]["tickets"]): h for h in held}
    assert sorted(by_ticket) == [(457,), (458,)]
    assert by_ticket[(457,)]["holder"] == 452
    assert by_ticket[(457,)]["over"] == [HOT]
    assert by_ticket[(457,)]["same_tick"] is True
    assert "workspace" not in by_ticket[(457,)]


def test_picks_names_a_same_tick_collision_past_the_free_slot_cut():
    # At --free 1 the walk stopped at #452 and never examined #457 or #458,
    # so a controller saw one pick and no held line. Both collide with the
    # pick and must be named; #501 collides with nothing, so it is simply
    # out of slots, not held.
    picked, held = holds_mod.picks(
        holds_mod.frontier(candidates_781(), [], HOLD_ALL), 1, HOLD_ALL
    )
    assert [c["tickets"] for c in picked] == [[452]]
    by_ticket = {tuple(h["clump"]["tickets"]): h for h in held}
    assert sorted(by_ticket) == [(457,), (458,)]
    assert by_ticket[(458,)]["holder"] == 452
    assert by_ticket[(458,)]["same_tick"] is True


def test_picks_runs_clumps_naming_disjoint_files_in_one_directory_together():
    # #1695: a shared parent directory is not a collision. Spec runs drained
    # one slice at a time because every slice under `implement-spec/` held
    # the others, with four slots idle.
    candidates = [
        {
            "tickets": [1311],
            "files": ["implement-spec/runfile.py", "implement-spec/SKILL.md"],
        },
        {"tickets": [1312, 1313], "files": ["implement-spec/loop.py"]},
        {"tickets": [1400], "files": ["implement/SKILL.md"]},
    ]
    picked, held = holds_mod.picks(holds_mod.frontier(candidates, []), 3)
    assert sorted(c["tickets"][0] for c in picked) == [1311, 1312, 1400]
    assert held == []


def test_picks_still_holds_a_shared_file():
    c = [
        {"tickets": [1], "files": ["d/a.py", "d/b.py"]},
        {"tickets": [2], "files": ["d/b.py"]},
    ]
    picked, held = holds_mod.picks(holds_mod.frontier(c, [], HOLD_ALL), 2, HOLD_ALL)
    assert [x["tickets"] for x in picked] == [[1]]
    assert held[0]["over"] == ["d/b.py"] and held[0]["same_tick"] is True


def test_picks_runs_a_nested_directory_file_beside_its_parent_directory_file():
    c = [
        {"tickets": [1], "files": ["d/a.py", "d/b.py"]},
        {"tickets": [2], "files": ["d/r/x.md"]},
    ]
    picked, held = holds_mod.picks(holds_mod.frontier(c, []), 2)
    assert len(picked) == 2 and held == []


def test_picks_holds_a_clump_under_a_directory_an_earlier_pick_names():
    c = [
        {"tickets": [1], "files": ["examples/hit-counts", "a.md"]},
        {"tickets": [2], "files": ["examples/hit-counts/build_size.py"]},
    ]
    picked, held = holds_mod.picks(holds_mod.frontier(c, [], HOLD_ALL), 2, HOLD_ALL)
    assert [x["tickets"] for x in picked] == [[1]]
    assert held[0]["over"] == ["examples/hit-counts/build_size.py"]


def test_picks_holds_a_directory_naming_clump_beside_an_earlier_pick_in_it():
    # The wider clump is picked first, so the directory-naming one is second.
    c = [
        {
            "tickets": [1],
            "files": ["examples/hit-counts/a.py", "examples/hit-counts/b.py"],
        },
        {"tickets": [2], "files": ["examples/hit-counts"]},
    ]
    picked, held = holds_mod.picks(holds_mod.frontier(c, [], HOLD_ALL), 2, HOLD_ALL)
    assert [x["tickets"] for x in picked] == [[1]]
    assert held[0]["over"] == ["examples/hit-counts/a.py", "examples/hit-counts/b.py"]


def test_a_live_workspace_naming_a_directory_holds_a_clump_under_it():
    live = [
        {
            "tickets": [655],
            "workspace": "/w/implement-655",
            "files": ["examples/hit-counts"],
        }
    ]
    state = holds_mod.frontier(
        [{"tickets": [666], "files": ["examples/hit-counts/x.py"]}], live, HOLD_ALL
    )
    assert state["dispatchable"] == [] and state["held"][0]["holder"] == 655


def test_the_cli_dispatches_two_clumps_sharing_only_a_directory(tmp):
    cand = str(Path(tmp, "candidates.json"))
    live = str(Path(tmp, "live.json"))
    with Path(cand).open("w") as fh:
        json.dump(
            [
                {"tickets": [10], "files": ["d/a.py"]},
                {"tickets": [11], "files": ["d/b.py"]},
            ],
            fh,
        )
    with Path(live).open("w") as fh:
        json.dump([], fh)
    got = loop_py(
        "dispatch",
        "--candidates",
        cand,
        "--in-flight",
        live,
        "--free",
        "2",
        "--processes",
        "4",
        "--committed-gb",
        "4",
    )
    assert got.returncode == 0, got
    assert "dispatch  #10" in got.stdout, got.stdout
    assert "dispatch  #11" in got.stdout, got.stdout
    assert "held" not in got.stdout, got.stdout


def test_a_live_workspace_holds_a_clump_naming_its_directory():
    # #666 listed the directory `examples/hit-counts` and was dispatched
    # beside live #655, which was editing
    # `examples/hit-counts/build_size.py`. A named directory holds the files
    # under it; a mere shared parent directory holds nothing (#1695).
    candidates = [
        {"tickets": [666], "files": ["examples/hit-counts"]},
        {"tickets": [700], "files": ["docs/a.md"]},
    ]
    live = [
        {
            "tickets": [655],
            "workspace": "/w/implement-655",
            "files": ["examples/hit-counts/build_size.py"],
        }
    ]
    state = holds_mod.frontier(candidates, live, HOLD_ALL)
    assert [c["tickets"] for c in state["dispatchable"]] == [[700]]
    assert len(state["held"]) == 1, state["held"]
    assert state["held"][0]["holder"] == 655
    assert state["held"][0]["over"] == ["examples/hit-counts/build_size.py"]

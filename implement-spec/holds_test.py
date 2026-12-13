"""The frontier and the picks: which clumps are dispatchable, hub files
and what the hold reads of a closure."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import holds as holds_mod
from loop_testlib import HOT, NO_JOB, candidates_781, loop_py, parked_455
from run_fixtures import HOLD_ALL


def picked_for(candidates, in_flight, free, holds=None):
    return holds_mod.picks(
        holds_mod.frontier(candidates, in_flight, holds), free, holds
    )[0]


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


def test_picks_takes_the_widest_closure_first():
    # Two free slots, three independent candidates (no collisions) with
    # closure sizes 1, 4 and 2 in ticket order — the widest goes out first,
    # then the next-widest, ahead of ticket order.
    candidates = [
        {"tickets": [10], "closure": ["a.js"]},
        {"tickets": [20], "closure": ["b.js", "c.js", "d.js", "e.js"]},
        {"tickets": [30], "closure": ["f.js", "g.js"]},
    ]
    picked, held = holds_mod.picks(holds_mod.frontier(candidates, []), 2)
    assert [c["tickets"] for c in picked] == [[20], [30]]
    assert held == []


def test_a_wide_clump_held_by_a_live_workspace_stays_off_the_frontier():
    # The widest-first sort runs inside `picks`, on what `frontier` already
    # filtered — a regression that moved the sort above the frontier's
    # exclusion would dispatch #20 straight into #455's collision. #20 is
    # the widest candidate here and still held; #30, the narrower one, is
    # what goes out.
    candidates = [
        {"tickets": [20], "closure": ["b.js", "c.js", "d.js", HOT]},
        {"tickets": [30], "closure": ["f.js", "g.js"]},
    ]
    picked = picked_for(candidates, parked_455(), 2, HOLD_ALL)
    assert [c["tickets"] for c in picked] == [[30]]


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

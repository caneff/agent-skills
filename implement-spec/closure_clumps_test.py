"""Tests for `clumps(root, candidates)` — one clump per candidate, each
carrying its closure for `loop.py dispatch`'s hold, plus the mode
announcement the run's opening report carries — and the command line.
"""
# ruff: noqa: F811  (a test parameter naming an imported fixture)

import subprocess
import sys
from pathlib import Path

import closure as C
import pytest
import repo_scan
from closure_testlib import (  # noqa: F401  (fixtures are requested by name)
    CLOSURE,
    SHARED,
    candidate,
    repo,
    restore_permissions,
)
from run_fixtures import HOLD_ALL


def numbers(clumping):
    return [c["tickets"] for c in clumping["clumps"]]


def test_two_candidates_sharing_an_include_are_two_clumps(repo):
    # An earlier spec run's costliest finding, as a fixture: candidate 451
    # targets the shared snippet, candidate 455 the skyscraper component,
    # and nothing in either ticket names the other's file. Their closures
    # differ, so they are two clumps, and `loop.py dispatch`'s hold keeps
    # them apart.
    root = repo(SHARED)
    got = C.clumps(
        root,
        [
            candidate(451, "examples/_shared/line-kind.js"),
            candidate(455, "examples/skyscraper/component.js"),
        ],
    )
    assert numbers(got) == [[451], [455]], got


def test_a_candidate_colliding_with_nothing_clumps_alone(repo):
    root = repo(SHARED)
    got = C.clumps(
        root,
        [
            candidate(451, "examples/_shared/line-kind.js"),
            candidate(501, "docs/notes.md"),
        ],
    )
    assert numbers(got) == [[451], [501]], got


# A real run in small. That repo declares None, so a closure is a
# candidate's own files; each of five candidates names its own file and the
# same hub (`implement/SKILL.md` there).
NONE_DECLARED = "## Include closure\n\nNone \u2014 nothing here is generated.\n"
HUB = {"hub.md": "x\n", **{f"c{n}/own.md": "x\n" for n in range(1, 6)}}


def test_one_hub_file_gives_five_candidates_five_clumps(repo):
    root = repo(HUB, agents=NONE_DECLARED)
    got = C.clumps(
        root, [candidate(n, "hub.md", f"c{n}/own.md") for n in range(5, 0, -1)]
    )
    assert numbers(got) == [[1], [2], [3], [4], [5]], got
    assert "families" not in got, got


def test_identical_closures_are_still_one_clump_each_in_every_mode(repo):
    shared = repo(SHARED)
    none = repo(HUB, agents=NONE_DECLARED)
    silent = repo({"hub.md": "x\n"}, agents=None)
    for root, file in (
        (shared, "examples/_shared/line-kind.js"),
        (none, "hub.md"),
        (silent, "hub.md"),
    ):
        got = C.clumps(root, [candidate(n, file) for n in (7, 3)])
        assert numbers(got) == [[3], [7]], (root, got)


def closure_json(root, *specs):
    """`closure.py --json`, written where `loop.py dispatch --candidates`
    would read it."""
    out = subprocess.run(
        [sys.executable, CLOSURE, "--json", root, *specs],
        capture_output=True,
        text=True,
    )
    assert out.returncode == 0, out
    path = str(Path(root, "candidates.json"))
    with Path(path).open("w") as fh:
        fh.write(out.stdout)
    return path, out


def test_the_json_output_round_trips_through_read_clumps(repo):
    import loop

    root = repo(HUB, agents=NONE_DECLARED)
    specs = [f"{n}=hub.md,c{n}/own.md" for n in (1, 2)] + ["3=c3/own.md"]
    path, out = closure_json(root, *specs)
    got = loop.read_clumps(path)
    want = C.clumps(root, [C.parse_candidate(s) for s in specs])["clumps"]
    assert got == want, (got, want)
    assert [c["tickets"] for c in got] == [[1], [2], [3]], got
    # The announcement is not dropped: it goes where the redirect does not.
    assert out.stderr.startswith("clumping: include closure"), out.stderr


def test_a_live_clump_holds_those_sharing_its_files_and_another_dispatches(repo):
    # `loop.py dispatch`, given a hold request, holds a clump sharing a file
    # with a live workspace,
    # from the closure `closure.py --json` hands it. #1 is live; #2 and #3
    # share the hub with it, and #4 shares nothing. Were `closure.py` to stop
    # emitting the files, nothing would be held and #2 and #3 would dispatch.
    import loop

    root = repo(HUB, agents=NONE_DECLARED)
    path, _ = closure_json(
        root, *[f"{n}=hub.md,c{n}/own.md" for n in (1, 2, 3)], "4=c4/own.md"
    )
    listed = loop.read_clumps(path)
    live = [dict(c, workspace="/w/implement-1") for c in listed if c["tickets"] == [1]]
    rest = [c for c in listed if c["tickets"] != [1]]
    state = loop.frontier(rest, live, HOLD_ALL)
    assert [c["tickets"] for c in state["dispatchable"]] == [[4]], state
    assert sorted(h["clump"]["tickets"] for h in state["held"]) == [[2], [3]], state
    assert all(h["over"] == ["hub.md"] for h in state["held"]), state
    state = loop.frontier(rest, live, HOLD_ALL)
    picked, _ = loop.picks(state, 3, HOLD_ALL)
    assert [c["tickets"] for c in picked] == [[4]]


def test_the_hold_reads_a_closure_the_named_files_do_not_show(repo):
    # Candidate 451 names only the shared snippet; its closure reaches the
    # skyscraper component candidate 455 names. The overlap exists only in
    # the `closure` key, so this goes red if `closure.py --json` stops
    # carrying it to `loop.py`.
    import loop

    root = repo(SHARED)
    path, _ = closure_json(
        root,
        "451=examples/_shared/line-kind.js",
        "455=examples/skyscraper/component.js",
    )
    listed = loop.read_clumps(path)
    live = [
        dict(c, workspace="/w/implement-451") for c in listed if c["tickets"] == [451]
    ]
    rest = [c for c in listed if c["tickets"] != [451]]
    state = loop.frontier(rest, live, HOLD_ALL)
    assert state["dispatchable"] == [], state
    assert [h["clump"]["tickets"] for h in state["held"]] == [[455]], state


def test_a_repo_declaring_nothing_keeps_each_candidate_its_own_clump(repo):
    root = repo(
        {"a/one.js": "x\n", "a/two.js": "x\n", "b/three.js": "x\n"}, agents=None
    )
    got = C.clumps(
        root,
        [
            candidate(1, "a/one.js"),
            candidate(2, "a/two.js"),
            candidate(3, "b/three.js"),
        ],
    )
    assert got["mode"] == "subtree", got
    assert numbers(got) == [[1], [2], [3]], got


def test_one_each_is_no_longer_an_option(repo):
    root = repo({"a/one.js": "x\n"}, agents=None)
    out = subprocess.run(
        [sys.executable, CLOSURE, "--json", "--one-each", root, "1=a/one.js"],
        capture_output=True,
        text=True,
    )
    assert out.returncode == 2, out
    assert "unknown option --one-each" in out.stderr, out.stderr
    assert out.stdout == "", out.stdout


def test_the_fallback_is_announced_in_stated_words(repo):
    root = repo(SHARED, agents=None)
    got = C.clumps(root, [candidate(1, "docs/notes.md")])
    assert got["announcement"] == (
        "clumping: no closure \u2014 AGENTS.md declares no include closure, so "
        "the hold reads only the files each candidate names, and the "
        "files under a directory a candidate names; each candidate is its own "
        "clump"
    ), got


def test_a_declared_grammar_is_announced_with_its_directive_and_generator(repo):
    root = repo(SHARED)
    got = C.clumps(root, [candidate(1, "docs/notes.md")])
    assert got["mode"] == "closure", got
    assert got["announcement"] == (
        "clumping: include closure, from AGENTS.md "
        "(directive `#include <path>`, generator `make examples`); each "
        "candidate is its own clump"
    ), got


def test_a_declared_none_is_announced_as_its_own_third_answer(repo):
    # Silence and a stated None both clump each candidate on its own files
    # here; the report must still tell them apart, because silence is a gap
    # someone should close and None is the truth about the repo.
    root = repo(
        SHARED, agents="## Include closure\n\nNone \u2014 nothing is generated.\n"
    )
    got = C.clumps(root, [candidate(1, "docs/notes.md")])
    assert got["mode"] == "no-include-graph", got
    assert got["announcement"] == (
        "clumping: include closure, from AGENTS.md (declared None: this repo "
        "has no include graph, so each candidate closes over its own files); "
        "each candidate is its own clump"
    ), got


def test_the_whole_queue_is_resolved_against_one_repo_scan(repo, monkeypatch):
    # One scan for the whole queue, not one per candidate.
    root = repo(SHARED)
    scans, real = [], repo_scan.repo_files

    def spy(r):
        scans.append(r)
        return real(r)

    monkeypatch.setattr(repo_scan, "repo_files", spy)
    C.clumps(root, [candidate(n, "docs/notes.md") for n in range(1, 11)])
    assert len(scans) == 1, scans


def test_the_command_line_prints_the_mode_and_the_clumps(repo):
    root = repo(SHARED)
    out = subprocess.run(
        [
            sys.executable,
            CLOSURE,
            root,
            "451=examples/_shared/line-kind.js",
            "455=examples/skyscraper/component.js",
            "501=docs/notes.md",
        ],
        capture_output=True,
        text=True,
    )
    assert out.returncode == 0, out
    assert "directive `#include <path>`" in out.stdout, out.stdout
    assert "clump #451  (" in out.stdout, out.stdout
    assert "clump #455  (" in out.stdout, out.stdout
    assert "clump #501  (" in out.stdout, out.stdout
    assert "family" not in out.stdout, out.stdout


def test_the_command_line_says_when_no_closure_was_resolved(repo):
    # The conservative mode's own output shape: what it prints are the files
    # the tickets named, and the line says so rather than calling them a
    # closure.
    root = repo({"a/one.js": "x\n", "b/two.js": "x\n"}, agents=None)
    out = subprocess.run(
        [sys.executable, CLOSURE, root, "1=a/one.js", "2=b/two.js"],
        capture_output=True,
        text=True,
    )
    assert out.returncode == 0, out
    assert "clumping: no closure" in out.stdout, out.stdout
    assert "named, no closure resolved" in out.stdout, out.stdout
    assert "in the closure" not in out.stdout, out.stdout


def test_a_malformed_candidate_is_one_stderr_line_not_a_traceback(repo):
    root = repo(SHARED)
    out = subprocess.run(
        [sys.executable, CLOSURE, root, "not-a-candidate"],
        capture_output=True,
        text=True,
    )
    assert out.returncode == 1, out
    assert out.stderr.startswith("closure.py: "), out.stderr
    assert "Traceback" not in out.stderr, out.stderr


def test_a_dot_slash_spelling_is_the_bare_file(repo):
    # `./a/one.js` is ordinary ticket-body and command-line spelling, and the
    # hold in `loop.py dispatch` compares paths as strings.
    root = repo({"a/one.js": "x\n"}, agents=None)
    got = C.clumps(root, [candidate(1, "./a/one.js")])
    assert got["clumps"][0]["files"] == ["a/one.js"], got


def test_an_absolute_candidate_path_is_the_file_it_names(repo):
    root = repo(SHARED)
    got = C.clumps(
        root,
        [
            candidate(451, str(Path(root, "examples/_shared/line-kind.js"))),
            candidate(455, "examples/skyscraper/component.js"),
        ],
    )
    assert numbers(got) == [[451], [455]], got


def test_a_candidate_file_outside_the_repo_is_refused_not_guessed_at(repo):
    root = repo(SHARED)
    with pytest.raises(C.ClosureError) as exc:
        C.resolve_closure(root, ["../elsewhere/x.js"])
    assert "outside the repo" in str(exc.value), exc.value


def test_a_subtree_clump_carries_no_closure_key(repo):
    # There is no closure in this mode, and a `closure` key holding the
    # tickets' declared files would hand a consumer back the declared seams
    # this reader exists to stop trusting.
    root = repo({"a/one.js": "x\n"}, agents=None)
    got = C.clumps(root, [candidate(1, "a/one.js")])
    assert "closure" not in got["clumps"][0], got
    assert got["clumps"][0]["files"] == ["a/one.js"], got


def test_a_resolved_clump_carries_both_its_files_and_its_closure(repo):
    root = repo(SHARED)
    got = C.clumps(root, [candidate(451, "examples/_shared/line-kind.js")])
    clump = got["clumps"][0]
    assert clump["files"] == ["examples/_shared/line-kind.js"], clump
    assert "examples/thermo/component.js" in clump["closure"], clump

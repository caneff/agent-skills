"""Tests for the run file: what `load` accepts and refuses, older files included."""
# ruff: noqa: F811  (a test parameter naming an imported fixture)

import json
import shutil
from pathlib import Path

import pytest
import runfile
from run_fixtures import drop_repo_field
from runfile_testlib import (  # noqa: F401  (fixtures are requested by name)
    AGENT_ID,
    AGENT_TREE,
    REPO,
    cache,
    hand_edit_clump,
    names_in,
    runs_in,
    three_clumps,
    write_run,
)


def test_a_run_file_written_before_the_repo_field_loads_and_names_no_target(cache):
    runfile.start("run-1", slots=1, root=cache, repo=REPO)
    drop_repo_field("run-1", cache)
    run = runfile.load("run-1", root=cache)
    assert run["repo"] is None, run
    with pytest.raises(runfile.RunFileError) as exc:
        runfile.target_repo(run)
    assert "names no target repo" in str(exc.value), exc.value


@pytest.mark.parametrize("bad", [7, "", "relative/path"])
def test_load_refuses_a_repo_field_that_is_not_a_path(cache, bad):
    runfile.start("run-1", slots=1, root=cache, repo=REPO)
    target = runfile.path("run-1", cache)
    with Path(target).open() as fh:
        run = json.load(fh)
    run["repo"] = bad
    with Path(target).open("w") as fh:
        json.dump(run, fh)
    with pytest.raises(runfile.RunFileError) as exc:
        runfile.load("run-1", root=cache)
    assert "target repo" in str(exc.value), (bad, exc.value)


def test_a_run_file_with_a_clump_both_landed_and_closed_is_refused_on_load(
    three_clumps, hand_edit_clump
):
    # The burn-skills-2026-09-30 shape: a clump landed at main's tip, then
    # marked closed by hand. Read as either, one reader is wrong.
    root = three_clumps
    hand_edit_clump(2, closed="already fixed on main")
    with pytest.raises(runfile.RunFileError) as exc:
        runfile.load("run-1", root=root)
    assert "#905 both landed and closed" in str(exc.value), exc.value


@pytest.mark.parametrize("bad", ["", True, "x\ry"])
def test_a_run_file_with_a_blank_close_reason_is_refused_on_load(
    three_clumps, hand_edit_clump, bad
):
    # `""` read as no close would put a finished clump back in flight.
    root = three_clumps
    hand_edit_clump(1, closed=bad)
    with pytest.raises(runfile.RunFileError) as exc:
        runfile.load("run-1", root=root)
    assert "close reason" in str(exc.value), (bad, exc.value)


def test_a_run_file_written_before_closes_existed_loads_with_none_closed(
    cache, hand_edit_clump
):
    # No landing in this run: a landed clump would trip the both-landed-and-
    # closed refusal before the fill-in this test is about could be read.
    root = cache
    runfile.start("run-1", slots=2, root=root, repo=REPO)
    runfile.clump("run-1", [901], "/w/a", "agent-a", root=root)
    runfile.clump("run-1", [903], "/w/b", "agent-b", root=root)
    for index in range(2):
        hand_edit_clump(index, closed=...)
    run = runfile.load("run-1", root=root)
    assert [c["closed"] for c in run["clumps"]] == [None, None], run


def test_a_trailing_newline_does_not_sneak_through_a_run_id_or_a_sha(cache):
    # `$` matches before a final newline; `\Z` does not. A run id with a
    # newline in it is a filename with a newline in it.
    with pytest.raises(runfile.RunFileError):
        runfile.start("run-1\n", slots=1, root=cache, repo=REPO)
    runfile.start("run-1", slots=1, root=cache, repo=REPO)
    runfile.clump("run-1", [901], "/w/a", "agent-a", root=cache)
    with pytest.raises(runfile.RunFileError):
        runfile.land("run-1", 901, "abc1234\n", root=cache)
    assert runs_in(cache) == ["run-1.json"], names_in(cache)


@pytest.mark.parametrize("bad", [0, -1, "3", 1.5, None, True])
def test_a_slot_budget_that_is_not_a_positive_count_is_refused(cache, bad):
    with pytest.raises(runfile.RunFileError):
        runfile.start("run-1", slots=bad, root=cache, repo=REPO)
    assert runs_in(cache) == [], names_in(cache)


def test_a_file_that_is_not_a_run_is_refused_rather_than_half_read(cache):
    # The file outlives the code that wrote it, so a shape this module does
    # not recognise has to say so, not KeyError three calls later.
    with Path(cache, "run-1.json").open("w") as fh:
        fh.write('{"run_id": "run-1", "slots": 2}')
    with pytest.raises(runfile.RunFileError) as exc:
        runfile.load("run-1", root=cache)
    assert "clumps" in str(exc.value), exc.value


@pytest.mark.parametrize("content", ['["not a run at all"]', "7", '"run-4"'])
def test_a_json_value_that_is_not_a_run_object_is_refused(cache, content):
    with Path(cache, "run-2.json").open("w") as fh:
        fh.write(content)
    with pytest.raises(runfile.RunFileError) as exc:
        runfile.load("run-2", root=cache)
    assert "not a run" in str(exc.value) or "missing" in str(exc.value), exc.value


def test_a_clump_entry_missing_its_agent_and_sha_is_refused(cache):
    bad = (
        '{"run_id": "run-1", "slots": 2, "controller": null,'
        ' "clumps": [{"tickets": [901]}]}'
    )
    with Path(cache, "run-1.json").open("w") as fh:
        fh.write(bad)
    with pytest.raises(runfile.RunFileError) as exc:
        runfile.load("run-1", root=cache)
    assert "clump" in str(exc.value), exc.value


@pytest.mark.parametrize(
    "clumps",
    [
        '{"a": 1}',
        "[[901]]",
        "7",
        "null",
        '[{"tickets": [], "workspace": "/w", "agent": "a", "landed": null}]',
    ],
)
def test_a_clump_entry_of_a_shape_this_module_does_not_know_is_refused(cache, clumps):
    name = "run-2"
    with Path(cache, f"{name}.json").open("w") as fh:
        fh.write(
            f'{{"run_id": "{name}", "slots": 1, "controller": null,'
            f' "clumps": {clumps}}}'
        )
    with pytest.raises(runfile.RunFileError):
        runfile.load(name, root=cache)


def test_a_run_file_that_resume_cannot_arithmetic_on_never_reaches_resume(cache):
    write_run(
        cache,
        "run-1",
        {"run_id": "run-1", "slots": "2", "controller": None, "clumps": []},
    )
    with pytest.raises(runfile.RunFileError) as exc:
        runfile.resume("run-1", [], root=cache)
    assert "slot budget" in str(exc.value), exc.value


def test_a_run_file_from_before_hold_requests_loads_with_none_2357(cache):
    run = runfile.start("run-w", root=cache, repo=str(Path(__file__).resolve().parent))
    run.pop("holds")
    write_run(cache, "run-w", run)
    assert runfile.load("run-w", cache)["holds"] == []


@pytest.mark.parametrize(
    "hold_request",
    [{"ticket": "901", "reason": "x"}, {"ticket": 901, "reason": ""}, "901"],
)
def test_load_refuses_a_hold_request_it_cannot_read_2357(cache, hold_request):
    run = runfile.start("run-w", root=cache, repo=str(Path(__file__).resolve().parent))
    write_run(cache, "run-w", {**run, "holds": [hold_request]})
    with pytest.raises(runfile.RunFileError, match=r"hold|ticket|reason"):
        runfile.load("run-w", cache)


@pytest.mark.parametrize(
    "waiver",
    [
        {"ticket": 901, "hold": "blockers", "reason": "x"},
        {"ticket": "901", "hold": "shared-file", "reason": "x"},
        {"ticket": 901, "hold": "shared-file", "reason": ""},
        "901",
    ],
)
def test_load_refuses_a_waiver_it_cannot_read_2364(cache, waiver):
    run = runfile.start("run-w", root=cache, repo=str(Path(__file__).resolve().parent))
    write_run(cache, "run-w", {**run, "waivers": [waiver]})
    with pytest.raises(runfile.RunFileError, match=r"waiver|hold|ticket|reason"):
        runfile.load("run-w", cache)


def test_load_reads_a_shared_file_waiver_written_before_2357(cache):
    run = runfile.start("run-w", root=cache, repo=str(Path(__file__).resolve().parent))
    old = {"ticket": 901, "hold": "shared-file", "reason": "rebase is cheap"}
    write_run(cache, "run-w", {**run, "waivers": [old]})
    assert runfile.load("run-w", cache)["waivers"] == [old]


def test_a_clump_written_before_kinds_reads_back_as_a_pane(
    three_clumps, hand_edit_clump
):
    hand_edit_clump(0, kind=...)
    got = runfile.load("run-1", root=three_clumps)["clumps"]
    assert got[0]["kind"] == "pane", got


def test_a_subagent_clump_written_before_kinds_reads_back_as_a_subagent(
    cache, hand_edit_clump
):
    runfile.start("run-1", slots=3, root=cache, repo=REPO)
    runfile.clump("run-1", [901], AGENT_TREE, AGENT_ID, root=cache)
    hand_edit_clump(0, kind=...)
    assert runfile.load("run-1", root=cache)["clumps"][0]["kind"] == "subagent"


def test_a_clump_kind_the_code_does_not_know_is_refused(three_clumps, hand_edit_clump):
    hand_edit_clump(0, kind="tab")
    with pytest.raises(runfile.RunFileError, match="tab"):
        runfile.load("run-1", root=three_clumps)


def test_a_run_file_that_names_another_run_is_refused_on_load(cache):
    runfile.start("run-1", root=cache, repo=REPO)
    shutil.copy(runfile.path("run-1", cache), runfile.path("run-2", cache))

    with pytest.raises(runfile.RunFileError, match="says it is run 'run-1'"):
        runfile.load("run-2", cache)


@pytest.mark.parametrize(
    ("fields", "needle"),
    [
        ({"backend": "bogus"}, "bogus"),
        (
            {"backend": "agy", "kind": "pane", "subagent_branch": "subagent-a"},
            "subagent",
        ),
        ({"backend": "agy", "kind": None, "subagent_branch": "subagent-a"}, "subagent"),
        (
            {"backend": "agy", "kind": "subagent", "subagent_branch": None},
            "subagent_branch",
        ),
        (
            {"backend": "agy", "kind": "subagent", "subagent_branch": "implement-1"},
            "subagent_branch",
        ),
        (
            {"backend": "agy", "kind": "subagent", "subagent_branch": "subagent-"},
            "subagent_branch",
        ),
        (
            {"backend": "agy", "kind": "subagent", "subagent_branch": "subagent-a b"},
            "subagent_branch",
        ),
        ({"backend": "claude", "subagent_branch": "subagent-\n"}, "subagent_branch"),
    ],
)
def test_load_refuses_invalid_agy_or_backend_clump_fields(
    three_clumps, hand_edit_clump, fields, needle
):
    hand_edit_clump(0, **fields)
    with pytest.raises(runfile.RunFileError, match=needle):
        runfile.load("run-1", root=three_clumps)

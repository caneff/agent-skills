"""The merge check over the review ledger: a row or a skip per axis, matched to
the sidecar on disk, and later review rounds. Seam: `fix_check_test.py`;
world: `fix_check_testlib.py`."""
# ruff: noqa: F811 (a test takes an imported fixture by name)

import json
import sys
from pathlib import Path

import fix_check_findings
import pytest
from fix_check_testlib import (  # noqa: F401 (fixtures are taken by name)
    age,
    assert_fix_check,
    clean,
    disputed,
    fixed,
    make_world,
    world,
)

sys.path.insert(
    0, str(Path(__file__).resolve().parent.parent / "multi-axis-code-review")
)
import review_ledger


# The ablation: a review the ledger records as skipped needs no sidecar.
@pytest.fixture
def no_standards(clean):
    for name in ("findings-standards-5.jsonl", "findings-standards-5.done"):
        (Path(clean.reviews) / name).unlink()
    return clean


def test_a_standards_axis_the_ledger_does_not_record_as_skipped_needs_its_sidecar(
    no_standards,
):
    assert_fix_check(no_standards, 1, "records no skip for it")


def test_a_skip_recorded_for_another_ticket_excuses_nothing(no_standards):
    no_standards.ledger_skip("standards", ticket=6)
    assert_fix_check(no_standards, 1, "records no skip for it")


def test_a_standards_axis_the_ledger_records_as_skipped_the_ablation_passes_with_no_sidecar(
    no_standards,
):
    no_standards.ledger_skip("standards")
    assert_fix_check(no_standards, 0, "0 findings")


# The cache directory is the folded repo name, the same key the ledger rows carry.
def test_a_checkout_named_agent_skills_reads_the_skills_cache_directory(make_world):
    w = make_world(checkout="agent-skills")
    w.findings()
    w.dispositions()
    assert_fix_check(w, 0, "0 findings")


# A review that ran left a ledger row beside its sidecar. The sidecar alone is
# not the row: a wave that never ran `append` leaves the ledger blind to the axis.
def test_an_axis_with_a_sidecar_and_no_ledger_row_is_refused(make_world):
    w = make_world()
    w.findings(ledger=False)
    w.dispositions()
    assert_fix_check(w, 1, "no ledger row for the standards review")


def test_only_the_axis_missing_its_ledger_row_is_named(make_world):
    w = make_world()
    w.findings(ledger=False)
    w.ledger_ran("standards")
    w.ledger_ran("correctness")
    w.dispositions()
    code, out = w.run()
    assert code == 1 and "no ledger row for the spec review" in out, out
    assert "standards review" not in out and "correctness review" not in out, out


def test_a_ledger_row_of_another_repo_is_no_row_for_this_one(make_world):
    w = make_world()
    w.findings(ledger=False)
    for axis in ("standards", "spec", "correctness"):
        w.ledger_ran(axis, repo="sudoku-kit")
    w.dispositions()
    assert_fix_check(
        w, 1, "no ledger row for the standards review of #5 under repo skills-repo"
    )


def test_a_skip_row_beside_a_sidecar_is_no_evidence_the_review_ran(make_world):
    w = make_world()
    w.findings(ledger=False)
    w.ledger_skip("standards")
    w.dispositions()
    assert_fix_check(w, 1, "a skip row is not one")


def test_a_ledger_row_of_another_ticket_is_no_row_for_this_one(make_world):
    w = make_world()
    w.findings(ledger=False)
    for axis in ("standards", "spec", "correctness"):
        w.ledger_ran(axis, ticket=6, digest=None)
    w.dispositions()
    assert_fix_check(w, 1, "no ledger row for the standards review")


# The row must date to this wave. Rows carry the sha256 of the sidecar
# `append` read, and the gate wants one matching the sidecar on disk, so an
# earlier dispatch's row cannot satisfy it.
def second_wave(w):
    """A world whose first wave appended its rows, then rewrote the spec sidecar with one finding."""
    w.findings()
    w.put(
        f"findings-spec-{w.n}.jsonl",
        json.dumps(
            {"id": "P1", "axis": "spec", "severity": "hard", "file": "f", "title": "t"}
        )
        + "\n",
    )
    return w


def test_a_second_wave_that_rewrote_the_sidecar_without_appending_is_refused(
    make_world,
):
    w = second_wave(make_world())
    w.dispositions(disputed("P1"))
    assert_fix_check(w, 1, "carries no row for this wave's findings-spec-5.jsonl")


def test_the_second_wave_appending_again_passes(make_world):
    w = second_wave(make_world())
    w.ledger_ran("spec")
    w.dispositions(disputed("P1"))
    assert_fix_check(w, 0, "1 findings")


def test_a_row_written_before_the_hash_existed_is_refused_naming_the_re_append(
    make_world,
):
    w = make_world()
    w.findings(ledger=False)
    for axis in ("standards", "spec", "correctness"):
        w.ledger_ran(axis, digest=None)
    w.dispositions()
    code, out = w.run()
    assert (
        code == 1
        and "holds its sha256" in out
        and "re-append: review_ledger.py append" in out
    ), out
    assert "no ledger row for the" not in out, out


def test_a_skip_row_needs_no_hash_and_no_sidecar(make_world):
    w = make_world()
    w.findings(ledger=False)
    w.ledger_ran("standards")
    w.ledger_ran("correctness")
    w.ledger_skip("spec")
    (Path(w.reviews) / f"findings-spec-{w.n}.jsonl").unlink()
    (Path(w.reviews) / f"findings-spec-{w.n}.done").unlink()
    w.dispositions()
    assert_fix_check(w, 0, "0 findings")


def test_a_mutation_correction_row_in_the_ledger_is_no_row_for_a_review(clean):
    """A `correction` row has no `status`; the check reads the folded ledger, not the raw one."""
    clean.ledger_row(
        "worker-mutation",
        "known",
        top={"row_id": "r/5/worker-mutation/1/m", "outcome": "red"},
    )
    clean.ledger_row(
        "correction",
        "known",
        top={
            "row_id": "r/5/worker-mutation/1/m/correction/1",
            "corrects": "r/5/worker-mutation/1/m",
            "outcome": "green",
            "target_sha256": "stale",
            "status": None,
        },
    )
    assert_fix_check(clean, 0, "0 findings")


# A later round's sidecar is read like round 1's.


def test_a_round_two_finding_with_no_disposition_fails_and_names_its_id(world):
    world.findings(standards=["S1"])
    world.round_two("standards", ["S2"])
    world.dispositions(fixed("S1", world.fix_sha))
    assert_fix_check(world, 1, "no disposition for S2")


def test_a_round_two_sidecar_with_no_marker_fails(world):
    world.findings()
    world.round_two("spec", [], marker=False)
    world.dispositions()
    assert_fix_check(
        world,
        1,
        "findings-spec-5-r2.jsonl has no completion marker findings-spec-5-r2.done",
    )


def test_a_round_two_marker_with_no_sidecar_fails(world):
    world.findings()
    world.put("findings-spec-5-r2.done", "")
    world.dispositions()
    assert_fix_check(
        world, 1, "findings-spec-5-r2.done has no sidecar findings-spec-5-r2.jsonl"
    )


def test_a_round_two_sidecar_whose_digest_has_no_ledger_row_fails(world):
    world.findings()
    world.round_two("spec", ["P1"], ledger=False)
    world.dispositions(disputed("P1"))
    assert_fix_check(world, 1, "no ledger row for the spec review of #5 round 2")


def test_a_round_one_row_does_not_vouch_for_a_byte_identical_round_two_sidecar(world):
    world.findings()  # three empty round-1 sidecars, each rowed
    world.round_two(
        "spec", [], ledger=False
    )  # empty too: the same digest as round 1's row
    world.dispositions()
    assert_fix_check(world, 1, "no ledger row for the spec review of #5 round 2")


def test_a_round_two_correctness_finding_needs_a_rating(world):
    world.findings()
    world.put(
        "findings-correctness-5-r2.jsonl",
        json.dumps({"id": "C1", "axis": "correctness"}) + "\n",
    )
    world.put("findings-correctness-5-r2.done", "")
    world.ledger_ran("correctness", round=2)
    world.dispositions(disputed("C1"))
    assert_fix_check(world, 1, "findings-correctness-5-r2.jsonl:1 has no rating")


def test_a_stale_round_two_sidecar_is_an_earlier_dispatchs(make_world):
    w = make_world()
    w.findings()
    w.round_two("standards", [])
    w.dispositions()
    age(
        w, ("findings-standards-5-r2.jsonl", "findings-standards-5-r2.done"), 10 * 86400
    )
    assert_fix_check(
        w, 1, "findings-standards-5-r2.jsonl is older than the first commit"
    )


def test_a_disposed_rowed_and_marked_round_one_plus_round_two_passes(world):
    world.findings(standards=["S1"])
    world.round_two("standards", ["S2"])
    world.dispositions(fixed("S1", world.fix_sha), disputed("S2"))
    assert_fix_check(world, 0, "2 findings, each disposed once")


def test_a_skipped_round_one_excuses_round_one_and_not_a_round_two_that_ran(world):
    world.findings(standards=["S1"], spec=[], correctness=[])
    (Path(world.reviews) / "findings-spec-5.jsonl").unlink()
    (Path(world.reviews) / "findings-spec-5.done").unlink()
    world.ledger_skip("spec")
    world.round_two("spec", ["P1"])
    world.dispositions(fixed("S1", world.fix_sha), disputed("P1"))
    assert_fix_check(world, 0, "2 findings, each disposed once")


def test_a_skipped_round_one_leaves_a_round_two_with_no_row_refused(world):
    world.findings()
    (Path(world.reviews) / "findings-spec-5.jsonl").unlink()
    (Path(world.reviews) / "findings-spec-5.done").unlink()
    world.ledger_skip("spec")
    world.round_two("spec", [], ledger=False)
    world.dispositions()
    assert_fix_check(world, 1, "no ledger row for the spec review of #5 round 2")


def test_a_round_spelled_two_ways_is_read_in_both(world):
    world.findings()
    world.round_two("spec", [])
    world.round_two("spec", ["P9"], name="round2")
    world.dispositions()
    assert_fix_check(world, 1, "no disposition for P9")


def test_a_ledger_row_with_no_round_is_round_one(world):
    world.findings(ledger=False)
    for axis in ("standards", "spec", "correctness"):
        world.ledger_ran(axis, round=None)
    world.dispositions()
    assert_fix_check(world, 0, "0 findings")


def test_a_ledger_row_with_a_malformed_round_vouches_for_nothing(world):
    world.findings(ledger=False)
    for axis in ("standards", "spec"):
        world.ledger_ran(axis)
    world.ledger_ran("correctness", round=0)
    world.dispositions()
    assert_fix_check(world, 1, "no ledger row for the correctness review of #5")


def test_findings_is_the_one_entry_point_and_returns_ids_problems_and_notes(
    world, monkeypatch
):
    world.findings(standards=["S1"], spec=["S1"], correctness=["C1"], ledger=False)
    world.ledger_ran("standards")
    world.ledger_ran("spec")
    world.gemini(status=1)
    monkeypatch.setattr(
        review_ledger, "DEFAULT_LEDGER", Path(world.reviews).parent / "ledger.jsonl"
    )
    ids, problems, notes = fix_check_findings.findings(
        world.reviews, world.n, lambda path: None
    )
    assert ids == ["S1", "S1", "C1"]
    assert len(problems) == 2, problems
    assert "no ledger row for the correctness review of #5" in problems[0]
    assert problems[1] == "S1 is raised twice across the findings sidecars"
    assert notes == ["gemini pass refused (status 1), its findings are not required"]

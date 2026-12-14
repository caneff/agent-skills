"""The merge check over the sidecars: one disposition per finding, `fixed` and
`moved` judged, ratings and completion markers, and the retired Gemini record
(#2582). Seam and world: `fix_check_test.py`."""
# ruff: noqa: F811 (a test takes an imported fixture by name)

import json
from pathlib import Path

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


@pytest.fixture
def reviewed(world):
    """Standards S1 and spec P1 found; the cache otherwise empty of dispositions."""
    world.findings(standards=["S1"], spec=["P1"])
    return world


def test_nothing_in_the_cache_the_reviewers_never_ran(world):
    assert_fix_check(world, 1, "findings-standards-5.jsonl is missing")


def test_no_findings_and_no_dispositions_sidecar_a_missing_file_is_not_a_clean_review(
    world,
):
    world.findings()
    assert_fix_check(world, 1, "dispositions-5.jsonl is missing")


def test_findings_and_no_dispositions_sidecar(reviewed):
    assert_fix_check(reviewed, 1, "dispositions-5.jsonl is missing")


def test_every_finding_disposed_once_passes(reviewed):
    reviewed.dispositions(
        fixed("S1", reviewed.fix_sha), disputed("P1", "the ticket asks for it")
    )
    assert_fix_check(reviewed, 0, "2 findings")


@pytest.mark.parametrize(
    "name, lines, code, needle",
    [
        (
            "one finding with no disposition",
            lambda w: [fixed("S1", w.fix_sha)],
            1,
            "no disposition for P1",
        ),
        (
            "one finding disposed twice",
            lambda w: [fixed("S1", w.fix_sha), fixed("S1", w.fix_sha), disputed("P1")],
            1,
            "repeats finding id 'S1'",
        ),
        (
            "a disposition for no finding",
            lambda w: [fixed("S1", w.fix_sha), disputed("P1"), fixed("X9", w.fix_sha)],
            1,
            "X9 is no finding",
        ),
        (
            "a fixed sha already on main is not a fix on the branch",
            lambda w: [fixed("S1", w.base_sha), disputed("P1")],
            1,
            "S1: fixed sha",
        ),
        (
            "a fixed sha that is no commit here",
            lambda w: [fixed("S1", "0" * 40), disputed("P1")],
            1,
            "S1: fixed sha",
        ),
        (
            "a symbolic fixed sha is refused: it means another commit from another checkout",
            lambda w: [fixed("S1", "HEAD"), disputed("P1")],
            1,
            "S1: fixed sha HEAD",
        ),
        (
            "an abbreviated fixed sha resolves",
            lambda w: [fixed("S1", w.fix_sha[:9]), disputed("P1")],
            0,
            "2 findings",
        ),
        (
            "a finding moved onto the ticket this review is of would be lost at the merge",
            lambda w: [
                fixed("S1", w.fix_sha),
                {"id": "P1", "outcome": "moved", "ticket": 5},
            ],
            1,
            "P1: moved ticket #5 is the ticket this review is of",
        ),
        (
            "a moved line without an integer ticket",
            lambda w: [
                fixed("S1", w.fix_sha),
                {"id": "P1", "outcome": "moved", "ticket": "77"},
            ],
            1,
            "P1: moved without a ticket number",
        ),
        (
            "the removed outcome leftover",
            lambda w: [fixed("S1", w.fix_sha), {"id": "P1", "outcome": "leftover"}],
            1,
            "its outcome is 'leftover'",
        ),
        (
            "the removed outcome filed",
            lambda w: [fixed("S1", w.fix_sha), {"id": "P1", "outcome": "filed"}],
            1,
            "its outcome is 'filed'",
        ),
        (
            "the removed outcome handed-back",
            lambda w: [fixed("S1", w.fix_sha), {"id": "P1", "outcome": "handed-back"}],
            1,
            "its outcome is 'handed-back'",
        ),
        (
            "standards and spec findings need no rating",
            lambda w: [fixed("S1", w.fix_sha), disputed("P1")],
            0,
            "2 findings",
        ),
        (
            "disputed with no reason",
            lambda w: [fixed("S1", w.fix_sha), disputed("P1", "  ")],
            1,
            "P1: disputed without a reason",
        ),
    ],
    ids=lambda v: v if isinstance(v, str) and " " in v else None,
)
def test_dispositions_of_standards_and_spec_findings(
    reviewed, name, lines, code, needle
):
    reviewed.dispositions(*lines(reviewed))
    assert_fix_check(reviewed, code, needle)


def test_a_moved_ticket_that_is_open_passes(reviewed):
    reviewed.dispositions(
        fixed("S1", reviewed.fix_sha), {"id": "P1", "outcome": "moved", "ticket": 77}
    )
    reviewed.tickets = {77: "OPEN"}
    reviewed.write_gh()
    assert_fix_check(reviewed, 0, "2 findings")


def test_a_finding_moved_onto_a_ticket_a_later_commit_of_the_branch_closes_passes(
    reviewed,
):
    reviewed.dispositions(
        fixed("S1", reviewed.fix_sha), {"id": "P1", "outcome": "moved", "ticket": 6}
    )
    reviewed.tickets = {6: "OPEN"}
    reviewed.write_gh()
    assert_fix_check(reviewed, 0, "2 findings")


def test_a_moved_ticket_that_is_closed(reviewed):
    reviewed.dispositions(
        fixed("S1", reviewed.fix_sha), {"id": "P1", "outcome": "moved", "ticket": 77}
    )
    reviewed.tickets = {77: "CLOSED"}
    reviewed.write_gh()
    assert_fix_check(reviewed, 1, "P1: moved ticket #77 is CLOSED")


def test_a_gh_that_cannot_answer_is_the_environments_exit_2_not_a_refusal_the_worker_fixes(
    reviewed,
):
    reviewed.dispositions(
        fixed("S1", reviewed.fix_sha), {"id": "P1", "outcome": "moved", "ticket": 77}
    )
    reviewed.tickets = {}
    reviewed.write_gh()
    assert_fix_check(reviewed, 2, "`gh issue view 77` failed")


# A correctness finding carries its CONFIRMED/PLAUSIBLE rating in the sidecar.
@pytest.fixture
def correctness(world):
    world.findings(correctness=["C1"])
    world.dispositions(disputed("C1"))
    return world


def test_a_correctness_finding_with_a_rating_passes(correctness):
    assert_fix_check(correctness, 0, "1 findings")


def test_a_correctness_finding_with_no_rating_is_refused(correctness):
    correctness.put(
        "findings-correctness-5.jsonl",
        json.dumps(
            {
                "id": "C1",
                "axis": "correctness",
                "severity": "hard",
                "file": "f",
                "title": "t",
            }
        )
        + "\n",
    )
    assert_fix_check(correctness, 1, "findings-correctness-5.jsonl:1 has no rating")


def test_a_correctness_rating_outside_confirmed_plausible_is_refused_by_naming_the_wrong_value(
    correctness,
):
    correctness.put(
        "findings-correctness-5.jsonl",
        json.dumps(
            {
                "id": "C1",
                "axis": "correctness",
                "severity": "hard",
                "rating": "LIKELY",
                "file": "f",
                "title": "t",
            }
        )
        + "\n",
    )
    assert_fix_check(correctness, 1, "rating 'LIKELY' is not CONFIRMED or PLAUSIBLE")


def test_three_empty_sidecars_with_their_markers_need_no_dispositions(clean):
    assert_fix_check(clean, 0, "0 findings")


def test_an_empty_sidecar_without_its_marker_is_a_reviewer_that_may_have_crashed(clean):
    (Path(clean.reviews) / "findings-spec-5.done").unlink()
    assert_fix_check(clean, 1, "findings-spec-5.jsonl has no completion marker")


def test_a_non_empty_sidecar_without_its_marker_may_be_truncated_refused_too(world):
    world.findings(spec=["P1"])
    (Path(world.reviews) / "findings-spec-5.done").unlink()
    world.dispositions(disputed("P1"))
    assert_fix_check(world, 1, "findings-spec-5.jsonl has no completion marker")


def test_a_sidecar_older_than_the_branch_is_a_leftover_of_an_earlier_dispatch(world):
    world.findings(spec=["P1"])
    world.dispositions(disputed("P1"))
    age(world, ("findings-spec-5.jsonl", "findings-spec-5.done"), 10 * 86400)
    assert_fix_check(world, 1, "findings-spec-5.jsonl is older than the first commit")


def test_a_stale_dispositions_sidecar_is_refused_the_same_way(clean):
    age(clean, ("dispositions-5.jsonl",), 10 * 86400)
    assert_fix_check(clean, 1, "dispositions-5.jsonl is older than the first commit")


def test_a_malformed_sidecar_line_is_not_skipped(clean):
    clean.put("findings-spec-5.jsonl", '{"id": "P1"')
    assert_fix_check(clean, 1, "findings-spec-5.jsonl:1")


# Gemini: its findings are `gemini-gate-<k>`, the id `review_ledger.py` harvests under.
def test_a_gemini_finding_with_no_disposition(clean):
    clean.gemini()
    clean.dispositions(fixed("gemini-gate-1", clean.fix_sha))
    assert_fix_check(clean, 1, "no disposition for gemini-gate-2")


def test_both_gemini_findings_disposed(clean):
    clean.gemini()
    clean.dispositions(fixed("gemini-gate-1", clean.fix_sha), disputed("gemini-gate-2"))
    assert_fix_check(clean, 0, "2 findings")


def test_a_gemini_run_that_errored_is_a_skipped_pass_named(clean):
    clean.gemini(status=1)
    assert_fix_check(clean, 0, "gemini pass refused")


def test_a_gemini_run_the_branch_moved_under_is_refused_the_same_way(clean):
    clean.gemini(launch="a" * 40)
    assert_fix_check(clean, 0, "gemini pass refused")


def test_a_gemini_output_the_parser_cannot_read_is_not_a_clean_pass(clean):
    clean.gemini(out="garbage\n")
    assert_fix_check(clean, 1, "gemini-adversarial-5-gate.out")


def test_an_unreadable_gemini_record_is_refused_not_read_as_no_pass(clean):
    clean.gemini(out="garbage\n")
    clean.put("gemini-adversarial-5-gate.json", "{not json")
    assert_fix_check(clean, 1, "gemini-adversarial-5-gate.json is unreadable")


def test_a_gemini_run_with_no_findings_needs_no_dispositions(clean):
    clean.gemini(out="No material findings\n")
    assert_fix_check(clean, 0, "0 findings")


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


def test_no_gemini_record_and_no_gemini_gate_row_passes(clean):  # retired, #2582
    assert not list(Path(clean.reviews).glob("gemini-*"))
    assert_fix_check(clean, 0, "0 findings")

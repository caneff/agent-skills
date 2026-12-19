"""render-brief.py: the one source of an axis reviewer's brief. Seam: the
CLI, run against a throwaway worktree directory. This file is what the brief
says and which inputs are refused; `render_brief_output_test.py` is where it
is written and what a later round names. Each case asserts the line it is
about, so a render that fails for another reason (a missing input, a bad path)
does not pass for the one under test (`AGENTS.md` § Recurring defect classes,
class 3).
"""

import argparse
import importlib.util
import re
from pathlib import Path

import pytest
from render_brief_support import RENDER, render, render_line, section

pytestmark = pytest.mark.usefixtures("home")

SHAPES = (
    "an absent or malformed answer read as a benign one",
    "a stated fallback with no mechanism behind it",
    "a test that passes for a reason other than the one it claims",
)


def test_a_minimal_render_succeeds(wt, diff):
    code, _, err = render(wt, diff)
    assert code == 0, err


def test_the_diffs_line_count_is_read_from_the_file_not_asserted(wt, diff):
    _, out, _ = render(wt, diff)
    assert "(7 lines)" in out, out


def test_the_report_filename_is_pinned_once_for_this_axis_and_ticket(wt, diff):
    _, out, _ = render(wt, diff)
    assert out.count("review-standards-1395.md") == 1 and "review-spec" not in out, out


def test_the_sidecar_and_marker_names_are_pinned(wt, diff):
    _, out, _ = render(wt, diff)
    assert (
        "findings-standards-1395.jsonl" in out and "findings-standards-1395.done" in out
    ), out


# Standards sources are listed from the worktree with ls, not asserted.
def test_a_standards_file_present_in_the_worktree_is_listed(wt, diff):
    _, out, _ = render(wt, diff)
    assert "CODING_STANDARDS.md" in (section(out, "Standards sources") or ""), out


def test_a_standards_file_absent_from_the_worktree_is_not_listed(wt, diff):
    _, out, _ = render(wt, diff)
    assert "CONTRIBUTING.md" not in (section(out, "Standards sources") or ""), out


def test_the_domain_glossary_present_in_the_worktree_is_listed_as_glossary(wt, diff):
    (Path(wt) / "GLOSSARY.md").write_text("x\n")
    _, out, _ = render(wt, diff)
    assert "GLOSSARY.md" in (section(out, "Standards sources") or ""), out


def test_defect_classes_absent_the_three_shapes_are_inline_and_the_file_is_not_named(
    wt, diff
):
    _, out, _ = render(wt, diff)
    src, dc = (
        section(out, "Standards sources") or "",
        section(out, "Defect classes") or "",
    )
    assert all(s in dc for s in SHAPES) and "defect-classes.md" not in src, dc


def test_defect_classes_present_is_listed_as_a_source_and_read_by_name(wt, diff):
    (Path(wt) / "docs" / "agents" / "defect-classes.md").write_text("x\n")
    _, out, _ = render(wt, diff)
    src, dc = (
        section(out, "Standards sources") or "",
        section(out, "Defect classes") or "",
    )
    assert (
        "docs/agents/defect-classes.md" in src and "docs/agents/defect-classes.md" in dc
    ), (src, dc)
    assert not any(s in dc for s in SHAPES), dc


# Rulings, the worker's choices and claims stay in their own sections.
@pytest.fixture
def judged(wt, diff):
    _, out, _ = render(
        wt,
        diff,
        "--ruling",
        "RULED-X by Chris",
        "--choice",
        "CHOSE-Y by worker",
        "--claim",
        "S1: CLAIM-Z the worker says it fixed this",
    )
    return out


def test_a_ruling_is_printed_under_settled_decisions_only(judged):
    assert (
        "RULED-X" in (section(judged, "Settled decisions") or "")
        and judged.count("RULED-X") == 1
    ), judged


def test_a_workers_choice_is_never_settled_own_section_flagged(judged):
    settled, own = (
        section(judged, "Settled decisions") or "",
        section(judged, "Worker's own choices") or "",
    )
    assert "CHOSE-Y" in own and "flag" in own.lower() and "CHOSE-Y" not in settled, (
        judged
    )


def test_a_claim_is_printed_under_the_claims_heading_only_as_a_claim_to_check(judged):
    settled, claims = (
        section(judged, "Settled decisions") or "",
        section(judged, "Claims to check") or "",
    )
    assert (
        "CLAIM-Z" in claims
        and judged.count("CLAIM-Z") == 1
        and "claim" in claims.lower()
    )
    assert "CLAIM-Z" not in settled, judged


def test_no_claims_no_claims_heading(wt, diff):
    _, out, _ = render(wt, diff)
    assert section(out, "Claims to check") is None, out


def test_no_rulings_the_list_says_none_rather_than_vanishing(wt, diff):
    _, out, _ = render(wt, diff)
    assert (
        "settled decisions: none" in (section(out, "Settled decisions") or "").lower()
    ), out


OUTCOME_WORD = r"\b(fixed|moved|disputed)\b"


def test_the_renderer_never_emits_an_outcome_of_its_own(wt, diff):
    """Scoped to the generated sections: given a ruling, a choice and a claim
    that carry no outcome word, each section is rendered and none of them
    assigns an outcome; no section is an `outcome` field."""
    _, out, _ = render(
        wt,
        diff,
        "--ruling",
        "keep the old name",
        "--choice",
        "split the helper",
        "--claim",
        "S1: the suite ran",
        axis="correctness",
    )
    assert '"outcome"' not in out, out
    for heading in ("Settled decisions", "Worker's own choices", "Claims to check"):
        body = section(out, heading)
        assert body, (heading, out)
        assert not re.search(OUTCOME_WORD, body), (heading, out)


def test_a_claims_own_words_are_the_only_place_an_outcome_word_appears(wt, diff):
    _, out, _ = render(wt, diff, "--claim", "S1: it says fixed", axis="correctness")
    claims = section(out, "Claims to check") or ""
    assert "it says fixed" in claims, out
    assert "it says fixed" not in (section(out, "Settled decisions") or ""), out
    assert len(re.findall(OUTCOME_WORD, claims)) == 1, claims


def test_default_worker_count_and_wall_clock_ceiling_are_stated(wt, diff):
    _, out, _ = render(wt, diff)
    assert "at most 1 worker" in out and "600 seconds" in out, out


def test_worker_count_and_ceiling_are_taken_from_the_inputs(wt, diff):
    _, out, _ = render(wt, diff, "--workers", "3", "--ceiling", "90")
    assert "at most 3 worker" in out and "90 seconds" in out, out


# The rating field belongs to the correctness sidecar.
def test_the_correctness_sidecar_schema_carries_rating_confirmed_plausible(wt, diff):
    _, out, _ = render(wt, diff, axis="correctness")
    assert '"rating": "CONFIRMED" or "PLAUSIBLE"' in out, out


def test_the_spec_sidecar_schema_carries_no_rating(wt, diff):
    _, out, _ = render(wt, diff, axis="spec")
    assert '"rating"' not in out, out


def test_an_empty_worktree_is_refused_not_read_as_the_cwd(diff):
    """`Path("")` is the cwd: an unset `$WT` must not render against it."""
    code, out, err = render_line("", diff)
    assert code == 2 and "is not a directory" in err, (code, out, err)


def test_a_missing_diff_capture_is_refused_by_name(wt, tmp_path):
    code, out, err = render(wt, str(tmp_path / "nope.patch"))
    assert code == 2 and "nope.patch" in err and not out, err


def test_an_empty_diff_capture_is_refused(wt, tmp_path):
    (tmp_path / "empty.patch").write_text("")
    code, out, err = render(wt, str(tmp_path / "empty.patch"))
    assert code == 2 and "empty" in err and not out, err


def test_a_worktree_that_is_not_a_directory_is_refused(tmp_path, diff):
    code, _, err = render(str(tmp_path / "no-such-dir"), diff)
    assert code == 2 and "no-such-dir" in err, err


def test_an_unknown_axis_is_refused(wt, diff):
    code, _, err = render(wt, diff, axis="docs")
    assert code == 2, err


def test_a_spec_axis_with_neither_spec_nor_no_spec_is_refused(wt, diff):
    code, out, err = render(wt, diff, axis="spec", explicit_spec=True)
    assert code == 2 and "--spec" in err and not out, err


def test_spec_together_with_no_spec_is_refused(wt, diff):
    code, out, err = render(wt, diff, "--spec", "x.md", "--no-spec", axis="correctness")
    assert code == 2 and "both" in err and not out, err


def test_no_spec_renders_no_spec_available(wt, diff):
    code, out, err = render(wt, diff, "--no-spec", axis="correctness")
    assert code == 0 and "no spec available" in out, err


def test_a_claim_with_no_id_is_refused_naming_what_an_id_may_be(wt, diff):
    code, _, err = render(wt, diff, "--claim", "no colon here")
    assert code == 2 and "no colon here" in err, err
    assert "any one-token label" in err, err


def test_a_claim_label_that_is_no_finding_id_is_accepted(wt, diff):
    code, out, err = render(wt, diff, "--claim", "W1: ran it red")
    assert code == 0 and "W1: ran it red" in out, err


# The capture's stat line reaches the prompt.
def test_the_captures_stat_line_is_printed_under_inputs(wt, diff):
    stat = "captured: 3 files; excluded 1 generated file(s): g/x.json"
    _, out, _ = render(wt, diff, "--capture-stat", stat)
    assert stat in (section(out, "Inputs") or ""), out


# The worker cap binds the witness check, which has its own concurrency.
# #1855: only the correctness axis runs tests, so it gets the whole review's budget, one
# worker per axis times three axes, and says why. The other two axes run nothing of the kind.
def test_the_correctness_prompt_gives_the_witness_check_the_whole_review_budget(
    wt, diff
):
    _, out, _ = render(wt, diff, "--workers", "2", axis="correctness")
    assert "--slots 6" in out, out
    assert "--slots 2" not in out, out
    assert "spec and standards" in out, out  # the reason sits beside the line


def test_one_worker_per_axis_is_three_witness_slots(wt, diff):
    _, out, _ = render(wt, diff, axis="correctness")
    assert "--slots 3" in out, out


@pytest.mark.parametrize("axis", ["standards", "spec"])
def test_a_prompt_with_no_witness_check_carries_no_slots(wt, diff, axis):
    _, out, _ = render(wt, diff, "--workers", "2", axis=axis)
    assert "--slots" not in out and "witness-check.sh --" not in out, out


def test_the_correctness_prompt_asks_for_the_unmutated_time_as_the_baseline(wt, diff):
    _, out, _ = render(wt, diff, axis="correctness")
    assert "--baseline-seconds" in out, out


# #1928: the review wave runs before the seam, so the targeted-files line is unconditional.
def test_the_correctness_brief_always_limits_its_test_run_to_the_mutants_target_files(
    wt, diff
):
    code, out, _ = render(wt, diff, axis="correctness")
    assert (
        code == 0
        and "run only the test files your planned mutants target" in out
        and "never the whole narrowed or full suite" in out
    ), (code, out)


def test_the_witness_slots_line_says_it_overrides_the_worker_count(wt, diff):
    _, out, _ = render(wt, diff, axis="correctness")
    assert "for the witness check this replaces the worker count above" in out, out


@pytest.mark.parametrize("axis", ["standards", "spec"])
def test_the_other_axes_carry_no_targeted_files_instruction(wt, diff, axis):
    code, out, _ = render(wt, diff, axis=axis)
    assert code == 0 and "your planned mutants target" not in out, (code, out)


@pytest.mark.parametrize(
    "axis,needle",
    [
        ("standards", "Over-engineering"),
        ("spec", "scope creep"),
        ("correctness", "witness-check.sh"),
    ],
)
def test_each_axis_brief_is_included(wt, diff, axis, needle):
    _, out, _ = render(wt, diff, axis=axis)
    assert needle in (section(out, "Brief") or ""), out


def _load_module():
    spec = importlib.util.spec_from_file_location("render_brief_mod", RENDER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _args(mod, tmp_path, **over):
    diff = tmp_path / "d.diff"
    diff.write_text("a\n")
    base = {
        "axis": "standards",
        "repo": "skills",
        "worktree": str(tmp_path),
        "ticket": "1",
        "base": "b",
        "diff": str(diff),
        "diff_command": "c",
        "commit": [],
        "spec": None,
        "no_spec": False,
        "ruling": [],
        "choice": [],
        "claim": [],
        "round": 1,
        "first_id": [],
        "workers": 1,
        "ceiling": 600,
        "test_command": None,
        "capture_stat": None,
    }
    base.update(over)
    return argparse.Namespace(**base)


def test_check_step_validates_without_rendering(tmp_path):
    """#1777: `check` accepts good inputs, reports the diff's line count, and refuses a bad one by itself,
    before any brief file is read."""
    mod = _load_module()
    assert mod.check(_args(mod, tmp_path)).lines == 1
    with pytest.raises(mod.BadInput, match="needs --spec"):
        mod.check(_args(mod, tmp_path, axis="spec"))

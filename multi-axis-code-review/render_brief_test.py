"""render-brief.py: the one source of an axis reviewer's brief. Seam: the
CLI, run against a throwaway worktree directory. Each case asserts the line
it is about, so a render that fails for another reason (a missing input, a
bad path) does not pass for the one under test (`AGENTS.md` § Recurring
defect classes, class 3).
"""

import argparse
import importlib.util
import json
import re
import subprocess
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
RENDER = HERE / "render-brief.py"
SHAPES = (
    "an absent or malformed answer read as a benign one",
    "a stated fallback with no mechanism behind it",
    "a test that passes for a reason other than the one it claims",
)


def render_line(
    worktree, diff, *extra, axis="standards", explicit_spec=False, repo="skills"
):
    """Run the CLI: (exit code, stdout, stderr). On success stdout is the one dispatch line."""
    args = [
        "python3",
        RENDER,
        "--axis",
        axis,
        "--repo",
        repo,
        "--worktree",
        worktree,
        "--ticket",
        "1395",
        "--base",
        "origin/main",
        "--diff",
        diff,
        "--diff-command",
        "git -C WT diff origin/main...HEAD",
        "--commit",
        "abc1234 first commit",
        *extra,
    ]
    if (
        axis != "standards"
        and not {"--spec", "--no-spec"} & set(extra)
        and not explicit_spec
    ):
        args.append("--no-spec")
    done = subprocess.run(args, capture_output=True, text=True)
    return done.returncode, done.stdout, done.stderr


def render(worktree, diff, *extra, **kwargs):
    """The rendered brief itself: read from the file the dispatch line names."""
    code, out, err = render_line(worktree, diff, *extra, **kwargs)
    if code != 0:
        return code, out, err
    return code, brief_at(out), err


def brief_at(line):
    path = re.search(r"(/\S+\.md)", line)
    assert path, f"the dispatch line names no brief path: {line!r}"
    with Path(path.group(1)).open() as fh:
        return fh.read()


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    """The review cache is under HOME: no render writes the real one."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    return tmp_path / "home" / ".cache" / "agent-reviews"


def section(out, heading):
    """The body of a `## heading` section, or None when there is no such heading."""
    m = re.search(
        rf"^## {re.escape(heading)}[^\n]*\n(.*?)(?=^## |\Z)", out, re.M | re.S
    )
    return m.group(1) if m else None


@pytest.fixture
def wt(tmp_path):
    path = tmp_path / "wt"
    (path / "docs" / "agents").mkdir(parents=True)
    (path / "CODING_STANDARDS.md").write_text("x\n")
    return str(path)


@pytest.fixture
def diff(tmp_path):
    path = tmp_path / "diff.patch"
    path.write_text("diff --git a/f b/f\n" * 7)
    return str(path)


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


# One ticket-numbered path, one dispatch line, never an overwritten brief.
def test_a_render_writes_the_brief_to_a_ticket_numbered_path_and_prints_one_line_naming_it(
    wt, diff, home
):
    code, line, err = render_line(wt, diff)
    path = home / "skills" / "brief-1395-standards.md"
    assert code == 0, err
    assert line.count("\n") == 1 and str(path) in line, line
    assert path.read_text().startswith("# Standards review of #1395 in skills")


def test_the_line_is_a_pointer_not_the_briefs_text(wt, diff):
    _, line, _ = render_line(wt, diff)
    assert "Settled decisions" not in line and "## " not in line and len(line) < 400, (
        line
    )


def test_a_second_wave_of_the_same_ticket_and_axis_writes_its_own_file(wt, diff, home):
    render_line(wt, diff, "--ruling", "first wave")
    first = (home / "skills" / "brief-1395-standards.md").read_text()
    code, line, err = render_line(wt, diff, "--ruling", "second wave")
    assert code == 0, err
    second = home / "skills" / "brief-1395-standards-2.md"
    assert str(second) in line and "second wave" in second.read_text()
    assert (home / "skills" / "brief-1395-standards.md").read_text() == first
    assert "first wave" in first and "second wave" not in first


def test_another_axis_of_the_same_ticket_takes_no_suffix(wt, diff, home):
    render_line(wt, diff)
    code, line, err = render_line(wt, diff, axis="spec")
    assert code == 0 and str(home / "skills" / "brief-1395-spec.md") in line, (
        line,
        err,
    )


def test_a_repo_typed_as_agent_skills_lands_in_the_skills_directory(wt, diff, home):
    code, line, err = render_line(wt, diff, repo="agent-skills")
    assert code == 0 and str(home / "skills" / "brief-1395-standards.md") in line, (
        line,
        err,
    )
    assert not (home / "agent-skills").exists()


def test_a_bad_input_writes_no_brief_and_prints_no_line(wt, tmp_path, home):
    empty = tmp_path / "empty.patch"
    empty.write_text("")
    code, line, err = render_line(wt, str(empty))
    assert code == 2 and line == "" and "is empty" in err
    assert not (home / "skills").exists()


@pytest.mark.parametrize("ticket", ["pr2385", "feature/x", "975-983", "0", " 7"])
def test_a_ticket_the_ledger_cannot_key_on_is_refused_with_no_brief(
    wt, diff, home, ticket
):
    code, line, err = render_line(wt, diff, "--ticket", ticket)
    assert code == 2 and line == "", (line, err)
    assert "--ticket" in err and "issue or PR number" in err, err
    assert not (home / "skills").exists()


def test_a_ticket_number_holding_a_zero_is_accepted(wt, diff, home):
    code, line, err = render_line(wt, diff, "--ticket", "2400")
    assert code == 0 and "brief-2400-standards.md" in line, (line, err)


# A second review round names its own files and continues the first round's finding ids.
def cache_dir(home, repo="skills"):
    path = home / repo
    path.mkdir(parents=True, exist_ok=True)
    return path


def write_sidecar(directory, name, ids, axis="standards"):
    (directory / name.replace(".jsonl", ".done")).touch()
    with (directory / name).open("w") as fh:
        for i in ids:
            fh.write(
                json.dumps(
                    {
                        "id": i,
                        "axis": axis,
                        "severity": "hard",
                        "file": "f",
                        "title": "t",
                    }
                )
                + "\n"
            )


def test_round_one_names_are_unchanged_and_carry_no_round_flag(wt, diff):
    _, out, _ = render(wt, diff, "--round", "1", repo="agent-skills")
    assert (
        "review-standards-1395.md" in out and "-r1" not in out and "--round" not in out
    ), out


def test_round_two_pins_the_r2_report_sidecar_and_marker(wt, diff, home):
    write_sidecar(cache_dir(home), "findings-standards-1395.jsonl", ["S1", "S2"])
    code, out, err = render(wt, diff, "--round", "2", repo="agent-skills")
    assert code == 0, err
    for name in (
        "review-standards-1395-r2.md",
        "findings-standards-1395-r2.jsonl",
        "findings-standards-1395-r2.done",
    ):
        assert out.count(name) == 1, (name, out)
    assert (
        "review-standards-1395.md" not in out
        and "findings-standards-1395.jsonl" not in out
    ), out


def test_round_two_ledger_append_line_carries_the_round(wt, diff, home):
    write_sidecar(cache_dir(home), "findings-standards-1395.jsonl", ["S1"])
    _, out, _ = render(wt, diff, "--round", "2", repo="agent-skills")
    assert "--type standards --round 2" in out, out


def test_round_two_ids_continue_from_the_first_rounds_last_id_per_series(
    wt, diff, home
):
    write_sidecar(
        cache_dir(home), "findings-standards-1395.jsonl", ["S1", "S2", "S11", "OE1"]
    )
    _, out, _ = render(wt, diff, "--round", "2", repo="agent-skills")
    section_out = section(out, "Output") or ""
    assert (
        "S12" in section_out
        and "OE2" in section_out
        and "restart" in section_out.lower()
    ), section_out


def test_round_three_continues_past_the_second_rounds_ids(wt, diff, home):
    d = cache_dir(home)
    write_sidecar(d, "findings-spec-1395.jsonl", ["P1", "P2"], "spec")
    write_sidecar(d, "findings-spec-1395-r2.jsonl", ["P3", "P7"], "spec")
    _, out, _ = render(wt, diff, "--round", "3", repo="agent-skills", axis="spec")
    assert "P8" in (section(out, "Output") or ""), out


def test_round_two_with_no_earlier_sidecar_is_refused_and_writes_nothing(
    wt, diff, home
):
    code, out, err = render_line(wt, diff, "--round", "2", repo="agent-skills")
    assert (
        code == 2
        and out == ""
        and "findings-standards-1395.jsonl cannot be read" in err
    ), (code, out, err)
    assert not (home / "skills").exists() or not list(
        (home / "skills").glob("brief-*")
    ), err


def test_first_id_states_the_number_when_the_earlier_sidecar_is_gone(wt, diff):
    _, out, _ = render(
        wt,
        diff,
        "--round",
        "2",
        "--first-id",
        "S12",
        "--first-id",
        "OE3",
        repo="agent-skills",
    )
    assert "S12" in (section(out, "Output") or "") and "OE3" in out, out


def test_the_dispatch_line_names_the_round_early_for_transcript_attribution(
    wt, diff, home
):
    write_sidecar(cache_dir(home), "findings-standards-1395.jsonl", ["S1"])
    _, line, _ = render_line(wt, diff, "--round", "2", repo="agent-skills")
    assert "round 2" in line[:120].lower() and "-r2.md" in line, line


def test_a_round_below_one_is_refused(wt, diff):
    code, _, err = render_line(wt, diff, "--round", "0", repo="agent-skills")
    assert code == 2 and "at least 1" in err, err


def test_first_id_leaving_a_series_out_is_refused_when_the_earlier_sidecar_is_gone(
    wt, diff
):
    code, out, err = render_line(
        wt, diff, "--round", "2", "--first-id", "S12", repo="agent-skills"
    )
    assert code == 2 and out == "" and "OE" in err and "--first-id" in err, (
        code,
        out,
        err,
    )


def test_an_empty_round_two_sidecar_does_not_reset_round_three_to_one(wt, diff, home):
    d = cache_dir(home)
    write_sidecar(d, "findings-spec-1395.jsonl", ["P1", "P5"], "spec")
    write_sidecar(d, "findings-spec-1395-r2.jsonl", [], "spec")
    _, out, _ = render(wt, diff, "--round", "3", repo="agent-skills", axis="spec")
    assert "P6" in (section(out, "Output") or ""), out


def test_an_earlier_sidecar_with_a_line_that_has_no_id_is_refused(wt, diff, home):
    d = cache_dir(home)
    write_sidecar(d, "findings-spec-1395.jsonl", ["P1"], "spec")
    with (d / "findings-spec-1395.jsonl").open("a") as fh:
        fh.write('{"axis": "spec", "tit\n')
    code, _out, err = render_line(
        wt, diff, "--round", "2", repo="agent-skills", axis="spec"
    )
    assert code == 2 and "no readable id" in err, (code, err)


def test_an_earlier_sidecar_without_its_marker_is_refused(wt, diff, home):
    d = cache_dir(home)
    write_sidecar(d, "findings-spec-1395.jsonl", ["P1"], "spec")
    (d / "findings-spec-1395.done").unlink()
    code, _, err = render_line(
        wt, diff, "--round", "2", repo="agent-skills", axis="spec"
    )
    assert code == 2 and "findings-spec-1395.done is missing" in err, (code, err)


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


@pytest.mark.parametrize(
    "round_flags, name",
    [
        ((), "rules-wanted-1395.jsonl"),
        (
            ("--round", "2", "--first-id", "S1", "--first-id", "OE1"),
            "rules-wanted-1395-r2.jsonl",
        ),
    ],
)
def test_the_standards_brief_names_its_own_rules_wanted_sidecar(
    wt, diff, home, round_flags, name
):
    """#2422: a file of its own, never the findings sidecar, whose every line owes a disposition."""
    code, brief, err = render(wt, diff, *round_flags)
    assert code == 0, err
    output = brief.split("## Output")[1]
    assert f"~/.cache/agent-reviews/skills/{name}" in output, output
    assert output.index(name) < output.index(".done"), "the marker is written last"
    assert "once both sidecars are complete" in output, "the marker must cover both"


@pytest.mark.parametrize("axis", ["spec", "correctness"])
def test_only_the_standards_axis_is_asked_for_rules_wanted(wt, diff, axis):
    code, brief, err = render(wt, diff, axis=axis)
    assert code == 0, err
    assert "rules-wanted" not in brief

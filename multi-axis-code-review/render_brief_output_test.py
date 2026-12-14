"""render-brief.py: where a brief is written, the line that names it, and the
sidecar names and finding ids of a later round. Seam: the CLI, as in
`render_brief_test.py`."""

import json

import pytest
from render_brief_support import render, render_line, section

pytestmark = pytest.mark.usefixtures("home")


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

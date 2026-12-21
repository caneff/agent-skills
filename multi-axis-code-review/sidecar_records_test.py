"""Tests for the sidecar records: the findings and dispositions filename
and line parsers and the cache walk that lists them."""

import json

import pytest
import sidecar_records as records


def test_parses_a_findings_sidecar_filename():
    assert records.parse_finding_sidecar_filename("findings-standards-855.jsonl") == (
        "standards",
        855,
    )
    assert records.parse_finding_sidecar_filename("findings-correctness-1.jsonl") == (
        "correctness",
        1,
    )
    assert records.parse_finding_sidecar_filename("review-standards-855.md") is None
    assert records.parse_finding_sidecar_filename("dispositions-855.jsonl") is None


def test_parses_a_dispositions_sidecar_filename():
    assert records.parse_disposition_sidecar_filename("dispositions-855.jsonl") == 855
    assert (
        records.parse_disposition_sidecar_filename("findings-standards-855.jsonl")
        is None
    )


def test_parses_a_valid_finding_line():
    f = records.parse_finding_line(
        json.dumps(
            {
                "id": "S1",
                "axis": "standards",
                "severity": "hard",
                "file": "foo.py",
                "title": "mysterious name",
            }
        )
    )
    assert f == records.Finding(
        id="S1",
        axis="standards",
        severity="hard",
        file="foo.py",
        title="mysterious name",
    )


def test_finding_line_rejects_malformed_json_without_raising():
    # a partial write costs one line, not the file — the parser must
    # return None, never raise, on a truncated or malformed line.
    assert records.parse_finding_line("{not valid json") is None


def test_finding_line_rejects_an_invalid_severity():
    bad = json.dumps(
        {
            "id": "S1",
            "axis": "standards",
            "severity": "critical",
            "file": "foo.py",
            "title": "x",
        }
    )
    assert records.parse_finding_line(bad) is None


def test_finding_line_rejects_a_missing_field():
    bad = json.dumps(
        {"id": "S1", "axis": "standards", "severity": "hard", "file": "foo.py"}
    )
    assert records.parse_finding_line(bad) is None


def test_parses_a_valid_fixed_disposition_line():
    d = records.parse_disposition_line(
        json.dumps({"id": "S1", "outcome": "fixed", "sha": "abc123"})
    )
    assert d == records.Disposition(id="S1", outcome="fixed", detail="abc123")


def test_parses_a_valid_disputed_disposition_line():
    d = records.parse_disposition_line(
        json.dumps({"id": "S2", "outcome": "disputed", "reason": "not a real issue"})
    )
    assert d == records.Disposition(
        id="S2", outcome="disputed", detail="not a real issue"
    )


def test_parses_a_valid_filed_disposition_line():
    d = records.parse_disposition_line(
        json.dumps({"id": "S3", "outcome": "filed", "ticket": 900})
    )
    assert d == records.Disposition(id="S3", outcome="filed", detail="900")


def test_parses_a_valid_handed_back_disposition_line():
    d = records.parse_disposition_line(
        json.dumps(
            {"id": "S4", "outcome": "handed-back", "command": "gh issue create ..."}
        )
    )
    assert d == records.Disposition(
        id="S4", outcome="handed-back", detail="gh issue create ..."
    )


def test_every_line_of_the_shared_sidecar_fixture_parses(shared_sidecar_fixture):
    # The fixture is the one example of every outcome the worker
    # writes; a line the tally cannot parse would be counted
    # undisposed.
    fixture = shared_sidecar_fixture
    lines = [ln for ln in fixture.read_text().splitlines() if ln.strip()]
    parsed = [records.parse_disposition_line(ln) for ln in lines]
    assert None not in parsed, [
        ln for ln, d in zip(lines, parsed, strict=True) if d is None
    ]
    assert {d.outcome for d in parsed} == {"fixed", "disputed", "moved"}


def test_parses_a_moved_disposition_line_and_refuses_one_with_no_ticket_number():
    # `moved` names the open ticket the finding was added to, an int like
    # `filed`'s.
    d = records.parse_disposition_line(
        json.dumps({"id": "C1", "outcome": "moved", "ticket": 1234})
    )
    assert d == records.Disposition(id="C1", outcome="moved", detail="1234")
    for bad in ("1234", None, [1]):
        assert (
            records.parse_disposition_line(
                json.dumps({"id": "C1", "outcome": "moved", "ticket": bad})
            )
            is None
        )


def test_parses_a_valid_leftover_disposition_line():
    d = records.parse_disposition_line(
        json.dumps(
            {
                "id": "S3",
                "outcome": "leftover",
                "file": "a.py",
                "title": "x",
                "severity": "judgement",
                "text": "rename it",
            }
        )
    )
    assert d == records.Disposition(id="S3", outcome="leftover", detail="rename it")


def test_disposition_line_rejects_a_leftover_without_text():
    bad = json.dumps(
        {
            "id": "S3",
            "outcome": "leftover",
            "file": "a.py",
            "title": "x",
            "severity": "hard",
        }
    )
    assert records.parse_disposition_line(bad) is None


def test_disposition_line_rejects_a_leftover_missing_file_title_or_severity():
    full = {
        "id": "S3",
        "outcome": "leftover",
        "file": "a.py",
        "title": "x",
        "severity": "hard",
        "text": "rename it",
    }
    for key in ("file", "title", "severity"):
        bad = {k: v for k, v in full.items() if k != key}
        assert records.parse_disposition_line(json.dumps(bad)) is None, key
        for wrong in ("", 7, None):
            assert (
                records.parse_disposition_line(json.dumps({**full, key: wrong})) is None
            ), (
                key,
                wrong,
            )


def test_disposition_line_rejects_a_list_command():
    bad = json.dumps({"id": "S4", "outcome": "handed-back", "command": []})
    assert records.parse_disposition_line(bad) is None


def test_disposition_line_rejects_a_dict_command():
    bad = json.dumps({"id": "S4", "outcome": "handed-back", "command": {}})
    assert records.parse_disposition_line(bad) is None


def test_disposition_line_rejects_a_number_command():
    bad = json.dumps({"id": "S4", "outcome": "handed-back", "command": 12345})
    assert records.parse_disposition_line(bad) is None


def test_disposition_line_rejects_a_string_ticket():
    # implement/SKILL.md writes `"ticket": <n>` unquoted; a quoted ticket
    # number is not the shape the producer writes, so it's rejected rather
    # than silently str()'d through.
    bad = json.dumps({"id": "S3", "outcome": "filed", "ticket": "900"})
    assert records.parse_disposition_line(bad) is None


def test_disposition_line_rejects_missing_detail_field():
    # outcome says "fixed" but the sha the outcome requires is absent
    bad = json.dumps({"id": "S1", "outcome": "fixed"})
    assert records.parse_disposition_line(bad) is None


def test_disposition_line_rejects_malformed_json_without_raising():
    assert records.parse_disposition_line("{not valid json") is None


def test_find_sidecar_files_lists_one_level_and_skips_scratch_and_strays(tmp_path):
    for rel in (
        "skills/findings-spec-1.jsonl",
        "skills/dispositions-1.jsonl",
        "skills/review-spec-1.md",
        "scratch-x/findings-spec-2.jsonl",
        "skills/deep/findings-spec-3.jsonl",
        "findings-spec-4.jsonl",
    ):
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("")
    assert sorted(records.find_sidecar_files(tmp_path)) == [
        ("skills", "dispositions-1.jsonl"),
        ("skills", "findings-spec-1.jsonl"),
    ]


def test_find_sidecar_files_refuses_a_missing_cache(tmp_path):
    with pytest.raises(FileNotFoundError):
        records.find_sidecar_files(tmp_path / "absent")

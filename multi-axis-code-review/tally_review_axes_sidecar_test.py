"""Tests for the review-axis tally script's sidecar half: finding the
findings-*/dispositions-*.jsonl files and rolling them into the per-axis
table. The report-inventory half is tally_review_axes_test.py."""

import json

import pytest
import tally_review_axes as t


def test_tally_sidecars_counts_the_shared_fixture_with_no_undisposed(
    tmp_path, shared_sidecar_fixture
):
    fixture = shared_sidecar_fixture
    ids = [
        json.loads(ln)["id"] for ln in fixture.read_text().splitlines() if ln.strip()
    ]
    root = tmp_path
    (root / "skills").mkdir()
    (root / "skills" / "findings-standards-855.jsonl").write_text(
        "\n".join(
            json.dumps(
                {
                    "id": i,
                    "axis": "standards",
                    "severity": "hard",
                    "file": "a.py",
                    "title": "x",
                }
            )
            for i in ids
        )
    )
    (root / "skills" / "dispositions-855.jsonl").write_text(fixture.read_text())
    row = t.tally_sidecars(root)["skills/standards"]
    assert row["undisposed"] == 0 and row["moved"] == 1 and row["raised"] == len(ids)


def test_tally_sidecars_rejects_a_malformed_handed_back_command_as_undisposed(tmp_path):
    # A list/dict/number `command` must be rejected as an unparseable
    # line, which rolls the finding up as undisposed, not tallied as
    # handed-back via str(detail).
    root = tmp_path
    (root / "skills").mkdir()
    (root / "skills" / "findings-standards-1.jsonl").write_text(
        json.dumps(
            {
                "id": "S1",
                "axis": "standards",
                "severity": "hard",
                "file": "a.py",
                "title": "x",
            }
        )
    )
    (root / "skills" / "dispositions-1.jsonl").write_text(
        json.dumps({"id": "S1", "outcome": "handed-back", "command": []})
    )
    table = t.tally_sidecars(root)
    assert table["skills/standards"]["undisposed"] == 1
    assert table["skills/standards"]["handed-back"] == 0


def test_find_sidecar_files_finds_both_kinds_and_skips_scratch(tmp_path):
    root = tmp_path
    (root / "skills").mkdir()
    (root / "skills" / "findings-standards-1.jsonl").write_text("")
    (root / "skills" / "dispositions-1.jsonl").write_text("")
    (root / "skills" / "review-standards-1.md").write_text("x")
    (root / "scratch-1").mkdir()
    (root / "scratch-1" / "findings-standards-2.jsonl").write_text("")
    found = t.find_sidecar_files(root)
    assert set(found) == {
        ("skills", "findings-standards-1.jsonl"),
        ("skills", "dispositions-1.jsonl"),
    }


def test_tally_sidecars_rolls_findings_and_dispositions_into_a_table(tmp_path):
    root = tmp_path
    (root / "skills").mkdir()
    (root / "skills" / "findings-standards-855.jsonl").write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "id": "S1",
                        "axis": "standards",
                        "severity": "hard",
                        "file": "a.py",
                        "title": "x",
                    }
                ),
                json.dumps(
                    {
                        "id": "S2",
                        "axis": "standards",
                        "severity": "judgement",
                        "file": "b.py",
                        "title": "y",
                    }
                ),
                json.dumps(
                    {
                        "id": "S3",
                        "axis": "standards",
                        "severity": "judgement",
                        "file": "c.py",
                        "title": "z",
                    }
                ),
            ]
        )
    )
    (root / "skills" / "dispositions-855.jsonl").write_text(
        "\n".join(
            [
                json.dumps({"id": "S1", "outcome": "fixed", "sha": "abc123"}),
                json.dumps({"id": "S2", "outcome": "disputed", "reason": "no"}),
            ]
        )
    )
    table = t.tally_sidecars(root)
    assert table["skills/standards"] == {
        "raised": 3,
        "fixed": 1,
        "disputed": 1,
        "moved": 0,
        "filed": 0,
        "undisposed": 1,
        "handed-back": 0,
        "leftover": 0,
    }


def test_tally_sidecars_rolls_a_handed_back_disposition_into_the_table(tmp_path):
    # A fourth outcome (handed-back) must not KeyError the seeded
    # counts dict, and must not roll up as undisposed.
    root = tmp_path
    (root / "skills").mkdir()
    (root / "skills" / "findings-standards-855.jsonl").write_text(
        json.dumps(
            {
                "id": "S1",
                "axis": "standards",
                "severity": "hard",
                "file": "a.py",
                "title": "x",
            }
        )
    )
    (root / "skills" / "dispositions-855.jsonl").write_text(
        json.dumps(
            {"id": "S1", "outcome": "handed-back", "command": "gh issue create ..."}
        )
    )
    table = t.tally_sidecars(root)
    assert table["skills/standards"] == {
        "raised": 1,
        "fixed": 0,
        "disputed": 0,
        "moved": 0,
        "filed": 0,
        "undisposed": 0,
        "handed-back": 1,
        "leftover": 0,
    }


def test_tally_sidecars_keys_a_disposition_to_its_own_repo_and_issue(tmp_path):
    # a disposition in one repo/issue must never resolve a same-id finding
    # filed under a different repo or issue; repo and issue are checked
    # independently.
    root = tmp_path
    (root / "skills").mkdir()
    (root / "other").mkdir()
    (root / "skills" / "findings-standards-1.jsonl").write_text(
        json.dumps(
            {
                "id": "S1",
                "axis": "standards",
                "severity": "hard",
                "file": "a.py",
                "title": "x",
            }
        )
    )
    (root / "other" / "dispositions-1.jsonl").write_text(
        json.dumps({"id": "S1", "outcome": "fixed", "sha": "abc"})
    )
    # same repo as the finding, but a different issue: must not resolve either.
    (root / "skills" / "dispositions-2.jsonl").write_text(
        json.dumps({"id": "S1", "outcome": "fixed", "sha": "abc"})
    )
    table = t.tally_sidecars(root)
    assert table["skills/standards"]["undisposed"] == 1
    assert table["skills/standards"]["fixed"] == 0


def test_tally_sidecars_survives_one_malformed_line_in_a_real_file(tmp_path):
    # The file-level guarantee ("a partial write costs one line, not the
    # file") needs a witness through tally_sidecars itself, not only
    # through the line-parser functions.
    root = tmp_path
    (root / "skills").mkdir()
    (root / "skills" / "findings-standards-1.jsonl").write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "id": "S1",
                        "axis": "standards",
                        "severity": "hard",
                        "file": "a.py",
                        "title": "x",
                    }
                ),
                "{not valid json, a truncated write",
                json.dumps(
                    {
                        "id": "S2",
                        "axis": "standards",
                        "severity": "judgement",
                        "file": "b.py",
                        "title": "y",
                    }
                ),
            ]
        )
    )
    table = t.tally_sidecars(root)
    assert table["skills/standards"]["raised"] == 2


def test_tally_sidecars_skips_one_undecodable_file_without_losing_the_rest(tmp_path):
    # A sidecar truncated mid multibyte character raises
    # UnicodeDecodeError out of read_text(); that must cost this one
    # file, not the entire tally and every other repo/axis's numbers.
    root = tmp_path
    (root / "skills").mkdir()
    (root / "skills" / "findings-standards-1.jsonl").write_bytes(
        b"\xff\xfe" + b"garbage"
    )
    (root / "skills" / "findings-correctness-2.jsonl").write_text(
        json.dumps(
            {
                "id": "C1",
                "axis": "correctness",
                "severity": "hard",
                "file": "a.py",
                "title": "x",
            }
        )
    )
    table = t.tally_sidecars(root)
    assert table["skills/correctness"]["raised"] == 1
    assert "skills/standards" not in table


def test_tally_sidecars_raises_on_a_duplicate_finding_id_in_one_file(tmp_path):
    # Two lines sharing an id in the same findings-*.jsonl file must not
    # silently collapse to one, which would undercount `raised` with no
    # signal that anything was lost.
    root = tmp_path
    (root / "skills").mkdir()
    (root / "skills" / "findings-standards-1.jsonl").write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "id": "S1",
                        "axis": "standards",
                        "severity": "hard",
                        "file": "a.py",
                        "title": "x",
                    }
                ),
                json.dumps(
                    {
                        "id": "S1",
                        "axis": "standards",
                        "severity": "judgement",
                        "file": "b.py",
                        "title": "y",
                    }
                ),
            ]
        )
    )
    with pytest.raises(ValueError) as e:
        t.tally_sidecars(root)
    assert "S1" in str(e.value)


def test_tally_sidecars_raises_on_a_duplicate_id_across_the_repo_alias_fold(tmp_path):
    # The same collision, reached via fold_repo — `agent-skills` and
    # `skills` fold to one repo name, so a same-id finding for the same
    # issue under both directory names must not silently erase one.
    root = tmp_path
    (root / "skills").mkdir()
    (root / "agent-skills").mkdir()
    (root / "skills" / "findings-standards-1.jsonl").write_text(
        json.dumps(
            {
                "id": "S1",
                "axis": "standards",
                "severity": "hard",
                "file": "a.py",
                "title": "x",
            }
        )
    )
    (root / "agent-skills" / "findings-standards-1.jsonl").write_text(
        json.dumps(
            {
                "id": "S1",
                "axis": "standards",
                "severity": "hard",
                "file": "a.py",
                "title": "x",
            }
        )
    )
    with pytest.raises(ValueError) as e:
        t.tally_sidecars(root)
    assert "S1" in str(e.value)


def test_tally_sidecars_uses_the_filename_axis_over_a_mismatched_line_axis(tmp_path):
    # round-1 standards S2 / spec axis: parse_finding_sidecar_filename's
    # axis was discarded in favor of each line's own `axis` field, so a
    # line with a wrong `axis` value silently tallied under the wrong
    # axis. The filename — which axis wrote this file — is authoritative.
    root = tmp_path
    (root / "skills").mkdir()
    (root / "skills" / "findings-standards-1.jsonl").write_text(
        json.dumps(
            {
                "id": "S1",
                "axis": "spec",
                "severity": "hard",
                "file": "a.py",
                "title": "x",
            }
        )
    )
    table = t.tally_sidecars(root)
    assert table["skills/standards"]["raised"] == 1
    assert "skills/spec" not in table


def test_tally_sidecars_warns_on_an_orphan_disposition(tmp_path, capsys):
    # A disposition whose id matches no finding must not vanish with no
    # signal — the table would just show undisposed counts that don't
    # add up to what the prose says was dispositioned.
    root = tmp_path
    (root / "skills").mkdir()
    (root / "skills" / "findings-standards-1.jsonl").write_text(
        json.dumps(
            {
                "id": "S1",
                "axis": "standards",
                "severity": "hard",
                "file": "a.py",
                "title": "x",
            }
        )
    )
    (root / "skills" / "dispositions-1.jsonl").write_text(
        json.dumps({"id": "S9", "outcome": "fixed", "sha": "abc"})
    )
    t.tally_sidecars(root)
    err = capsys.readouterr().err
    assert "S9" in err
    assert "orphan" in err


def test_tally_sidecars_does_not_warn_on_a_worker_written_sweep_leftover(
    tmp_path, capsys
):
    # A sweep item's leftover line is keyed `<file> <id>` and no
    # reviewer raised it, so it is not an orphan.
    root = tmp_path
    (root / "skills").mkdir()
    (root / "skills" / "findings-standards-1.jsonl").write_text("")
    (root / "skills" / "dispositions-1.jsonl").write_text(
        json.dumps(
            {
                "id": "a/one.md P9",
                "outcome": "leftover",
                "file": "a/one.md",
                "title": "t",
                "severity": "hard",
                "text": "x",
            }
        )
    )
    t.tally_sidecars(root)
    err = capsys.readouterr().err
    assert "orphan" not in err, err


def test_tally_sidecars_counts_an_over_engineering_cut_as_a_standards_finding(tmp_path):
    # An OE-id finding and its leftover disposition tally exactly like
    # an S-id one — nothing about the join keys on the id's prefix.
    # (This is also the parse_finding_line witness for an OE id: the tally
    # only reaches "raised": 1 if the line parses.)
    root = tmp_path
    (root / "skills").mkdir()
    (root / "skills" / "findings-standards-1021.jsonl").write_text(
        json.dumps(
            {
                "id": "OE1",
                "axis": "standards",
                "severity": "judgement",
                "file": "a.py",
                "title": "yagni: one-caller layer",
            }
        )
    )
    (root / "skills" / "dispositions-1021.jsonl").write_text(
        json.dumps(
            {
                "id": "OE1",
                "outcome": "leftover",
                "file": "a.py",
                "title": "yagni: one-caller layer",
                "severity": "judgement",
                "text": "inline it until a second caller exists",
            }
        )
    )
    row = t.tally_sidecars(root)["skills/standards"]
    assert row == {
        "raised": 1,
        "undisposed": 0,
        "fixed": 0,
        "disputed": 0,
        "moved": 0,
        "filed": 0,
        "handed-back": 0,
        "leftover": 1,
    }


def test_tally_sidecars_counts_a_fixed_and_a_disputed_oe_id(tmp_path):
    # All three outcomes ("fixed, disputed or leftover") are covered,
    # not only leftover — the join is the same dict lookup regardless
    # of outcome, but each is its own line here.
    root = tmp_path
    (root / "skills").mkdir()
    (root / "skills" / "findings-standards-1021.jsonl").write_text(
        "\n".join(
            (
                json.dumps(
                    {
                        "id": "OE1",
                        "axis": "standards",
                        "severity": "judgement",
                        "file": "a.py",
                        "title": "yagni: one-caller layer",
                    }
                ),
                json.dumps(
                    {
                        "id": "OE2",
                        "axis": "standards",
                        "severity": "judgement",
                        "file": "b.py",
                        "title": "delete: dead branch",
                    }
                ),
            )
        )
    )
    (root / "skills" / "dispositions-1021.jsonl").write_text(
        "\n".join(
            (
                json.dumps({"id": "OE1", "outcome": "fixed", "sha": "abc1234"}),
                json.dumps(
                    {
                        "id": "OE2",
                        "outcome": "disputed",
                        "reason": "a documented standard endorses it",
                    }
                ),
            )
        )
    )
    row = t.tally_sidecars(root)["skills/standards"]
    assert row == {
        "raised": 2,
        "undisposed": 0,
        "fixed": 1,
        "disputed": 1,
        "moved": 0,
        "filed": 0,
        "handed-back": 0,
        "leftover": 0,
    }

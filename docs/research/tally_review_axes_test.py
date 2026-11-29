"""Tests for the review-axis tally script. Seams: filename parsing,
repo/round-kind folding, the round-1<->verify<->PR join (including the
issue<->PR matcher), and the mechanical guards (missing cache dir,
malformed override file, round-1 axis conflicts) — the scaffolding
around the LLM classification pass, plain test_* functions under
pytest, with `tmp_path` for the cache trees."""

import json
from pathlib import Path

import pytest
import tally_review_axes as t

SHARED_SIDECAR_FIXTURE = (
    Path(__file__).resolve().parents[2]
    / "implement"
    / "fixtures"
    / "dispositions-sidecar.jsonl"
)


def test_parses_plain_round1_report():
    r = t.parse_report_filename("review-standards-790.md")
    assert r.kind == "round1"
    assert r.axes == ("standards",)
    assert r.issue == 790


def test_parses_combined_verify_report():
    r = t.parse_report_filename("review-verify-736.md")
    assert r.kind == "verify"
    assert r.axes == ("standards", "spec", "correctness")
    assert r.issue == 736


def test_verification_is_the_same_kind_as_verify():
    r = t.parse_report_filename("review-verification-817.md")
    assert r.kind == "verify"
    assert r.axes == ("standards", "spec", "correctness")
    assert r.issue == 817


def test_parses_axis_specific_verify_report():
    # There is exactly one regex path for a `-verify.md` filename
    # (_AXIS_VERIFY_RE); a single axis is just the n=1 case of its
    # `axis(-axis)*` group. With one implementation, this test is a real
    # witness of it: no second regex can sit ahead and keep it green.
    r = t.parse_report_filename("review-correctness-368-verify.md")
    assert r.kind == "verify"
    assert r.axes == ("correctness",)
    assert r.issue == 368


def test_parses_the_790_standards_spec_verify_anomaly():
    r = t.parse_report_filename("review-standards-spec-790-verify.md")
    assert r.kind == "verify"
    assert r.axes == ("standards", "spec")
    assert r.issue == 790


def test_rejects_an_unparseable_filename():
    assert t.parse_report_filename("mutate.py") is None
    assert t.parse_report_filename("diff-425.patch") is None
    assert t.parse_report_filename("verify-790-dispositions.md") is None


def test_folds_agent_skills_and_skills_into_one_repo():
    assert t.fold_repo("skills") == "skills"
    assert t.fold_repo("agent-skills") == "skills"
    assert (
        t.fold_repo("sudokumaker-custom-constraints")
        == "sudokumaker-custom-constraints"
    )
    assert t.fold_repo("twitch-rules-scroller") == "twitch-rules-scroller"


def test_join_groups_round1_and_verify_reports_by_issue():
    reports = [
        ("skills", "review-standards-736.md"),
        ("skills", "review-spec-736.md"),
        ("skills", "review-correctness-736.md"),
        ("skills", "review-verify-736.md"),
        ("agent-skills", "review-standards-761.md"),
    ]
    index = t.build_issue_index(reports)
    assert set(index.keys()) == {("skills", 736), ("skills", 761)}
    entry = index[("skills", 736)]
    assert sorted(entry["round1"].keys()) == ["correctness", "spec", "standards"]
    assert len(entry["verify"]) == 1


def test_join_raises_on_a_round1_axis_conflict():
    # If `agent-skills` and `skills` (folded to the same repo) ever
    # produced a same-named axis report for the same issue, the
    # silently overwriting one with the other would lose data; that must
    # fail loudly instead.
    reports = [
        ("skills", "review-standards-736.md"),
        ("agent-skills", "review-standards-736.md"),
    ]
    with pytest.raises(ValueError) as e:
        t.build_issue_index(reports)
    assert "736" in str(e.value)
    assert "standards" in str(e.value)


def test_normalize_issue_to_pr_converts_string_keys_to_int():
    # json.loads always hands back string keys; production data is never
    # int-keyed. This is the one real path attach_prs should walk.
    raw = {"skills": {"736": [769], "761": [800]}}
    norm = t.normalize_issue_to_pr(raw)
    assert norm == {"skills": {736: [769], 761: [800]}}


def test_join_attaches_matched_pr_number():
    reports = [("skills", "review-standards-736.md")]
    index = t.build_issue_index(reports)
    issue_to_pr = t.normalize_issue_to_pr({"skills": {"736": [769]}})
    t.attach_prs(index, issue_to_pr)
    assert index[("skills", 736)]["pr"] == 769


def test_join_leaves_pr_none_when_unmatched():
    reports = [("twitch-rules-scroller", "review-standards-274.md")]
    index = t.build_issue_index(reports)
    t.attach_prs(index, t.normalize_issue_to_pr({"twitch-rules-scroller": {}}))
    assert index[("twitch-rules-scroller", 274)]["pr"] is None


def test_match_issue_to_prs_uses_a_closes_keyword():
    prs = [
        {
            "number": 769,
            "title": "x",
            "body": "Closes #736\n\nstuff",
            "headRefName": "fix-cleanup",
        }
    ]
    matched = t.match_issue_to_prs(prs, {736})
    assert matched == {736: [769]}


def test_match_issue_to_prs_falls_back_to_branch_name():
    # round-1 review P1: gh's closingIssuesReferences came back empty for
    # nearly every PR in this dataset even when the body said "Closes #N",
    # so the real matcher has to fall back to the implement-<n>/issue-<n>
    # branch-name convention this lane uses.
    prs = [
        {
            "number": 795,
            "title": "no numeral here",
            "body": "no keyword either",
            "headRefName": "implement-790",
        }
    ]
    matched = t.match_issue_to_prs(prs, {790})
    assert matched == {790: [795]}


def test_match_issue_to_prs_ignores_unrelated_prs():
    prs = [
        {"number": 1, "title": "unrelated", "body": "", "headRefName": "implement-999"}
    ]
    matched = t.match_issue_to_prs(prs, {736})
    assert matched == {}


def test_find_report_files_skips_any_scratch_prefixed_dir(tmp_path):
    # round-1 review C5: the old filter checked for an exact "scratch"
    # path component, so a real dir like "scratch-421" (which exists in
    # the live cache) would NOT be skipped the moment it held a
    # review-*.md file. Use a "scratch-421"-shaped dir here to pin the fix.
    root = tmp_path
    (root / "skills").mkdir()
    (root / "skills" / "review-standards-1.md").write_text("x")
    (root / "scratch-421").mkdir()
    (root / "scratch-421" / "review-standards-2.md").write_text("x")
    found = t.find_report_files(root)
    assert found == [("skills", "review-standards-1.md")]


def test_find_report_files_uses_the_relative_path_not_the_basename(tmp_path):
    # Same-named dirs at different depths must not silently merge into
    # one repo bucket.
    root = tmp_path
    (root / "skills").mkdir()
    (root / "skills" / "review-standards-1.md").write_text("x")
    nested = root / "nested" / "skills"
    nested.mkdir(parents=True)
    (nested / "review-standards-2.md").write_text("x")
    found = t.find_report_files(root)
    # the nested "skills" dir is not a real repo bucket under our
    # cache layout (one level deep only) — it must not be silently
    # folded into the top-level "skills" bucket.
    assert ("skills", "review-standards-1.md") in found
    assert ("skills", "review-standards-2.md") not in found


def test_find_report_files_raises_a_clear_error_on_a_missing_cache_dir(tmp_path):
    # A missing cache dir must not silently print "0 files" and exit 0.
    missing = tmp_path / "does-not-exist"
    with pytest.raises(FileNotFoundError) as e:
        t.find_report_files(missing)
    assert str(missing) in str(e.value)


def test_load_issue_to_pr_override_raises_a_clear_error_on_malformed_json(tmp_path):
    # Malformed --issue-to-pr JSON must not raise a bare traceback.
    bad = tmp_path / "bad.json"
    bad.write_text("{not valid json")
    with pytest.raises(ValueError) as e:
        t.load_issue_to_pr_override(bad)
    assert "bad.json" in str(e.value)


def test_parses_a_findings_sidecar_filename():
    assert t.parse_finding_sidecar_filename("findings-standards-855.jsonl") == (
        "standards",
        855,
    )
    assert t.parse_finding_sidecar_filename("findings-correctness-1.jsonl") == (
        "correctness",
        1,
    )
    assert t.parse_finding_sidecar_filename("review-standards-855.md") is None
    assert t.parse_finding_sidecar_filename("dispositions-855.jsonl") is None


def test_parses_a_dispositions_sidecar_filename():
    assert t.parse_disposition_sidecar_filename("dispositions-855.jsonl") == 855
    assert t.parse_disposition_sidecar_filename("findings-standards-855.jsonl") is None


def test_parses_a_valid_finding_line():
    f = t.parse_finding_line(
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
    assert f == t.Finding(
        id="S1",
        axis="standards",
        severity="hard",
        file="foo.py",
        title="mysterious name",
    )


def test_finding_line_rejects_malformed_json_without_raising():
    # a partial write costs one line, not the file — the parser must
    # return None, never raise, on a truncated or malformed line.
    assert t.parse_finding_line("{not valid json") is None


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
    assert t.parse_finding_line(bad) is None


def test_finding_line_rejects_a_missing_field():
    bad = json.dumps(
        {"id": "S1", "axis": "standards", "severity": "hard", "file": "foo.py"}
    )
    assert t.parse_finding_line(bad) is None


def test_parses_a_valid_fixed_disposition_line():
    d = t.parse_disposition_line(
        json.dumps({"id": "S1", "outcome": "fixed", "sha": "abc123"})
    )
    assert d == t.Disposition(id="S1", outcome="fixed", detail="abc123")


def test_parses_a_valid_disputed_disposition_line():
    d = t.parse_disposition_line(
        json.dumps({"id": "S2", "outcome": "disputed", "reason": "not a real issue"})
    )
    assert d == t.Disposition(id="S2", outcome="disputed", detail="not a real issue")


def test_parses_a_valid_filed_disposition_line():
    d = t.parse_disposition_line(
        json.dumps({"id": "S3", "outcome": "filed", "ticket": 900})
    )
    assert d == t.Disposition(id="S3", outcome="filed", detail="900")


def test_parses_a_valid_handed_back_disposition_line():
    d = t.parse_disposition_line(
        json.dumps(
            {"id": "S4", "outcome": "handed-back", "command": "gh issue create ..."}
        )
    )
    assert d == t.Disposition(
        id="S4", outcome="handed-back", detail="gh issue create ..."
    )


def test_every_line_of_the_shared_sidecar_fixture_parses():
    # The fixture is the one example of every outcome the worker
    # writes; a line the tally cannot parse would be counted
    # undisposed.
    fixture = SHARED_SIDECAR_FIXTURE
    lines = [ln for ln in fixture.read_text().splitlines() if ln.strip()]
    parsed = [t.parse_disposition_line(ln) for ln in lines]
    assert None not in parsed, [
        ln for ln, d in zip(lines, parsed, strict=True) if d is None
    ]
    assert {d.outcome for d in parsed} == {"fixed", "disputed", "moved"}


def test_parses_a_moved_disposition_line_and_refuses_one_with_no_ticket_number():
    # `moved` names the open ticket the finding was added to, an int like
    # `filed`'s.
    d = t.parse_disposition_line(
        json.dumps({"id": "C1", "outcome": "moved", "ticket": 1234})
    )
    assert d == t.Disposition(id="C1", outcome="moved", detail="1234")
    for bad in ("1234", None, [1]):
        assert (
            t.parse_disposition_line(
                json.dumps({"id": "C1", "outcome": "moved", "ticket": bad})
            )
            is None
        )


def test_parses_a_valid_leftover_disposition_line():
    d = t.parse_disposition_line(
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
    assert d == t.Disposition(id="S3", outcome="leftover", detail="rename it")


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
    assert t.parse_disposition_line(bad) is None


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
        assert t.parse_disposition_line(json.dumps(bad)) is None, key
        for wrong in ("", 7, None):
            assert t.parse_disposition_line(json.dumps({**full, key: wrong})) is None, (
                key,
                wrong,
            )


def test_tally_sidecars_counts_the_shared_fixture_with_no_undisposed(tmp_path):
    fixture = SHARED_SIDECAR_FIXTURE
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


def test_disposition_line_rejects_a_list_command():
    bad = json.dumps({"id": "S4", "outcome": "handed-back", "command": []})
    assert t.parse_disposition_line(bad) is None


def test_disposition_line_rejects_a_dict_command():
    bad = json.dumps({"id": "S4", "outcome": "handed-back", "command": {}})
    assert t.parse_disposition_line(bad) is None


def test_disposition_line_rejects_a_number_command():
    bad = json.dumps({"id": "S4", "outcome": "handed-back", "command": 12345})
    assert t.parse_disposition_line(bad) is None


def test_disposition_line_rejects_a_string_ticket():
    # implement/SKILL.md writes `"ticket": <n>` unquoted; a quoted ticket
    # number is not the shape the producer writes, so it's rejected rather
    # than silently str()'d through.
    bad = json.dumps({"id": "S3", "outcome": "filed", "ticket": "900"})
    assert t.parse_disposition_line(bad) is None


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


def test_disposition_line_rejects_missing_detail_field():
    # outcome says "fixed" but the sha the outcome requires is absent
    bad = json.dumps({"id": "S1", "outcome": "fixed"})
    assert t.parse_disposition_line(bad) is None


def test_disposition_line_rejects_malformed_json_without_raising():
    assert t.parse_disposition_line("{not valid json") is None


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


def test_build_issue_to_pr_live_asks_gh_once_per_known_repo_and_skips_an_unmapped_one(
    monkeypatch,
):
    asked = []

    def fake_fetch(gh_repo):
        asked.append(gh_repo)
        return [{"number": 7, "body": "Closes #5", "title": "t", "headRefName": "x"}]

    monkeypatch.setattr(t, "fetch_merged_prs", fake_fetch)
    monkeypatch.setattr(t, "GH_REPO_FOR", {"skills": "o/skills"})
    index = {("skills", 5): {}, ("skills", 6): {}, ("unmapped", 1): {}}
    assert t.build_issue_to_pr_live(index) == {"skills": {5: [7]}, "unmapped": {}}
    assert asked == ["o/skills"]


def test_main_sidecars_prints_the_table_and_a_missing_cache_exits_1(
    monkeypatch, capsys
):
    monkeypatch.setattr(t.sys, "argv", ["tally", "--sidecars"])

    def missing():
        raise FileNotFoundError("reviews cache not found: /x")

    monkeypatch.setattr(t, "tally_sidecars", missing)
    with pytest.raises(SystemExit) as exc:
        t.main()
    assert exc.value.code == 1
    assert "reviews cache not found: /x" in capsys.readouterr().err
    monkeypatch.setattr(
        t, "tally_sidecars", lambda: {"skills/standards": {"raised": 1}}
    )
    t.main()
    assert json.loads(capsys.readouterr().out) == {"skills/standards": {"raised": 1}}


def test_main_joins_reports_to_the_issue_to_pr_override_and_prints_the_index(
    tmp_path, monkeypatch, capsys
):
    root = tmp_path / "cache"
    (root / "skills").mkdir(parents=True)
    (root / "skills" / "review-standards-42.md").write_text("x")
    override = tmp_path / "map.json"
    override.write_text(json.dumps({"skills": {"42": [99]}}))
    monkeypatch.setattr(
        t, "find_report_files", lambda: t._walk_cache_layout(root, ("*.md",))
    )
    monkeypatch.setattr(t.sys, "argv", ["tally", "--issue-to-pr", str(override)])
    t.main()
    printed = json.loads(capsys.readouterr().out)
    assert [e["pr"] for e in printed.values()] == [99]

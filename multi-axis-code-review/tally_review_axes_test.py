"""Tests for the review-axis tally script. Seams: filename parsing,
repo/round-kind folding, the round-1<->verify<->PR join (including the
issue<->PR matcher), and the mechanical guards (missing cache dir,
malformed override file, round-1 axis conflicts) — the scaffolding
around the LLM classification pass, plain test_* functions under
pytest, with `tmp_path` for the cache trees. The `--sidecars` tally is
tally_review_axes_sidecar_test.py."""

import json

import pytest
import tally_review_axes as t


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

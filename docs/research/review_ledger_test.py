"""Tests for review_ledger.py's harvest subcommand. Every test runs a subcommand's command line on a fixture tree
and reads what comes out: ledger rows, the review file, or the report. Nothing here calls the module's functions,
and every run points HOME at a temp dir so no default path can reach the real ~/.cache."""

import json

import pytest
from review_ledger_support import build_cache, section
from review_ledger_transcript_support import finding, write_jsonl


def finding_of(env, row_id, fid):
    return next(f for f in env.rows()[row_id]["findings"] if f["id"] == fid)


class TestHarvest:
    @pytest.fixture
    def env(self, env):
        env.cache = env.tmp / "cache"
        build_cache(env.cache)
        env.harvest(env.cache)
        return env

    def outcomes(self, env, row_id):
        return {
            f["id"]: (f["outcome"], f["severity"])
            for f in env.rows()[row_id]["findings"]
        }

    def test_one_row_per_axis_run_plus_oe_split(self, env):
        assert sorted(env.rows()) == [
            "skills/100/correctness/1/findings-correctness-100",
            "skills/100/over-engineering/1/findings-standards-100",
            "skills/100/spec/1/findings-spec-100",
            "skills/100/standards/1/findings-standards-100",
            "skills/101/standards/1/findings-standards-101",
            "skills/102/verification/1/findings-verify-102",
            "skills/103/spec/1/findings-spec-103",
            "skills/104/over-engineering/1/findings-standards-104",
            "skills/104/standards/1/findings-standards-104",
            "skills/105/spec/1/findings-spec-105",
            "skills/105/standards/1/findings-standards-105",
            "skills/106/over-engineering/2/findings-standards-106-r2",
            "skills/106/standards/2/findings-standards-106-r2",
            "skills/107/spec/1/findings-spec-107-108",
            "skills/110/correctness/1/findings-correctness-110",
            "skills/111/spec/1/findings-spec-111",
            "skills/112/spec/2/findings-spec-112",
        ]

    def test_oe_finding_leaves_the_standards_row(self, env):
        assert self.outcomes(env, "skills/100/standards/1/findings-standards-100") == {
            "S1": ("fixed", "hard"),
            "S2": ("fixed", "judgement"),
        }
        assert self.outcomes(
            env, "skills/100/over-engineering/1/findings-standards-100"
        ) == {"OE1": ("leftover", "judgement")}

    def test_severity_joined_from_findings_not_from_dispositions(self, env):
        # OE1's disposition says "judgement, PLAUSIBLE"; the findings sidecar says judgement.
        assert self.outcomes(env, "skills/100/spec/1/findings-spec-100")["P1"] == (
            "fixed",
            "hard",
        )
        assert (
            self.outcomes(env, "skills/100/over-engineering/1/findings-standards-100")[
                "OE1"
            ][1]
            == "judgement"
        )

    def test_drifted_labels_map_to_canonical(self, env):
        assert (
            self.outcomes(env, "skills/100/spec/1/findings-spec-100")["P2"][0]
            == "disputed"
        )
        assert (
            self.outcomes(env, "skills/100/correctness/1/findings-correctness-100")[
                "C2"
            ][0]
            == "leftover"
        )
        assert (
            self.outcomes(env, "skills/103/spec/1/findings-spec-103")["P1"][0]
            == "fixed"
        )
        assert finding_of(env, "skills/100/standards/1/findings-standards-100", "S2")[
            "partial"
        ]
        assert not finding_of(env, "skills/100/spec/1/findings-spec-100", "P1")[
            "partial"
        ]

    def test_a_row_lists_each_label_mapping_it_applied_as_from_and_to(self, env):
        assert env.rows()["skills/100/standards/1/findings-standards-100"]["status"][
            "mappings"
        ] == [{"from": "partial", "to": "fixed+partial"}]

    def test_an_unknown_outcome_is_never_a_partial_fix(self, env):
        rows = env.rows()["skills/100/correctness/1/findings-correctness-100"][
            "findings"
        ]
        unknown = [f for f in rows if f["outcome"] == "unknown"]
        assert unknown
        for f in unknown:
            assert not f["partial"], f["id"]

    def test_not_fixed_is_read_from_its_own_words(self, env):
        rows = env.rows()["skills/100/correctness/1/findings-correctness-100"][
            "findings"
        ]
        by_id = {f["id"]: f["outcome"] for f in rows}
        assert (
            by_id["C3"] == "leftover"
        )  # a reason saying the fix did not land is not a dispute
        assert by_id["C2"] == "leftover"

    @pytest.mark.parametrize("fid", ["C1", "C4", "C5", "C6", "C7", "C8"])
    def test_every_unmapped_or_malformed_outcome_is_unknown(self, env, fid):
        rows = env.rows()["skills/100/correctness/1/findings-correctness-100"][
            "findings"
        ]
        by_id = {f["id"]: f["outcome"] for f in rows}
        assert by_id[fid] == "unknown", fid

    def test_round_comes_from_the_id_prefix_and_oe_keeps_its_round(self, env):
        rows = env.rows()
        assert rows["skills/106/standards/2/findings-standards-106-r2"]["round"] == 2
        oe = rows["skills/106/over-engineering/2/findings-standards-106-r2"]
        assert [f["id"] for f in oe["findings"]] == ["r2-OE1"]

    def test_multi_ticket_clump_rows_carry_every_ticket_and_join_their_dispositions(
        self, env
    ):
        row = env.rows()["skills/107/spec/1/findings-spec-107-108"]
        assert row["tickets"] == [107, 108]
        assert row["findings"][0]["outcome"] == "fixed"

    def test_off_pattern_sidecars_are_listed_not_dropped(self, env):
        text = section(env.review.read_text(), "Sidecars not harvested")
        assert "findings-spec2-109.jsonl" in text
        assert "dispositions-109-v2.jsonl" in text
        assert not any("/109/" in rid for rid in env.rows())

    def test_empty_or_truncated_sidecar_is_unknown_findings_not_a_clean_review(
        self, env
    ):
        empty = env.rows()["skills/110/correctness/1/findings-correctness-110"]
        assert empty["status"]["fields"]["findings"]["status"] == "unknown"
        half = env.rows()["skills/111/spec/1/findings-spec-111"]
        assert half["status"]["fields"]["findings"]["status"] == "unknown"
        assert [f["id"] for f in half["findings"]] == ["P1"]
        assert (
            "findings-spec-111.jsonl: 1 unreadable line"
            in env.review.read_text().split("## Skipped lines")[1]
        )
        clean = env.rows()["skills/100/spec/1/findings-spec-100"]
        assert clean["status"]["fields"]["findings"]["status"] == "known"

    def test_verify_axis_becomes_verification(self, env):
        row = env.rows()["skills/102/verification/1/findings-verify-102"]
        assert row["type"] == "verification"
        # not-fixed with neither a reason nor a text is not readable as leftover or disputed.
        assert row["findings"][0]["outcome"] == "unknown"
        # The file-name mapping is the row's own, not only the review file's.
        assert {"from": "verify", "to": "verification (axis in filename)"} in row[
            "status"
        ]["mappings"]

    def test_alias_repo_folds_onto_skills(self, env):
        assert env.rows()["skills/103/spec/1/findings-spec-103"]["repo"] == "skills"

    def test_unmapped_outcome_is_unknown_in_row_and_listed(self, env):
        c1 = finding_of(env, "skills/100/correctness/1/findings-correctness-100", "C1")
        assert c1["outcome"] == "unknown"
        assert c1["outcome_status"]["status"] == "unknown"
        assert "fixed-with-regression" in c1["outcome_status"]["reason"]
        assert "fixed-with-regression" in section(
            env.review.read_text(), "Unmapped values"
        )

    @pytest.mark.parametrize(
        "label", ["partial", "fixed-partial", "not-fixed", "not_fixed", "verify"]
    )
    def test_every_applied_mapping_is_listed(self, env, label):
        assert f"`{label}`" in section(env.review.read_text(), "Label mappings applied")

    def test_missing_dispositions_file_is_unknown_not_leftover(self, env):
        row = env.rows()["skills/101/standards/1/findings-standards-101"]
        assert row["findings"][0]["outcome"] == "unknown"
        assert "no dispositions file" in row["findings"][0]["outcome_status"]["reason"]

    def test_shared_finding_marked_on_both_reviewers(self, env):
        s1 = finding_of(env, "skills/100/standards/1/findings-standards-100", "S1")
        p1 = finding_of(env, "skills/100/spec/1/findings-spec-100", "P1")
        assert (s1["overlap"], s1["k"]) == ("shared", 2)
        assert (p1["overlap"], p1["k"]) == ("shared", 2)
        p2 = finding_of(env, "skills/100/spec/1/findings-spec-100", "P2")
        assert (p2["overlap"], p2["k"]) == ("unique", 1)

    @pytest.mark.parametrize(
        "row_id",
        [
            "skills/104/standards/1/findings-standards-104",
            "skills/104/over-engineering/1/findings-standards-104",
        ],
    )
    def test_oe_and_standards_are_one_reviewer(self, env, row_id):
        # OE1 and S2 share no file, but an OE match with its own standards report would not be overlap.
        f = env.rows()[row_id]["findings"][0]
        assert (f["overlap"], f["k"]) == ("unique", 1), row_id

    def test_a_reviewer_matching_its_own_oe_cut_is_not_an_overlap_match(self, env):
        assert "Dead branch" not in section(env.review.read_text(), "Overlap matches")

    @pytest.mark.parametrize(
        "row_id",
        [
            "skills/105/standards/1/findings-standards-105",
            "skills/105/spec/1/findings-spec-105",
        ],
    )
    def test_same_title_in_different_files_is_not_a_match(self, env, row_id):
        f = env.rows()[row_id]["findings"][0]
        assert (f["overlap"], f["k"]) == ("unique", 1), row_id

    def test_every_match_is_written_with_both_titles(self, env):
        text = section(env.review.read_text(), "Overlap matches")
        assert "Duplicated helper loader" in text
        assert "duplicated loader helper" in text
        assert "Long function" not in text
        assert "Jaccard" in text

    def test_a_match_line_names_each_side_by_type_then_id(self, env):
        assert (
            '\n- skills #100 `./a.py`: spec P1 "duplicated loader helper"'
            ' = standards S1 "Duplicated helper loader"\n'
            in section(env.review.read_text(), "Overlap matches")
        )

    def test_without_transcripts_cost_is_unknown_never_zero_and_oe_is_inside_standards(
        self, env
    ):
        rows = env.rows()
        assert len(rows) == 17, sorted(rows)
        for row in rows.values():
            for field in ("tokens", "wall_clock"):
                want = (
                    "inside-standards"
                    if row["type"] == "over-engineering"
                    else "unknown"
                )
                assert row["cost"][field]["status"] == want
                assert "value" not in row["cost"][field]
            assert row["cost"]["usage_delta"]["status"] == "not-applicable"

    def test_dispositions_with_no_finding_are_listed_not_dropped(self, env):
        assert "gemini-gate-1" in section(
            env.review.read_text(), "Dispositions with no finding"
        )


class TestMappingLabel:
    """A drifted label is data: one holding the review file's own ` -> ` separator is listed whole, not split at
    the wrong arrow."""

    def test_label_containing_an_arrow_is_listed_whole(self, env):
        cache = env.tmp / "cache"
        write_jsonl(
            cache / "skills" / "findings-standards-300.jsonl",
            [finding("S1", "hard", "a.py", "Some finding")],
        )
        write_jsonl(
            cache / "skills" / "dispositions-300.jsonl",
            [{"id": "S1", "outcome": "fixed -> shipped", "sha": "abc1234"}],
        )
        env.harvest(cache)
        assert "- `fixed -> shipped` -> unknown: 1" in section(
            env.review.read_text(), "Unmapped values"
        )


class TestVerificationOverlap:
    """The verification pass never counts toward overlap for a round-1 finding it re-checks."""

    @pytest.fixture
    def env(self, env):
        skills = env.tmp / "cache" / "skills"
        write_jsonl(
            skills / "findings-standards-200.jsonl",
            [finding("S1", "hard", "a.py", "Widget leak on close")],
        )
        write_jsonl(
            skills / "findings-verify-200.jsonl",
            [
                finding(
                    "V1", "judgement", "a.py", "widget leak on close", axis="verify"
                ),
                finding(
                    "V2",
                    "judgement",
                    "b.py",
                    "Fix left a stale docstring",
                    axis="verify",
                ),
            ],
        )
        write_jsonl(
            skills / "dispositions-200.jsonl",
            [
                {"id": "S1", "outcome": "fixed", "sha": "e"},
                {"id": "V1", "outcome": "fixed", "sha": "e"},
                {"id": "V2", "outcome": "fixed", "sha": "e"},
            ],
        )
        env.harvest(env.tmp / "cache")
        return env

    def find(self, env, kind, fid):
        row = next(r for r in env.rows().values() if r["type"] == kind)
        return next(f for f in row["findings"] if f["id"] == fid)

    def test_restated_round_one_finding_stays_unique(self, env):
        f = self.find(env, "standards", "S1")
        assert (f["overlap"], f["k"]) == ("unique", 1)

    def test_the_restating_verification_finding_earns_no_credit(self, env):
        f = self.find(env, "verification", "V1")
        assert (f["overlap"], f["k"]) == ("restated", 1)
        out = json.loads(
            env.run("report", "--ledger", env.ledger, "--format", "json").stdout
        )
        verification = next(t for t in out["types"] if t["type"] == "verification")
        # V1 restates S1 (fixed, judgement 1, would be worth 1); only V2 counts.
        assert verification["value"] == 1.0
        standards = next(t for t in out["types"] if t["type"] == "standards")
        assert standards["value"] == 3.0  # S1 hard, unique, undivided

    def test_finding_the_verification_pass_raises_new_keeps_its_credit(self, env):
        f = self.find(env, "verification", "V2")
        assert (f["overlap"], f["k"]) == ("unique", 1)

    def test_restatement_is_listed_apart_from_overlap_matches(self, env):
        text = env.review.read_text()
        assert "Widget leak" not in section(text, "Overlap matches")
        assert "Widget leak" in section(text, "Verification restatements")


class TestHarvestRerun:
    def test_same_tree_twice_gives_identical_ledger(self, env):
        cache = env.tmp / "cache"
        build_cache(cache)
        env.harvest(cache)
        first = env.ledger.read_text()
        env.harvest(cache)
        assert env.ledger.read_text() == first
        assert len(first.splitlines()) == 17

    def test_a_row_no_longer_in_the_cache_leaves_the_ledger(self, env):
        cache = env.tmp / "cache"
        build_cache(cache)
        env.harvest(cache)
        (cache / "skills" / "findings-standards-101.jsonl").rename(
            cache / "skills" / "notes-101.txt"
        )
        env.harvest(cache)
        assert len(env.ledger.read_text().splitlines()) == 16
        assert (
            "skills/101/standards/1/findings-standards-101"
            not in env.ledger.read_text()
        )

    def test_rows_not_written_by_harvest_survive_a_reharvest(self, env):
        cache = env.tmp / "cache"
        build_cache(cache)
        env.harvest(cache)
        other = {
            "row_id": "skills/9/gemini-gate/1/x",
            "origin": "append",
            "type": "gemini-gate",
            "findings": [],
        }
        with env.ledger.open("a") as fh:
            fh.write(json.dumps(other) + "\n")
        env.harvest(cache)
        assert "skills/9/gemini-gate/1/x" in env.ledger.read_text()

    def test_cache_with_no_sidecars_fails_loud(self, env):
        cache = env.tmp / "cache"
        (cache / "skills").mkdir(parents=True)
        result = env.run(
            "harvest",
            "--cache",
            cache,
            "--ledger",
            env.tmp / "l.jsonl",
            "--review-file",
            env.tmp / "r.md",
        )
        assert result.returncode == 2
        assert "no findings or dispositions sidecars" in result.stderr

    def test_corrupt_existing_ledger_fails_loud_and_is_left_alone(self, env):
        cache = env.tmp / "cache"
        build_cache(cache)
        ledger = env.tmp / "l.jsonl"
        ledger.write_text("{not json\n")
        result = env.run(
            "harvest",
            "--cache",
            cache,
            "--ledger",
            ledger,
            "--review-file",
            env.tmp / "r.md",
        )
        assert result.returncode == 2
        assert ledger.read_text() == "{not json\n"

    def test_default_cache_is_under_home_never_the_real_one(self, env):
        result = env.run(
            "harvest",
            "--ledger",
            env.tmp / "l.jsonl",
            "--review-file",
            env.tmp / "r.md",
        )
        assert result.returncode != 0
        assert "Traceback" not in result.stderr, result.stderr
        assert str(env.home) in result.stderr

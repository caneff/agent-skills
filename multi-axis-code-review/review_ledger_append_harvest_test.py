"""Tests for a `review_ledger.py harvest` that follows an `append`: the rows,
costs, outcomes and credit the appended rows hold must survive it."""

import pytest
from review_ledger_appender import Appender
from review_ledger_transcript_support import (
    SKILLS_PROJ,
    finding,
    transcript,
    usage,
    write_jsonl,
    wt,
)


@pytest.fixture
def ap(tmp_path):
    return Appender(tmp_path)


class TestHarvestAfterAppend:
    def test_a_later_harvest_leaves_exactly_the_rows_a_harvest_alone_writes(self, ap):
        ap.ok(403, "verification")
        ap.harvest()
        assert sorted(ap.rows()) == sorted(ap.harvested())

    def test_a_harvest_after_the_sidecars_are_pruned_keeps_the_rows_and_adds_no_second_cost(
        self, ap
    ):
        # The prune takes ticket 400's sidecars; its transcripts outlive them.
        ap.ok(400, "spec")
        appended = ap.rows()
        ap.harvest()
        for name in (
            "findings-spec-400.jsonl",
            "findings-standards-400.jsonl",
            "findings-correctness-400.jsonl",
            "dispositions-400.jsonl",
        ):
            (ap.cache / "skills" / name).unlink()
        ap.harvest()
        rows = ap.rows()
        assert (
            rows["skills/400/spec/1/findings-spec-400"]
            == appended["skills/400/spec/1/findings-spec-400"]
        )
        # The spec transcript's cost is held by the appended row: no transcript-only spec row beside it.
        assert [k for k in rows if k.startswith("skills/400/spec/")] == [
            "skills/400/spec/1/findings-spec-400"
        ]

    def test_a_harvest_keeps_a_later_rounds_row_from_a_sidecar_an_appended_row_shares(
        self, ap
    ):
        # One sidecar holds round 1 and round 2 ids; only round 1 was appended, so its sources are held.
        write_jsonl(
            ap.cache / "skills" / "findings-spec-600.jsonl",
            [
                finding("P1", "hard", "a.py", "First", axis="spec"),
                finding("r2-P2", "hard", "b.py", "Second", axis="spec"),
            ],
        )
        write_jsonl(
            ap.cache / "skills" / "dispositions-600.jsonl",
            [{"id": "P1", "outcome": "fixed", "sha": "e"}],
        )
        transcript(
            ap.tr,
            wt(SKILLS_PROJ, 600),
            "p",
            "Spec review #600",
            "Repo: x",
            [("2026-09-20T10:00:00Z", "m1", usage(1, 1, 1, 1))],
        )
        ap.ok(600, "spec")
        ap.harvest()
        assert sorted(k for k in ap.rows() if "/600/" in k) == [
            "skills/600/spec/1/findings-spec-600",
            "skills/600/spec/2/findings-spec-600",
        ]

    def test_a_harvest_after_transcript_cleanup_keeps_the_known_cost_and_model(
        self, ap
    ):
        ap.ok(400, "spec")
        appended = ap.rows()["skills/400/spec/1/findings-spec-400"]
        empty = ap.tmp / "cleaned"
        empty.mkdir()
        ap.harvest(tr=empty)
        row = ap.rows()["skills/400/spec/1/findings-spec-400"]
        assert row["cost"] == appended["cost"]
        assert (row["model"], row["status"]["fields"]["model"]) == (
            appended["model"],
            appended["status"]["fields"]["model"],
        )

    def test_a_harvest_after_one_of_two_transcripts_is_cleaned_up_keeps_the_summed_cost(
        self, ap
    ):
        # Ticket 405's spec review ran twice, in two sessions; cleanup takes the second session first.
        ap.ok(405, "spec")
        appended = ap.rows()["skills/405/spec/1/findings-spec-405"]
        for name in ("agent-sp2.jsonl", "agent-sp2.meta.json"):
            (ap.tr / wt(SKILLS_PROJ, 405) / "s2" / "subagents" / name).unlink()
        ap.harvest()
        assert (
            ap.rows()["skills/405/spec/1/findings-spec-405"]["cost"] == appended["cost"]
        )

    def test_a_harvest_adds_a_retry_transcript_written_after_the_append(self, ap):
        # The append counted one run; a retry of the same review lands later.
        ap.ok(400, "spec")
        transcript(
            ap.tr,
            wt(SKILLS_PROJ, 400),
            "spec2",
            "Spec review #400 retry",
            "Repo: x",
            [("2026-09-20T12:00:00.000Z", "m1", usage(1000, 0, 0, 0))],
            session="s2",
        )
        ap.harvest()
        row = ap.rows()["skills/400/spec/1/findings-spec-400"]
        assert row["cost"]["tokens"]["input"] == 10 + 1000

    def test_a_harvest_reads_a_transcript_that_grew_after_the_append(self, ap):
        ap.ok(400, "spec")
        transcript(
            ap.tr,
            wt(SKILLS_PROJ, 400),
            "spec",
            "Spec review #400",
            "Repo: x",
            [
                ("2026-09-20T10:00:00.000Z", "m1", usage(10, 20, 30, 40)),
                ("2026-09-20T10:01:00.000Z", "m2", usage(0, 0, 0, 0)),
                ("2026-09-20T10:09:00.000Z", "m3", usage(500, 0, 0, 0)),
            ],
        )
        ap.harvest()
        cost = ap.rows()["skills/400/spec/1/findings-spec-400"]["cost"]
        assert (cost["tokens"]["input"], cost["wall_clock"]["seconds"]) == (510, 540)

    def test_a_harvest_after_one_rounds_sidecar_is_pruned_counts_each_transcript_once(
        self, ap
    ):
        skills = ap.cache / "skills"
        write_jsonl(
            skills / "findings-verify-700.jsonl",
            [finding("V1", "judgement", "v.py", "One", axis="verify")],
        )
        write_jsonl(
            skills / "findings-verify-700-r2.jsonl",
            [finding("r2-V1", "judgement", "w.py", "Two", axis="verify")],
        )
        transcript(
            ap.tr,
            wt(SKILLS_PROJ, 700),
            "v1",
            "Verification pass #700",
            "Verification of round 1",
            [("2026-09-20T10:00:00Z", "m1", usage(100, 0, 0, 0))],
        )
        transcript(
            ap.tr,
            wt(SKILLS_PROJ, 700),
            "v2",
            "Verification pass round 2 #700",
            "Verification of round 2",
            [("2026-09-21T10:00:00Z", "m1", usage(1, 0, 0, 0))],
        )
        ap.ok(700, "verification", 1)
        ap.ok(700, "verification", 2)
        (
            skills / "findings-verify-700.jsonl"
        ).unlink()  # round 1 is older, so the prune takes it first
        ap.harvest()
        rows = [r for r in ap.rows().values() if r["ticket"] == 700]
        assert sorted(r["cost"]["tokens"]["input"] for r in rows) == [1, 100]

    def test_a_harvest_never_adds_an_appended_rows_transcript_to_a_harvested_row(
        self, ap
    ):
        # gemini-gate-1 / V1: round 1 appended, round 2 only harvested, round 1's sidecar pruned.
        skills = ap.cache / "skills"
        write_jsonl(
            skills / "findings-verify-700.jsonl",
            [finding("V1", "judgement", "v.py", "One", axis="verify")],
        )
        write_jsonl(
            skills / "findings-verify-700-r2.jsonl",
            [finding("r2-V1", "judgement", "w.py", "Two", axis="verify")],
        )
        transcript(
            ap.tr,
            wt(SKILLS_PROJ, 700),
            "v1",
            "Verification pass #700",
            "Verification of round 1",
            [("2026-09-20T10:00:00Z", "m1", usage(100, 0, 0, 0))],
        )
        transcript(
            ap.tr,
            wt(SKILLS_PROJ, 700),
            "v2",
            "Verification pass round 2 #700",
            "Verification of round 2",
            [("2026-09-21T10:00:00Z", "m1", usage(1, 0, 0, 0))],
        )
        ap.ok(700, "verification", 1)
        (skills / "findings-verify-700.jsonl").unlink()
        ap.harvest()
        rows = [r for r in ap.rows().values() if r["ticket"] == 700]
        assert sorted(r["cost"]["tokens"]["input"] for r in rows) == [1, 100]

    def test_a_harvest_after_the_dispositions_are_pruned_keeps_the_known_outcomes(
        self, ap
    ):
        ap.ok(400, "spec")
        (ap.cache / "skills" / "dispositions-400.jsonl").unlink()
        ap.harvest()
        (p1,) = ap.rows()["skills/400/spec/1/findings-spec-400"]["findings"]
        assert (p1["outcome"], p1["outcome_status"]) == ("fixed", {"status": "known"})

    def test_a_harvest_after_the_dispositions_are_pruned_keeps_the_label_mappings(
        self, ap
    ):
        write_jsonl(
            ap.cache / "skills" / "findings-spec-430.jsonl",
            [finding("P1", "hard", "a.py", "Half", axis="spec")],
        )
        write_jsonl(
            ap.cache / "skills" / "dispositions-430.jsonl",
            [{"id": "P1", "outcome": "partial", "sha": "e"}],
        )
        transcript(
            ap.tr,
            wt(SKILLS_PROJ, 430),
            "p",
            "Spec review #430",
            "Repo: x",
            [("2026-09-20T10:00:00Z", "m1", usage(1, 1, 1, 1))],
        )
        ap.ok(430, "spec")
        (ap.cache / "skills" / "dispositions-430.jsonl").unlink()
        ap.harvest()
        assert ap.rows()["skills/430/spec/1/findings-spec-430"]["status"][
            "mappings"
        ] == [{"from": "partial", "to": "fixed+partial"}]

    def test_a_harvest_after_one_reviewers_sidecar_is_pruned_keeps_the_shared_credit(
        self, ap
    ):
        ap.shared_pair()
        ap.ok(420, "standards")
        ap.ok(420, "spec")
        (ap.cache / "skills" / "findings-standards-420.jsonl").unlink()
        ap.harvest()
        (p1,) = ap.rows()["skills/420/spec/1/findings-spec-420"]["findings"]
        assert (p1["overlap"], p1["k"]) == ("shared", 2)

    def test_a_harvest_reports_the_credit_it_re_split_and_counts_only_rows_it_wrote(
        self, ap
    ):
        ap.shared_pair()
        ap.ok(420, "standards")
        ap.ok(420, "spec")
        (ap.cache / "skills" / "findings-standards-420.jsonl").unlink()
        # A fresh harvest also writes the standards transcript as a row of its own; this one holds it already.
        written = len(ap.harvested()) - 1
        out = ap.harvest().stdout
        assert f"harvested {written} rows" in out
        matches = (
            (ap.tmp / "h.md")
            .read_text()
            .split("## Overlap matches")[1]
            .split("\n## ")[0]
        )
        assert "#420 `a.py`" in matches

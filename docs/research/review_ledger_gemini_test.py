"""Tests for the Gemini rows of `review_ledger.py`: `harvest` fed
`gemini-adversarial-<n>-<phase>.{json,out}` records, and the Gemini columns of `report`.
Every test runs the command line on a fixture tree; HOME is a temp dir, so no default
path reaches the real ~/.cache or ~/.claude."""

import json

import pytest
from review_ledger_support import (
    OUT_CLEAN,
    build_gemini_cache,
    put,
    record,
    section,
    write_jsonl,
)

ONE_HIGH = """Verdict: needs-attention

Findings:
- [high] One real finding (flow/a.sh:1)
  Body.

Next steps:
- Fix.
"""


class TestGeminiHarvest:
    @pytest.fixture
    def env(self, env):
        env.cache = env.tmp / "cache"
        build_gemini_cache(env.cache)
        env.harvest(env.cache)
        env.all = env.rows()
        return env

    def row(self, env, ticket, phase, repo="skills", stem=None):
        return env.all[
            f"{repo}/{ticket}/gemini-{phase}/1/{stem or f'gemini-adversarial-{ticket}-{phase}'}"
        ]

    def test_a_gate_record_is_a_gate_row_with_its_wall_clock(self, env):
        r = self.row(env, 200, "gate")
        assert r["type"] == "gemini-gate"
        assert r["cost"]["wall_clock"] == {
            "status": "known",
            "start": "2026-09-22T09:00:00-04:00",
            "end": "2026-09-22T09:02:30-04:00",
            "seconds": 150,
        }

    def test_findings_keep_severity_as_written_and_name_the_file(self, env):
        fs = self.row(env, 200, "gate")["findings"]
        assert [(f["severity"], f["file"]) for f in fs] == [
            ("high", "flow/guard.sh"),
            ("medium", "flow/install.sh"),
        ]
        assert fs[0]["title"] == "Guard breaks first pushes"

    def test_outcomes_come_from_gemini_ids_in_the_dispositions_sidecar(self, env):
        gate = self.row(env, 200, "gate")["findings"]
        assert [f["outcome"] for f in gate] == ["fixed", "leftover"]
        assert all(f["outcome_status"]["status"] == "known" for f in gate)
        assert "dispositions-200.jsonl" in " ".join(
            self.row(env, 200, "gate")["status"]["sources"]
        )

    def test_a_severity_letter_label_joins_the_nth_finding_of_that_severity(self, env):
        lettered = self.row(env, 208, "gate")["findings"]
        assert [f["outcome"] for f in lettered] == ["disputed", "filed"]

    def test_a_finding_with_no_disposition_is_unknown_with_the_reason(self, env):
        fs = self.row(env, 206, "gate")["findings"]
        assert fs[1]["outcome"] == "unknown"
        assert "gemini-gate-2" in fs[1]["outcome_status"]["reason"]
        clean = self.row(env, 205, "gate")
        assert clean["findings"] == []
        assert clean["status"]["fields"]["findings"]["status"] == "known"

    def test_usage_change_is_unknown_on_a_backfilled_row(self, env):
        assert self.row(env, 200, "gate")["cost"]["usage_delta"]["status"] == "unknown"
        assert (
            self.row(env, 200, "gate")["cost"]["tokens"]["status"] == "not-applicable"
        )

    def test_a_refused_record_is_a_refusal_row_with_no_findings_never_a_clean_pass(
        self, env
    ):
        r = self.row(env, 201, "gate")
        assert r["findings"] == []
        assert r["status"]["fields"]["findings"]["status"] == "refused"
        assert "usage limit" in r["status"]["fields"]["findings"]["reason"]
        assert r["exit_status"] == 1
        assert r["cost"]["wall_clock"]["seconds"] == 3

    def test_findings_that_cannot_be_parsed_are_unknown_not_empty(self, env):
        r = self.row(env, 202, "gate")
        assert r["status"]["fields"]["findings"]["status"] == "unknown"
        assert r["findings"] == []

    def test_a_record_without_its_out_file_is_unknown_findings(self, env):
        r = self.row(env, 203, "gate")
        assert r["status"]["fields"]["findings"]["status"] == "unknown"
        assert "no .out" in r["status"]["fields"]["findings"]["reason"]

    def test_unparseable_timestamps_are_unknown_wall_clock_never_zero(self, env):
        c = self.row(env, 205, "gate")["cost"]["wall_clock"]
        assert c["status"] == "unknown"
        assert "seconds" not in c

    def test_a_gate_retry_is_a_gate_row_and_the_mapping_is_listed(self, env):
        r = self.row(env, 204, "gate", stem="gemini-adversarial-204-gate-retry")
        assert r["type"] == "gemini-gate"
        assert "gate-retry" in env.review.read_text()

    def test_a_phase_with_no_type_is_listed_not_harvested(self, env):
        assert not any("204-early" in rid for rid in env.all)
        assert "gemini-adversarial-204-early.json" in section(
            env.review.read_text(), "Sidecars not harvested"
        )

    def test_a_scratch_directory_and_a_gemini_only_repo(self, env):
        assert not any("/999/" in rid for rid in env.all)
        assert "other/300/gemini-gate/1/gemini-adversarial-300-gate" in env.all

    def test_a_finding_raised_by_gemini_and_a_claude_axis_is_shared_on_both(self, env):
        gemini = self.row(env, 206, "gate")["findings"][0]
        spec = env.all["skills/206/spec/1/findings-spec-206"]["findings"][0]
        assert (gemini["overlap"], gemini["k"]) == ("shared", 2)
        assert (spec["overlap"], spec["k"]) == ("shared", 2)

    def test_findings_no_other_reviewer_raised_stay_unique(self, env):
        findings = self.row(env, 200, "gate")["findings"]
        assert [(f["overlap"], f["k"]) for f in findings] == [("unique", 1)] * 2

    def test_another_tickets_line_with_a_joined_id_stays_an_orphan(self, env):
        assert "#207 `gemini-gate-1`" in section(
            env.review.read_text(), "Dispositions with no finding"
        )

    def test_the_gemini_dispositions_are_no_longer_orphans(self, env):
        text = section(env.review.read_text(), "Dispositions with no finding")
        assert "#200 `gemini-gate-1`" not in text
        assert "#208 `gemini-gate-H1`" not in text
        assert "#200 `gemini-gate-9`" in text

    def test_harvesting_twice_gives_one_row_per_record(self, env):
        before = env.ledger.read_text()
        env.harvest(env.cache)
        assert env.ledger.read_text() == before


class TestGeminiGuard:
    """Small caches, one per guard: each ticket here exists to trip exactly one."""

    def cache_rows(self, env, build):
        cache = env.tmp / "cache"
        build(cache)
        env.harvest(cache)
        return env.rows()

    def test_two_labels_naming_one_finding_leave_it_unknown(self, env):
        def build(root):
            put(
                root / "skills",
                207,
                "gate",
                "2026-09-22T09:00:00-04:00",
                "2026-09-22T09:01:00-04:00",
                ONE_HIGH,
            )
            write_jsonl(
                root / "skills" / "dispositions-207.jsonl",
                [
                    {"id": "gemini-gate-1", "outcome": "fixed", "sha": "a"},
                    {"id": "gemini-gate-H1", "outcome": "disputed", "reason": "no"},
                ],
            )

        f = self.cache_rows(env, build)[
            "skills/207/gemini-gate/1/gemini-adversarial-207-gate"
        ]["findings"][0]
        assert f["outcome"] == "unknown"
        assert "both name this finding" in f["outcome_status"]["reason"]

    def test_a_record_that_disagrees_with_its_file_name_is_skipped_and_listed(
        self, env
    ):
        def build(root):
            skills = root / "skills"
            put(
                skills,
                208,
                "gate",
                "2026-09-22T09:00:00-04:00",
                "2026-09-22T09:01:00-04:00",
                OUT_CLEAN,
            )
            (skills / "gemini-adversarial-208-gate.json").write_text(
                json.dumps(
                    record(
                        999,
                        "gate",
                        "2026-09-22T09:00:00-04:00",
                        "2026-09-22T09:01:00-04:00",
                    )
                )
            )
            put(
                skills,
                209,
                "gate",
                "2026-09-22T09:00:00-04:00",
                "2026-09-22T09:01:00-04:00",
                OUT_CLEAN,
            )

        rows = self.cache_rows(env, build)
        assert not any("/208/" in rid or "/999/" in rid for rid in rows)
        assert (
            "gemini-adversarial-208-gate.json: record is unreadable or disagrees"
            in env.review.read_text()
        )

    def test_a_record_completed_before_it_started_has_unknown_wall_clock(self, env):
        def build(root):
            put(
                root / "skills",
                209,
                "gate",
                "2026-09-22T09:05:00-04:00",
                "2026-09-22T09:00:00-04:00",
                OUT_CLEAN,
            )

        wall = self.cache_rows(env, build)[
            "skills/209/gemini-gate/1/gemini-adversarial-209-gate"
        ]["cost"]["wall_clock"]
        assert wall["status"] == "unknown"
        assert "seconds" not in wall

    def split(self, env, *halves):
        def build(root):
            put(
                root / "skills",
                211,
                "gate",
                "2026-09-22T09:00:00-04:00",
                "2026-09-22T09:01:00-04:00",
                ONE_HIGH,
            )
            write_jsonl(root / "skills" / "dispositions-211.jsonl", list(halves))

        return self.cache_rows(env, build)[
            "skills/211/gemini-gate/1/gemini-adversarial-211-gate"
        ]["findings"][0]

    def test_a_split_id_whose_halves_differ_joins_its_finding_as_a_partial_fix(
        self, env
    ):
        f = self.split(
            env,
            {"id": "gemini-gate-1a", "outcome": "fixed", "sha": "a"},
            {"id": "gemini-gate-1b", "outcome": "leftover", "text": "the race stays"},
        )
        assert (f["outcome"], f["partial"], f["outcome_status"]) == (
            "fixed",
            True,
            {"status": "known"},
        )
        assert "gemini-gate-1" not in section(
            env.review.read_text(), "Dispositions with no finding"
        )

    def test_a_valued_half_beside_an_unreadable_half_is_unknown_and_listed_unmapped(
        self, env
    ):
        # Half the ruling unread is not a known partial fix.
        f = self.split(
            env,
            {"id": "gemini-gate-1a", "outcome": "fixed", "sha": "a"},
            {"id": "gemini-gate-1b", "outcome": "bogus-word"},
        )
        assert (f["outcome"], f["partial"]) == ("unknown", False)
        assert "gemini-gate-1b" in f["outcome_status"]["reason"]
        assert "bogus-word" in f["outcome_status"]["reason"]
        assert "bogus-word" in section(env.review.read_text(), "Unmapped values")

    def test_a_split_id_whose_halves_agree_takes_their_outcome(self, env):
        f = self.split(
            env,
            {"id": "gemini-gate-H1a", "outcome": "disputed", "reason": "no"},
            {"id": "gemini-gate-H1b", "outcome": "disputed", "reason": "no"},
        )
        assert (f["outcome"], f["partial"]) == ("disputed", False)

    def test_a_split_id_with_no_valued_half_is_unknown(self, env):
        f = self.split(
            env,
            {"id": "gemini-gate-1a", "outcome": "leftover", "text": "x"},
            {"id": "gemini-gate-1b", "outcome": "disputed", "reason": "no"},
        )
        assert f["outcome"] == "unknown"
        assert "gemini-gate-1a and gemini-gate-1b" in f["outcome_status"]["reason"]

    def test_a_split_id_with_a_missing_half_is_unknown(self, env):
        f = self.split(env, {"id": "gemini-gate-1a", "outcome": "fixed", "sha": "a"})
        assert f["outcome"] == "unknown"
        assert "gemini-gate-1b" in f["outcome_status"]["reason"]

    def test_a_gemini_rows_own_mappings_name_its_phase_label_and_outcome_mappings(
        self, env
    ):
        def build(root):
            put(
                root / "skills",
                212,
                "gate-retry",
                "2026-09-22T09:00:00-04:00",
                "2026-09-22T09:01:00-04:00",
                ONE_HIGH,
            )
            write_jsonl(
                root / "skills" / "dispositions-212.jsonl",
                [{"id": "gemini-gate-H1", "outcome": "partial", "sha": "a"}],
            )

        row = self.cache_rows(env, build)[
            "skills/212/gemini-gate/1/gemini-adversarial-212-gate-retry"
        ]
        assert row["status"]["mappings"] == [
            {"from": "phase gate-retry", "to": "gemini-gate"},
            {"from": "gemini label H<k>", "to": "k-th finding of that severity"},
            {"from": "partial", "to": "fixed+partial"},
        ]

    def test_a_gate_and_its_retry_do_not_both_take_one_disposition(self, env):
        def build(root):
            for phase in ("gate", "gate-retry"):
                put(
                    root / "skills",
                    210,
                    phase,
                    "2026-09-22T09:00:00-04:00",
                    "2026-09-22T09:01:00-04:00",
                    ONE_HIGH,
                )
            write_jsonl(
                root / "skills" / "dispositions-210.jsonl",
                [{"id": "gemini-gate-1", "outcome": "fixed", "sha": "a"}],
            )

        rows = self.cache_rows(env, build)
        gate = rows["skills/210/gemini-gate/1/gemini-adversarial-210-gate"]["findings"][
            0
        ]
        retry = rows["skills/210/gemini-gate/1/gemini-adversarial-210-gate-retry"][
            "findings"
        ][0]
        assert gate["outcome"] == "fixed"
        assert retry["outcome"] == "unknown"
        assert "already credits" in retry["outcome_status"]["reason"]

    def test_the_same_record_under_the_alias_directories_gives_two_rows(self, env):
        def build(root):
            for d in ("skills", "agent-skills"):
                put(
                    root / d,
                    211,
                    "gate",
                    "2026-09-22T09:00:00-04:00",
                    "2026-09-22T09:01:00-04:00",
                    OUT_CLEAN,
                )

        rows = [
            rid for rid in self.cache_rows(env, build) if "/211/gemini-gate/" in rid
        ]
        assert len(rows) == 2


class TestGeminiReport:
    def report(self, env, *extra):
        cache = env.tmp / "cache"
        build_gemini_cache(cache)
        env.harvest(cache)
        out = env.run("report", "--ledger", env.ledger, "--format", "json", *extra)
        assert out.returncode == 0, out.stderr
        return {t["type"]: t for t in json.loads(out.stdout)["types"]}

    def write_weights(self, env):
        p = env.tmp / "weights.json"
        p.write_text(
            json.dumps({"high": 6, "medium": 2, "low": 1, "hard": 3, "judgement": 1})
        )
        return p

    def test_gemini_value_uses_the_gemini_weights(self, env):
        # ticket 200 gate: high fixed = 3, medium leftover = 0. 206 gate: high fixed shared with spec = 3/2,
        # medium unknown = 0. 208 gate: high disputed = 0, medium filed = 2.
        gate = self.report(env)["gemini-gate"]
        assert gate["value"] == 6.5
        assert (
            self.report(env, "--weights", self.write_weights(env))["gemini-gate"][
                "value"
            ]
            == 11.0
        )

    def test_a_refused_row_is_counted_as_refused_and_never_as_a_clean_pass(self, env):
        gate = self.report(env)["gemini-gate"]
        assert gate["refused_rows"] == 1
        # 201 (refused), 202 and 203 have refused or unknown findings: none is a known-empty pass.
        # The clean ones are 204's retry, 205 and 300.
        assert gate["clean_rows"] == 3

    def test_a_refused_row_is_not_an_unknown_findings_row_and_a_claude_type_has_no_clean_column(
        self, env
    ):
        types = self.report(env)
        # 202 (unparsed) and 203 (no .out) only: the refused 201 is counted in `refused_rows`, once.
        assert types["gemini-gate"]["unknown_finding_rows"] == 2
        assert types["spec"]["clean_rows"] is None

    def test_gemini_cost_is_wall_clock_with_no_tokens_or_dollars(self, env):
        gate = self.report(env)["gemini-gate"]
        assert gate["tokens"] is None
        assert gate["dollars"] is None
        assert gate["unknown_cost_rows"] == 1  # 205's unparseable timestamps
        assert gate["wall_clock_seconds"] > 0

"""Tests for the cost review_ledger.py's harvest reads from transcripts. Every test runs a subcommand's command line on a fixture tree and reads what
comes out: ledger rows, the review file, or the report. Nothing here calls the module's functions, and every run
points HOME at a temp dir so no default path can reach the real ~/.cache."""

import json

import pytest
from review_ledger_support import build_cost_fixture, section


class TestCostHarvest:
    @pytest.fixture
    def env(self, env):
        env.cache, env.tr = build_cost_fixture(env.tmp)
        r = env.run(
            "harvest",
            "--cache",
            env.cache,
            "--transcripts",
            env.tr,
            "--ledger",
            env.ledger,
            "--review-file",
            env.review,
        )
        assert r.returncode == 0, r.stderr
        return env

    def cost(self, env, row_id):
        return env.rows()[row_id]["cost"]

    def tokens_of(self, env, row_id):
        return self.cost(env, row_id)["tokens"]

    def unattributed_section(self, env):
        return section(env.review.read_text(), "Transcripts not attributed")

    def test_tokens_by_kind_from_the_axis_transcript_deduping_streamed_lines(self, env):
        t = self.cost(env, "skills/400/standards/1/findings-standards-400")["tokens"]
        assert t == {
            "status": "known",
            "input": 5,
            "output": 120,
            "cache_write": 120,
            "cache_read": 210,
        }

    def test_two_reviewers_of_one_pr_each_get_their_own_transcript(self, env):
        spec = self.cost(env, "skills/400/spec/1/findings-spec-400")["tokens"]
        corr = self.cost(env, "skills/400/correctness/1/findings-correctness-400")[
            "tokens"
        ]
        assert (
            spec["input"],
            spec["output"],
            spec["cache_write"],
            spec["cache_read"],
        ) == (10, 20, 30, 40)
        assert (
            corr["input"],
            corr["output"],
            corr["cache_write"],
            corr["cache_read"],
        ) == (1, 2, 3, 4)

    def test_the_same_ticket_number_in_another_repo_is_not_mixed_in(self, env):
        other = self.cost(env, "otherrepo/400/standards/1/findings-standards-400")[
            "tokens"
        ]
        assert other["input"] == 7
        assert (
            self.cost(env, "skills/400/standards/1/findings-standards-400")["tokens"][
                "input"
            ]
            == 5
        )

    def test_wall_clock_is_first_to_last_timestamp(self, env):
        w = self.cost(env, "skills/400/standards/1/findings-standards-400")[
            "wall_clock"
        ]
        assert (w["status"], w["seconds"]) == ("known", 330)
        assert (w["start"], w["end"]) == (
            "2026-09-20T10:00:00.000Z",
            "2026-09-20T10:05:30.000Z",
        )

    def test_row_model_is_read_from_the_transcript(self, env):
        assert (
            env.rows()["skills/400/spec/1/findings-spec-400"]["model"]
            == "claude-opus-5-5"
        )

    def test_round_two_transcript_attributes_to_the_round_two_row(self, env):
        assert (
            self.cost(env, "skills/404/standards/2/findings-standards-404-r2")[
                "tokens"
            ]["input"]
            == 6
        )

    def test_verification_transcript_attributes_to_the_verify_sidecar_row(self, env):
        assert (
            self.cost(env, "skills/403/verification/1/findings-verify-403")["tokens"][
                "input"
            ]
            == 5
        )

    def test_transcript_without_usage_is_unknown_tokens_never_zero(self, env):
        c = self.cost(env, "skills/402/standards/1/findings-standards-402")
        assert c["tokens"]["status"] == "unknown"
        assert "usage" in c["tokens"]["reason"]
        for kind in ("input", "output", "cache_write", "cache_read"):
            assert kind not in c["tokens"]
        assert c["wall_clock"]["seconds"] == 120

    @pytest.mark.parametrize("field", ["tokens", "wall_clock"])
    def test_axis_run_with_no_transcript_is_unknown_never_zero(self, env, field):
        c = self.cost(env, "skills/401/standards/1/findings-standards-401")
        assert c[field]["status"] == "unknown", field
        assert "no transcript" in c[field]["reason"]
        assert "input" not in c[field]
        assert "seconds" not in c[field]

    def test_two_transcripts_for_one_row_are_summed_and_both_listed(self, env):
        row = env.rows()["skills/405/spec/1/findings-spec-405"]
        assert row["cost"]["tokens"]["input"] == 3
        assert len([s for s in row["status"]["sources"] if "agent-" in s]) == 2

    def test_over_engineering_cost_stays_inside_standards(self, env):
        oe = self.cost(env, "skills/400/over-engineering/1/findings-standards-400")
        assert oe["tokens"]["status"] == "inside-standards"
        assert oe["wall_clock"]["status"] == "inside-standards"
        assert "input" not in oe["tokens"]

    def test_verification_run_without_a_sidecar_gets_its_own_row(self, env):
        row = next(
            r
            for rid, r in env.rows().items()
            if r["type"] == "verification" and r["ticket"] == 406
        )
        assert row["cost"]["tokens"]["input"] == 9
        assert row["findings"] == []
        assert row["status"]["fields"]["findings"]["status"] == "unknown"

    def test_unattributable_transcripts_are_listed_with_a_reason_not_dropped(self, env):
        text = self.unattributed_section(env)
        assert "agent-lost" in text
        assert "no ticket" in text
        assert "agent-bad" in text
        assert (
            "agent-gp" not in text
        )  # a non diff-reviewer is out of scope, not a failure

    @pytest.mark.parametrize("unattributed", [99, 500, 77, 66])
    def test_unattributed_spend_is_in_no_row(self, env, unattributed):
        seen = [r["cost"]["tokens"].get("input") for r in env.rows().values()]
        assert unattributed not in seen

    def test_round_is_read_from_the_id_prefix_the_brief_names(self, env):
        assert (
            self.tokens_of(env, "skills/407/standards/2/findings-standards-407-r2")[
                "input"
            ]
            == 4
        )

    def test_a_message_with_a_malformed_usage_block_makes_tokens_unknown(self, env):
        t = self.tokens_of(env, "skills/408/standards/1/findings-standards-408")
        assert t["status"] == "unknown"
        assert "usage" in t["reason"]

    def test_a_torn_transcript_makes_tokens_unknown(self, env):
        t = self.tokens_of(env, "skills/409/standards/1/findings-standards-409")
        assert t["status"] == "unknown"
        assert "unreadable" in t["reason"]

    def test_a_torn_transcript_or_an_unparseable_timestamp_makes_wall_clock_unknown(
        self, env
    ):
        torn = self.cost(env, "skills/409/standards/1/findings-standards-409")[
            "wall_clock"
        ]
        assert torn["status"] == "unknown"
        assert "unreadable" in torn["reason"]
        bad = self.cost(env, "skills/418/standards/1/findings-standards-418")[
            "wall_clock"
        ]
        assert bad["status"] == "unknown"
        assert "timestamp" in bad["reason"]

    def test_naive_and_aware_timestamps_do_not_crash_the_harvest(self, env):
        assert (
            self.cost(env, "skills/410/standards/1/findings-standards-410")[
                "wall_clock"
            ]["seconds"]
            == 60
        )

    def test_a_review_of_a_review_worktree_is_not_charged_to_the_ticket_worktree_it_ran_in(
        self, env
    ):
        row = self.cost(env, "skills/411/spec/1/findings-spec-411")
        assert row["tokens"]["status"] == "unknown"
        assert "agent-lvl" in self.unattributed_section(env)
        assert "spec-level" in self.unattributed_section(env)

    @pytest.mark.parametrize(
        "rid",
        [
            "skills/412/correctness/1/findings-correctness-412",
            "skills/412/correctness/1/findings-correctness-412-round1",
        ],
    )
    def test_two_sidecar_rows_for_one_key_both_say_so_rather_than_one_taking_the_cost(
        self, env, rid
    ):
        t = self.tokens_of(env, rid)
        assert t["status"] == "unknown", rid
        assert "share" in t["reason"]

    def test_two_sidecar_rows_for_one_key_leave_no_transcript_only_row(self, env):
        assert not [
            r
            for r in env.rows()
            if r.startswith("skills/412/") and r.endswith("/agent-twin")
        ]

    def test_a_repo_spelled_with_an_underscore_matches_its_project_directory(self, env):
        assert (
            self.tokens_of(env, "foo_bar/413/standards/1/findings-standards-413")[
                "input"
            ]
            == 4
        )
        assert not [r for r in env.rows() if r.startswith("foo-bar/")]

    def test_a_worktree_not_named_implement_n_is_listed_because_its_repo_cannot_be_told(
        self, env
    ):
        # .../src/drills/.claude/worktrees/<name> may be a checkout of a different repo than "drills".
        assert (
            self.tokens_of(env, "otherrepo/414/standards/1/findings-standards-414")[
                "status"
            ]
            == "unknown"
        )
        assert "agent-drl" in self.unattributed_section(env)
        assert "not implement-N" in self.unattributed_section(env)
        assert not [
            r for r in env.rows() if r.startswith("otherrepo--") or "drills" in r
        ]

    def test_a_verification_run_joins_the_only_verify_row_when_its_round_differs(
        self, env
    ):
        assert (
            self.tokens_of(env, "skills/415/verification/1/findings-verify-415")[
                "input"
            ]
            == 4
        )

    def test_description_and_first_message_naming_different_axes_is_listed_not_guessed(
        self, env
    ):
        assert (
            self.tokens_of(env, "skills/416/standards/1/findings-standards-416")[
                "status"
            ]
            == "unknown"
        )
        assert "agent-cfl" in self.unattributed_section(env)

    def test_transcripts_behind_a_shared_key_are_listed(self, env):
        text = section(
            env.review.read_text(),
            "Transcripts behind a key several sidecar rows share",
        )
        assert "agent-twin" in text

    def test_an_unreadable_transcript_is_listed_and_does_not_stop_the_harvest(
        self, env
    ):
        assert "agent-dir" in self.unattributed_section(env)

    def test_rows_that_sum_several_transcripts_are_listed(self, env):
        assert "findings-spec-405" in section(
            env.review.read_text(), "Rows with more than one transcript"
        )

    def test_reharvest_gives_the_same_ledger(self, env):
        first = env.ledger.read_text()
        r = env.run(
            "harvest",
            "--cache",
            env.cache,
            "--transcripts",
            env.tr,
            "--ledger",
            env.ledger,
            "--review-file",
            env.review,
        )
        assert r.returncode == 0, r.stderr
        assert env.ledger.read_text() == first

    def test_missing_explicit_transcripts_tree_fails_loud(self, env):
        r = env.run(
            "harvest",
            "--cache",
            env.cache,
            "--transcripts",
            env.tmp / "nope",
            "--ledger",
            env.tmp / "l2.jsonl",
            "--review-file",
            env.tmp / "r2.md",
        )
        assert r.returncode == 2

    def test_default_transcripts_tree_missing_is_unknown_cost_not_a_failure(self, env):
        r = env.run(
            "harvest",
            "--cache",
            env.cache,
            "--ledger",
            env.tmp / "l3.jsonl",
            "--review-file",
            env.tmp / "r3.md",
        )
        assert r.returncode == 0, r.stderr
        rows = [json.loads(x) for x in (env.tmp / "l3.jsonl").read_text().splitlines()]
        assert all(
            r["cost"]["tokens"]["status"] in ("unknown", "inside-standards")
            for r in rows
        )
        unknown = [r for r in rows if r["cost"]["tokens"]["status"] == "unknown"]
        assert unknown
        for row in unknown:
            assert "transcripts tree not found" in row["cost"]["tokens"]["reason"], row[
                "row_id"
            ]

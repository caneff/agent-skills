import json

from review_ledger_support import cost_rows, report_rows
from review_ledger_transcript_support import write_jsonl


class TestCostReport:
    def report(self, env, fmt="json"):
        ledger = env.tmp / "in.jsonl"
        write_jsonl(ledger, cost_rows())
        result = env.run("report", "--ledger", ledger, "--format", fmt)
        assert result.returncode == 0, result.stderr
        if fmt != "json":
            return result.stdout
        return {t["type"]: t for t in json.loads(result.stdout)["types"]}

    def test_tokens_and_wall_clock_sum_over_known_rows(self, env):
        std = self.report(env)["standards"]
        assert std["tokens"] == {
            "input": 3_000_010,
            "output": 100_000,
            "cache_write": 200_000,
            "cache_read": 3_000_000,
        }
        assert std["wall_clock_seconds"] == 155

    def test_unknown_cost_rows_are_counted_never_averaged_as_zero(self, env):
        assert self.report(env)["standards"]["unknown_cost_rows"] == 1
        assert self.report(env)["spec"]["unknown_cost_rows"] == 1

    def test_the_report_carries_no_dollar_columns(self, env):
        std = self.report(env)["standards"]
        assert not {"dollars", "unpriced_rows", "value_per_dollar"} & set(std)
        head = self.report(env, fmt="md").splitlines()[0]
        assert "dollars" not in head and "value per dollar" not in head

    def test_over_engineering_cost_is_inside_standards(self, env):
        oe = self.report(env)["over-engineering"]
        assert oe["cost_note"] == "inside standards"
        assert oe["unknown_cost_rows"] == 0
        assert (
            oe["value"] == 1.0 + 3.0 + 3.0
        )  # E + E3 + E4: reported apart in the value column
        line = next(
            x
            for x in self.report(env, fmt="md").splitlines()
            if x.startswith("| over-engineering")
        )
        assert "inside standards" in line

    def test_markdown_table_carries_the_cost_columns(self, env):
        head = self.report(env, fmt="md").splitlines()[0]
        for col in ("tokens", "wall clock"):
            assert col in head


COUNT_COLUMNS = (
    "type",
    "rows",
    "findings",
    "value",
    "unique_share",
    "leftover_rate",
    "dispute_rate",
    "unknown_outcomes",
    "unweighted",
    "unknown_finding_rows",
    "unknown_cost_rows",
)


class TestReport:
    def report(self, env, *extra, rows=None):
        ledger = env.tmp / "in.jsonl"
        write_jsonl(ledger, rows or report_rows())
        result = env.run("report", "--ledger", ledger, "--format", "json", *extra)
        assert result.returncode == 0, result.stderr
        return {t["type"]: t for t in json.loads(result.stdout)["types"]}

    def count_columns(self, t):
        return {k: t[k] for k in COUNT_COLUMNS}

    def test_table_matches_hand_computed_values(self, env):
        types = self.report(env)
        assert self.count_columns(types["standards"]) == {
            "type": "standards",
            "rows": 1,
            "findings": 5,
            "value": 3.5,
            "unique_share": 0.8,
            "leftover_rate": 0.25,
            "dispute_rate": 0.25,
            "unknown_outcomes": 1,
            "unweighted": 0,
            "unknown_finding_rows": 1,
            "unknown_cost_rows": 1,
        }
        assert self.count_columns(types["spec"]) == {
            "type": "spec",
            "rows": 1,
            "findings": 2,
            "value": 1.5,
            "unique_share": 0.5,
            "leftover_rate": 0.0,
            "dispute_rate": 0.0,
            "unknown_outcomes": 0,
            "unweighted": 1,
            "unknown_finding_rows": 0,
            "unknown_cost_rows": 1,
        }

    def test_a_shared_finding_is_worth_its_weight_over_k(self, env):
        assert self.report(env)["spec"]["value"] == 1.5

    def test_leftover_carries_no_value(self, env):
        only_leftover = [
            dict(
                report_rows()[0],
                findings=[
                    {
                        "id": "c",
                        "severity": "hard",
                        "outcome": "leftover",
                        "partial": False,
                        "overlap": "unique",
                        "k": 1,
                    }
                ],
            )
        ]
        types = self.report(env, rows=only_leftover)
        assert types["standards"]["value"] == 0.0
        assert types["standards"]["leftover_rate"] == 1.0

    def test_a_moved_finding_carries_value_like_a_filed_one(self, env):
        moved = [
            dict(
                report_rows()[0],
                findings=[
                    {
                        "id": "m",
                        "severity": "hard",
                        "outcome": "moved",
                        "partial": False,
                        "overlap": "unique",
                        "k": 1,
                    }
                ],
            )
        ]
        types = self.report(env, rows=moved)
        assert types["standards"]["value"] == 3.0

    def test_disputed_carries_no_value(self, env):
        only_disputed = [
            dict(
                report_rows()[0],
                findings=[
                    {
                        "id": "d",
                        "severity": "hard",
                        "outcome": "disputed",
                        "partial": False,
                        "overlap": "unique",
                        "k": 1,
                    }
                ],
            )
        ]
        types = self.report(env, rows=only_disputed)
        assert types["standards"]["value"] == 0.0
        assert types["standards"]["dispute_rate"] == 1.0

    def test_markdown_table_and_mutation_note(self, env):
        ledger = env.tmp / "in.jsonl"
        write_jsonl(ledger, report_rows())
        result = env.run("report", "--ledger", ledger)
        assert result.returncode == 0, result.stderr
        lines = result.stdout.splitlines()
        # Only the leading cells: a column added or reordered after them is not this test's business.
        assert any(
            l.startswith(
                "| standards | 1 | 5 | 3.50 | 80.0% | 25.0% | 25.0% | 1 | 0 | 1 | 1 |"
            )
            for l in lines
        ), lines
        assert "Reviews before #1270 carry no mutation data" in result.stdout
        assert "No mutation rows" in result.stdout

    def test_mutation_note_only_when_no_mutation_rows(self, env):
        ledger = env.tmp / "in.jsonl"
        mut = dict(report_rows()[0], row_id="r8", type="worker-mutation")
        write_jsonl(ledger, [mut])
        result = env.run("report", "--ledger", ledger)
        assert result.returncode == 0, result.stderr
        assert "worker-mutation" in result.stdout, result.stdout
        assert "No mutation rows" not in result.stdout

    def test_the_removed_price_weight_and_split_flags_are_refused(self, env):
        ledger = env.tmp / "in.jsonl"
        write_jsonl(ledger, report_rows())
        for flag, arg in (("--prices", "p"), ("--weights", "w"), ("--split", "none")):
            result = env.run("report", "--ledger", ledger, flag, arg)
            assert result.returncode == 2, flag
            assert "unrecognized arguments" in result.stderr, flag

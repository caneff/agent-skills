"""Tests for review_ledger.py's report subcommand. Every test runs a subcommand's command line on a fixture tree and reads what
comes out: ledger rows, the review file, or the report. Nothing here calls the module's functions, and every run
points HOME at a temp dir so no default path can reach the real ~/.cache."""

import json

from review_ledger_support import PRICES, cost_rows, report_rows, write_jsonl


class TestCostReport:
    def report(self, env, prices=PRICES, *extra, fmt="json"):
        ledger = env.tmp / "in.jsonl"
        write_jsonl(ledger, cost_rows())
        args = ["report", "--ledger", ledger, "--format", fmt, *extra]
        if prices is not None:
            pf = env.tmp / "prices.json"
            pf.write_text(json.dumps(prices))
            args += ["--prices", pf]
        result = env.run(*args)
        assert result.returncode == 0, result.stderr
        if fmt != "json":
            return result.stdout
        out = json.loads(result.stdout)
        self.notes = out["notes"]
        return {t["type"]: t for t in out["types"]}

    def test_dollars_match_the_hand_computed_fixture(self, env):
        # A: 15 + 7.5 + 3.75 + 4.5 = 30.75.  B: 2 x 15 = 30.  D has no price, C no tokens.
        std = self.report(env)["standards"]
        assert std["dollars"] == 60.75
        assert std["tokens"] == {
            "input": 3_000_010,
            "output": 100_000,
            "cache_write": 200_000,
            "cache_read": 3_000_000,
        }
        assert std["wall_clock_seconds"] == 155
        # F: 3 + 15 = 18.
        assert self.report(env)["spec"]["dollars"] == 21.0  # plus H: 3

    def test_changing_a_price_changes_the_dollars(self, env):
        dearer = {**PRICES, "m-opus": {**PRICES["m-opus"], "input": 30}}
        # A: 30 + 7.5 + 3.75 + 4.5 = 45.75.  B: 60.
        assert self.report(env, dearer)["standards"]["dollars"] == 105.75

    def test_value_per_dollar_uses_only_rows_with_known_cost_and_findings(self, env):
        # A (3) + its over-engineering E (1) + B (1) over 60.75. C (unknown cost) and D (unpriced) are left out,
        # and so are their over-engineering rows E3 and E4: the OE cost is inside the standards dollars, so
        # its value belongs in the same numerator, and only when the standards row itself is counted.
        assert self.report(env)["standards"]["value_per_dollar"] == round(5 / 60.75, 4)
        # F: 3 / k=2 = 1.5 over 18 dollars; G has no cost, and H has cost but unknown findings.
        assert self.report(env)["spec"]["value_per_dollar"] == round(1.5 / 18, 4)

    def test_unknown_and_unpriced_rows_are_counted_never_averaged_as_zero(self, env):
        std = self.report(env)["standards"]
        assert (std["unknown_cost_rows"], std["unpriced_rows"]) == (1, 1)
        spec = self.report(env)["spec"]
        assert spec["unknown_cost_rows"] == 1

    def test_rows_on_an_unpriced_model_are_named_in_a_note(self, env):
        self.report(env)
        assert any(n.startswith("standards: 1 row(s)") for n in self.notes), self.notes

    def test_no_price_table_means_no_dollars_not_zero_dollars(self, env):
        std = self.report(env, None)["standards"]
        assert std["dollars"] is None
        assert std["value_per_dollar"] is None
        assert "n/a" in self.report(env, None, fmt="md")

    def test_over_engineering_cost_is_inside_standards(self, env):
        oe = self.report(env)["over-engineering"]
        assert oe["cost_note"] == "inside standards"
        assert oe["dollars"] is None
        assert oe["value_per_dollar"] is None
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
        for col in ("tokens", "wall clock", "dollars", "value per dollar"):
            assert col in head
        line = next(
            x for x in self.report(env, fmt="md").splitlines() if x.startswith("| spec")
        )
        assert "$21.00" in line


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

    def test_severity_weights_are_a_parameter(self, env):
        weights = env.tmp / "w.json"
        weights.write_text(json.dumps({"hard": 10, "judgement": 2}))
        types = self.report(env, "--weights", weights)
        # a hard fixed 10 + b judgement filed shared 2/2
        assert types["standards"]["value"] == 11.0
        assert types["spec"]["value"] == 5.0

    def test_overlap_split_divides_a_shared_finding_by_k(self, env):
        types = self.report(env)
        assert types["spec"]["value"] == 1.5  # hard 3 / k=2
        types = self.report(env, "--split", "none")
        assert types["spec"]["value"] == 3.0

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
        # `moved` is a valid finding that went onto an open ticket, the successor of `filed` for a finding that
        # needs its own design.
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

    def test_a_prices_file_that_is_not_an_object_fails_loud(self, env):
        ledger, prices = env.tmp / "in.jsonl", env.tmp / "p.json"
        write_jsonl(ledger, report_rows())
        prices.write_text("[1, 2]")
        result = env.run("report", "--ledger", ledger, "--prices", prices)
        assert result.returncode == 2

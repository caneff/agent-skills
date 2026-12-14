"""`review_ledger.py` refusing its input, with the message it says."""


def test_missing_ledger_fails_loud(env):
    result = env.run("report", "--ledger", env.tmp / "absent.jsonl")
    assert result.returncode != 0
    assert result.stderr.startswith("review_ledger: "), result.stderr

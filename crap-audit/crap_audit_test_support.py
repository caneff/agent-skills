# test-only: the crap-audit suites' shared assertion


def assert_findings_schema(findings):
    """The six required findings-schema fields, non-empty, on every row."""
    for finding in findings:
        for field in ("bucket", "file", "line", "category", "summary", "failure"):
            assert finding.get(field), finding
        assert finding["bucket"] in ("critical", "hotspot"), finding

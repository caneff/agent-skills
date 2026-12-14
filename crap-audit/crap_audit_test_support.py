"""What crap-audit's Python-path and TypeScript-path suites both assert with."""


def _assert_findings_schema(findings):
    """The six required findings-schema fields, non-empty, on every row —
    the one home both the Python-path and TS-path tests assert against."""
    for finding in findings:
        for field in ("bucket", "file", "line", "category", "summary", "failure"):
            assert finding.get(field), finding
        assert finding["bucket"] in ("critical", "hotspot")

"""Tests for error-handling's shell pass: shellcheck rows + the silence scan."""

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(__file__))
import shell_audit

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "sample.sh")
REL = "error-handling/fixtures/sample.sh"
# Captured from the pinned shellcheck: `shellcheck --norc -S style -f json1`
# over fixtures/sample.sh (fixtures/answer-key.md § Shell).
SHELLCHECK_JSON = json.dumps(
    {
        "comments": [
            {
                "file": REL,
                "line": 19,
                "level": "info",
                "code": 2086,
                "message": "Double quote to prevent globbing and word splitting.",
            }
        ]
    }
)


def key(rows):
    return sorted((r["line"], r["category"]) for r in rows)


def test_shellcheck_json_becomes_rows():
    (row,) = shell_audit.parse_shellcheck(SHELLCHECK_JSON)
    assert (row["file"], row["line"], row["category"]) == (REL, 19, "shellcheck")
    assert row["bucket"] == "fix"
    assert row["extra"]["codes"] == ["SC2086"]


def test_silence_scan_matches_the_answer_key():
    text = Path(FIXTURE).read_text(encoding="utf-8")
    rows = shell_audit.scan_silences(REL, text)
    assert key(rows) == [
        (1, "no-set-e"),
        (6, "or-true"),
        (11, "or-true"),
        (15, "no-pipefail"),
    ]


def test_devnull_stderr_is_recorded_on_the_same_row():
    rows = shell_audit.scan_silences(REL, "set -e\ncp a b 2>/dev/null || true\n")
    (row,) = rows
    assert row["category"] == "or-true"
    assert row["extra"]["codes"] == ["devnull-stderr", "or-true"]


def test_or_colon_counts_as_or_true():
    (row,) = shell_audit.scan_silences(REL, "set -e\nrm x || :\n")
    assert row["category"] == "or-true"


def test_devnull_alone_is_its_own_category():
    (row,) = shell_audit.scan_silences(REL, "set -e\nmake 2>/dev/null\n")
    assert row["category"] == "devnull-stderr"


@pytest.mark.parametrize(
    "header",
    ["set -e", "set -eu", "set -euo pipefail", "set -o errexit", "#!/bin/sh -e"],
)
def test_errexit_in_any_form_is_not_flagged(header):
    assert shell_audit.scan_silences(REL, f"{header}\ntrue\n") == []


def test_set_e_in_a_comment_or_string_does_not_count():
    text = '# set -e\necho "set -e"\n'
    assert key(shell_audit.scan_silences(REL, text)) == [(1, "no-set-e")]


def test_pipefail_clears_pipeline_findings_but_not_errexit():
    text = "set -o pipefail\nls | wc -l\n"
    assert key(shell_audit.scan_silences(REL, text)) == [(1, "no-set-e")]


def test_pipe_inside_quotes_or_a_comment_is_no_pipeline():
    text = "set -e\necho 'a|b' # x | y\n"
    assert shell_audit.scan_silences(REL, text) == []


def test_or_list_is_no_pipeline():
    text = "set -e\nfoo || bar\n"
    assert shell_audit.scan_silences(REL, text) == []


def fake_tool(tmp_path, body):
    path = tmp_path / "shellcheck"
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return str(path)


def test_real_shellcheck_reproduces_the_answer_key():
    binary = shell_audit.pinned_shellcheck()
    rows = shell_audit.run_shellcheck(
        binary, [REL], os.path.join(os.path.dirname(__file__), "..")
    )
    assert key(rows) == [(19, "shellcheck")]


@pytest.mark.parametrize(
    "body",
    [
        "echo '{\"comments\":[]}'; exit 2",  # could not run, yet printed a clean-looking answer
        "echo 'not json'; exit 1",  # findings promised, none readable
        "echo '{}'; exit 0",  # output without the comments key
    ],
)
def test_a_failing_tool_fails_the_audit_never_an_empty_list(tmp_path, body):
    with pytest.raises(shell_audit.AuditFailed):
        shell_audit.run_shellcheck(fake_tool(tmp_path, body), [REL], str(tmp_path))


def test_a_missing_binary_fails_the_audit(tmp_path):
    with pytest.raises(shell_audit.AuditFailed):
        shell_audit.run_shellcheck(str(tmp_path / "absent"), [REL], str(tmp_path))


def tracked_repo(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "a.sh").write_text("#!/bin/sh\nset -e\ncp a b || true\n")
    subprocess.run(["git", "-C", str(tmp_path), "add", "a.sh"], check=True)
    return str(tmp_path)


def test_cli_prints_rows_for_a_tracked_shell_file(tmp_path, capsys):
    root = tracked_repo(tmp_path)
    shell_audit.main(["shell_audit.py", root])
    rows = [json.loads(l) for l in capsys.readouterr().out.splitlines()]
    assert key(rows) == [(3, "or-true")]


def test_cli_exits_nonzero_when_the_tool_is_missing(tmp_path, monkeypatch, capsys):
    root = tracked_repo(tmp_path)
    monkeypatch.setenv("ERROR_HANDLING_SHELLCHECK", str(tmp_path / "absent"))
    with pytest.raises(SystemExit) as exc:
        shell_audit.main(["shell_audit.py", root])
    assert "shell pass failed" in str(exc.value.code)
    assert capsys.readouterr().out == ""

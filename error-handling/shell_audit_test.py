import json
import stat
import subprocess
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
import shell_audit

FIXTURE = HERE / "fixtures" / "sample.sh"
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
    text = FIXTURE.read_text(encoding="utf-8")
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
    text = '# set -e\necho "then set -e here"\n'
    assert key(shell_audit.scan_silences(REL, text)) == [(1, "no-set-e")]


def test_pipefail_clears_pipeline_findings_but_not_errexit():
    text = "set -o pipefail\nls | wc -l\n"
    assert key(shell_audit.scan_silences(REL, text)) == [(1, "no-set-e")]


def test_pipe_inside_quotes_or_a_comment_is_no_pipeline():
    text = "set -e\necho 'a|b' # x | y\n"
    assert shell_audit.scan_silences(REL, text) == []


def test_an_escaped_quote_in_a_dollar_quoted_string_hides_no_later_pipeline():
    text = "set -e\necho $'it\\'s'; ls | wc -l\n"
    assert key(shell_audit.scan_silences(REL, text)) == [(2, "no-pipefail")]


def test_a_pipe_inside_a_dollar_quoted_string_is_no_pipeline():
    text = "set -e\necho $'it\\'s | b'\n"
    assert shell_audit.scan_silences(REL, text) == []


def test_an_escaped_dollar_is_no_dollar_quote():
    text = "set -e\necho \\$'a\\'; ls | wc -l\n"
    assert key(shell_audit.scan_silences(REL, text)) == [(2, "no-pipefail")]


def test_a_quote_after_an_odd_dollar_run_is_a_plain_quote():
    text = "set -e\necho $$$'it\\'s'; ls | wc -l\n"
    assert key(shell_audit.scan_silences(REL, text)) == [(2, "no-pipefail")]


def test_or_list_is_no_pipeline():
    text = "set -e\nfoo || bar\n"
    assert shell_audit.scan_silences(REL, text) == []


def fake_tool(tmp_path, body):
    path = tmp_path / "shellcheck"
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return str(path)


def test_real_shellcheck_reproduces_the_answer_key(monkeypatch):
    monkeypatch.delenv("ERROR_HANDLING_SHELLCHECK", raising=False)
    binary = shell_audit.auditlib.python_tool(
        "shellcheck", "ERROR_HANDLING_SHELLCHECK"
    )
    rows = shell_audit.run_shellcheck(binary, [REL], str(HERE.parent))
    assert key(rows) == [(19, "shellcheck")]


@pytest.mark.parametrize(
    "body",
    [
        "echo '{\"comments\":[]}'; exit 2",  # could not run, yet printed a clean-looking answer
        "echo 'not json'; exit 1",  # findings promised, none readable
        "echo '{}'; exit 0",
    ],
)
def test_a_failing_tool_fails_the_audit_never_an_empty_list(tmp_path, body):
    with pytest.raises(shell_audit.AuditFailed):
        shell_audit.run_shellcheck(fake_tool(tmp_path, body), [REL], str(tmp_path))


def test_a_missing_binary_fails_the_audit(tmp_path):
    with pytest.raises(shell_audit.AuditFailed):
        shell_audit.run_shellcheck(str(tmp_path / "absent"), [REL], str(tmp_path))


def test_a_missing_pinned_shellcheck_fails_the_audit_naming_uv_sync(
    tmp_path, monkeypatch
):
    monkeypatch.delenv("ERROR_HANDLING_SHELLCHECK", raising=False)
    monkeypatch.setattr(shell_audit.auditlib, "SKILLS_ROOT", str(tmp_path / "none"))
    root = tracked_repo(tmp_path / "repo")
    with pytest.raises(SystemExit) as exc:
        shell_audit.main(["shell_audit.py", root])
    assert "uv sync" in str(exc.value.code)


def tracked_repo(tmp_path):
    tmp_path.mkdir(exist_ok=True)
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "a.sh").write_text("#!/bin/sh\nset -e\ncp a b || true\n")
    subprocess.run(["git", "-C", str(tmp_path), "add", "a.sh"], check=True)
    return str(tmp_path)


def test_cli_prints_rows_for_a_tracked_shell_file(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("ERROR_HANDLING_SHELLCHECK", raising=False)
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


def test_the_whole_pass_over_the_fixture_matches_the_answer_key(tmp_path, monkeypatch):
    monkeypatch.delenv("ERROR_HANDLING_SHELLCHECK", raising=False)
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "sample.sh").write_text(FIXTURE.read_text(encoding="utf-8"))
    subprocess.run(["git", "-C", str(tmp_path), "add", "."], check=True)
    rows = shell_audit.audit(str(tmp_path))
    assert [(r["file"], r["line"], r["category"]) for r in rows] == [
        ("sample.sh", 1, "no-set-e"),
        ("sample.sh", 6, "or-true"),
        ("sample.sh", 11, "or-true"),
        ("sample.sh", 15, "no-pipefail"),
        ("sample.sh", 19, "shellcheck"),
    ]


@pytest.mark.parametrize(
    "line",
    ['out="$(cmd 2>/dev/null || true)"', 'n="$(grep x f | wc -l)"'],
)
def test_a_silence_inside_a_quoted_command_substitution_is_read(line):
    assert shell_audit.scan_silences(REL, f"set -e\n{line}\n") != []


@pytest.mark.parametrize(
    "line", ["cmd >/dev/null 2>&1", "cmd &>/dev/null", "cmd >&/dev/null"]
)
def test_every_way_of_discarding_stderr_is_devnull_stderr(line):
    (row,) = shell_audit.scan_silences(REL, f"set -e\n{line}\n")
    assert row["category"] == "devnull-stderr"


def test_or_true_before_a_background_ampersand_counts():
    (row,) = shell_audit.scan_silences(REL, "set -e\nslow || true &\n")
    assert row["category"] == "or-true"


def test_a_tracked_path_that_is_no_regular_file_is_not_shell(tmp_path):
    root = tracked_repo(tmp_path)
    for name in ("gone", "gone.sh"):
        (tmp_path / name).write_text("#!/bin/sh\n")
        subprocess.run(["git", "-C", root, "add", name], check=True)
        (tmp_path / name).unlink()
    (tmp_path / "sub").mkdir()
    subprocess.run(["git", "-C", str(tmp_path / "sub"), "init", "-q"], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(tmp_path / "sub"),
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            "x",
        ],
        check=True,
    )
    subprocess.run(["git", "-C", root, "add", "sub"], check=True, capture_output=True)
    assert shell_audit.shell_files(root) == ["a.sh"]


def test_exit_2_says_some_files_could_not_be_processed(tmp_path):
    with pytest.raises(
        shell_audit.AuditFailed, match="could not process some of the files"
    ):
        shell_audit.run_shellcheck(
            fake_tool(tmp_path, "echo boom >&2; exit 2"), [REL], str(tmp_path)
        )


def test_a_shell_path_that_cannot_be_read_fails_the_audit_naming_it(tmp_path):
    root = tracked_repo(tmp_path)
    locked = tmp_path / "locked"
    locked.mkdir()
    (locked / "x.sh").write_text("echo hi\n")
    subprocess.run(["git", "-C", root, "add", "locked/x.sh"], check=True)
    locked.chmod(0)
    try:
        with pytest.raises(shell_audit.AuditFailed, match=r"locked/x\.sh"):
            shell_audit.shell_files(root)
    finally:
        locked.chmod(0o755)


def test_shell_files_sees_tracked_github_scripts(tmp_path):
    (tmp_path / ".github" / "scripts").mkdir(parents=True)
    (tmp_path / ".github" / "scripts" / "x.sh").write_text("echo hi\n")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(
        ["git", "-C", str(tmp_path), "add", ".github/scripts/x.sh"], check=True
    )
    assert shell_audit.shell_files(str(tmp_path)) == [".github/scripts/x.sh"]

"""Tests for ci-downloads' check-by-eye list of quoted download commands
(#2614). The helpers are audit_test's."""

import json

import pytest
from audit_test import _findings, _gate, _repo, _run, _steps

HEADING = "quoted command, check by eye:"


def _by_eye(result):
    """The lines under the check-by-eye heading, and the lines above it."""
    head, _, tail = result.stdout.partition(HEADING + "\n")
    return tail.splitlines(), head.splitlines()


def test_a_quoted_command_is_listed_by_eye_and_is_no_finding(tmp_path):
    path = _gate(tmp_path, "tests/all.sh", "printf '%s\\n' \"uvx ruff check src\"\n")
    result = _run(path)
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert _by_eye(result) == ([f"{path}:1: uvx ruff check src"], []), result.stdout


def test_a_quoted_command_is_listed_apart_from_a_confirmed_finding(tmp_path):
    path = _gate(tmp_path, "tests/all.sh", "uvx ruff\nprintf '%s\\n' 'uvx black'\n")
    result = _run(path)
    listed, findings = _by_eye(result)
    assert result.returncode == 1, result.stderr
    assert "Traceback" not in result.stderr, result.stderr
    assert listed == [f"{path}:2: uvx black"], result.stdout
    assert [f.split(": ")[0] for f in findings] == [f"{path}:1"], result.stdout


def test_a_command_named_inside_a_message_is_not_listed(tmp_path):
    command = "echo \"run 'npx playwright install chromium' first\""
    path = _repo(tmp_path, _steps(f"- run: |\n    {command}"))
    result = _run(path)
    assert (result.returncode, result.stdout) == (0, ""), result.stderr


def test_a_quoted_command_of_its_own_is_listed_beside_a_message(tmp_path):
    command = "echo run 'npx playwright install chromium' first"
    path = _repo(tmp_path, _steps(f"- run: |\n    {command}"))
    result = _run(path)
    assert result.returncode == 0, result.stderr
    line = _line(path, "npx playwright")
    assert _by_eye(result)[0] == [f"{path}:{line}: npx playwright install chromium"]


def test_a_quoted_npx_of_a_listed_package_is_not_listed(tmp_path):
    path = _gate(tmp_path, "tests/all.sh", 'printf "%s\\n" "npx standard"\n')
    (tmp_path / "package.json").write_text(
        json.dumps({"devDependencies": {"standard": "^17"}}), encoding="utf-8"
    )
    result = _run(path)
    assert (result.returncode, result.stdout) == (0, ""), result.stderr


@pytest.mark.parametrize(
    "text",
    [
        'echo "uvx" ruff',
        'echo "x uvx ruff"',
        'echo "uvx ruff"x',
        'echo uvx" ruff"',
        'echo "$(echo hi)" uvx ruff',
    ],
)
def test_only_a_string_that_is_a_whole_word_is_listed(tmp_path, text):
    path = _gate(tmp_path, "tests/all.sh", text + "\n")
    result = _run(path)
    assert (result.returncode, result.stdout) == (0, ""), result.stderr


def test_a_quoted_command_is_not_repeated_when_the_command_is_the_finding(tmp_path):
    path = _repo(tmp_path, _steps('- run: |\n    "wget" https://x.test/a'))
    result = _run(path)
    assert result.returncode == 1, result.stderr
    assert "Traceback" not in result.stderr, result.stderr
    assert HEADING not in result.stdout, result.stdout
    assert len(_findings(result)) == 1, result.stdout


def test_a_quoted_command_in_a_ci_step_is_listed_by_eye(tmp_path):
    path = _repo(
        tmp_path,
        _steps("- run: |\n    printf '%s\\n' 'pip install ruff'\n    echo hi"),
    )
    result = _run(path)
    assert result.returncode == 0, result.stderr
    assert _by_eye(result)[0] == [
        f"{path}:{_line(path, 'pip install')}: pip install ruff"
    ]


def test_a_quoted_uvx_in_a_ci_step_is_not_listed(tmp_path):
    path = _repo(tmp_path, _steps("- run: |\n    printf '%s\\n' 'uvx ruff'"))
    result = _run(path)
    assert (result.returncode, result.stdout) == (0, ""), result.stderr


def _line(path, needle):
    return next(n for n, t in enumerate(path.read_text().split("\n"), 1) if needle in t)


@pytest.mark.parametrize(
    "text",
    [
        'CMD="uvx ruff check src"',
        "CMD='uvx ruff check src'",
        'local cmd="uvx ruff check src"',
        'export CMD+="uvx ruff check src"',
        'suites=("uvx ruff check src")',
    ],
)
def test_a_command_kept_in_a_variable_is_listed(tmp_path, text):
    path = _gate(tmp_path, "tests/all.sh", text + "\n")
    result = _run(path)
    assert result.returncode == 0, result.stderr
    assert _by_eye(result)[0] == [f"{path}:1: uvx ruff check src"], result.stdout


@pytest.mark.parametrize(
    "text",
    [
        'echo "$(tput bold)uvx ruff"',
        'CMD="$(date) uvx ruff"',
        'CMD="uvx $(echo ruff)"',
        'CMD=x"uvx ruff"',
    ],
)
def test_a_string_the_text_does_not_show_whole_is_not_listed(tmp_path, text):
    path = _gate(tmp_path, "tests/all.sh", text + "\n")
    result = _run(path)
    assert (result.returncode, result.stdout) == (0, ""), result.stderr


def test_a_bare_marker_is_said_once_beside_a_quoted_command(tmp_path):
    path = _gate(tmp_path, "tests/all.sh", 'echo "uvx ruff"  # ci-download-ok\n')
    result = _run(path)
    listed = _by_eye(result)[0]
    assert result.returncode == 1, result.stderr
    assert "Traceback" not in result.stderr, result.stderr
    assert result.stdout.count("gives no reason") == 1, result.stdout
    assert "gives no reason" not in "".join(listed), result.stdout


def test_run_mode_writes_a_check_by_eye_row_and_no_unguarded_row(tmp_path):
    _gate(tmp_path, "tests/all.sh", "printf '%s\\n' \"uvx ruff check src\"\n")
    result = _run("--run", tmp_path)
    assert result.returncode == 0, result.stderr
    (row,) = map(json.loads, result.stdout.splitlines())
    assert (row["bucket"], row["category"], row["file"], row["line"]) == (
        "check-by-eye",
        "quoted-command",
        "tests/all.sh",
        1,
    )
    assert row["summary"] == "uvx ruff check src"

"""Class check (#2653): a run on main that could not run, or said nothing, is never evidence
about main. Every such way through `main_red.compare`, the call drain makes, reads
`main not checked:`, blames no side and leaves the main-failed flag unset.
"""

import drain_seam
import fixture_identity
import main_red
import pytest
import shellcmd

PR_TEXT = "FAIL new break\n"


def git(repo, *args):
    return shellcmd.git(list(args), cwd=repo).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    """`(root, main, head)`: a PR that adds `only_pr.py`."""
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q")
    fixture_identity.configure(str(root), str(tmp_path))
    git(root, "commit", "-q", "--allow-empty", "-m", "main")
    main = git(root, "rev-parse", "HEAD")
    (root / "only_pr.py").write_text("raise SystemExit(1)\n")
    git(root, "add", "only_pr.py")
    git(root, "commit", "-q", "-m", "pr")
    main_red._RUNS.clear()
    return str(root), main, git(root, "rev-parse", "HEAD")


def compare(repo, tmp_path, command, pr_text=PR_TEXT, main=None, timeout=60):
    root, base, head = repo
    log = str(tmp_path / "main.log")
    return main_red.compare(root, main or base, head, command, pr_text, log, timeout)


def assert_no_answer(found):
    line, on_main, only_pr, main_failed = found
    assert line.startswith("main not checked: "), line
    assert (on_main, only_pr, main_failed) == ([], [], False), found


@pytest.mark.parametrize(
    "command",
    [
        "exit 1",
        "echo Traceback; exit 1",
        "python3 only_pr.py",  # exit 2: the script only the PR adds
        "exit 75",
        "echo 'FAIL new break'; exit 75",
        "exit 126",
        "exit 127",
        "echo 'FAIL new break'; exit 127",
        "kill -KILL $$",
    ],
)
@pytest.mark.parametrize("pr_text", [PR_TEXT, "no names here\n"])
def test_a_main_run_that_could_not_run_or_said_nothing_is_no_answer(
    repo, tmp_path, command, pr_text
):
    assert_no_answer(compare(repo, tmp_path, command, pr_text))


def test_a_non_zero_run_with_no_result_line_says_main_may_be_red(repo, tmp_path):
    # pytest prints `FAILED x`, not `FAIL x`: its red main must not go quiet
    line, *_ = compare(repo, tmp_path, "echo 'FAILED t.py::t'; exit 1")
    assert "main may be red" in line, line


def test_a_case_indented_under_its_suite_is_still_a_name(repo, tmp_path):
    # `tests/all.sh` indents a failing suite's output (#3248): a case the PR
    # breaks in a suite already red on main must still be named as the PR's
    main = "printf 'FAIL s\\n  FAIL old\\n  PASS new\\n  PASS deeper\\n'; exit 1"
    pr_text = "FAIL s\n  FAIL old\n  FAIL new\n    FAIL deeper\n"
    _, on_main, only_pr, _ = compare(repo, tmp_path, main, pr_text)
    assert (on_main, only_pr) == (["s", "old"], ["new"])


def test_a_main_run_past_the_wall_clock_is_no_answer(repo, tmp_path):
    assert_no_answer(compare(repo, tmp_path, "sleep 30", timeout=1))


def test_a_main_run_that_could_not_be_made_is_no_answer(repo, tmp_path):
    assert_no_answer(compare(repo, tmp_path, "true", main="0" * 40))


def test_a_red_log_that_cannot_be_read_is_no_answer(tmp_path):
    found = drain_seam.against_main(None, str(tmp_path / "absent.log"), "h", "m")
    (line,) = found  # no names and no flag: `SeamRed`'s defaults stand
    assert line.startswith("main not checked: "), line


@pytest.mark.parametrize(
    "command", ["echo 'FAIL lint'; exit 1", "echo 'PASS lint'; exit 1"]
)
def test_a_red_main_run_that_reported_a_result_sets_the_flag(repo, tmp_path, command):
    line, *_, main_failed = compare(repo, tmp_path, command)
    assert main_failed and "main not checked" not in line, line


def test_a_passing_tests_indented_sample_line_is_no_failure():
    # #3300: unit tests print `  FAIL <name>` as sample output while passing
    text = "  FAIL 1c back: blank board box\nok 1\nFAIL  capture sentinel\n"
    assert main_red.results(text) == (["capture sentinel"], [])


def test_a_log_whose_only_fail_line_is_a_samples_names_no_failure():
    assert main_red.results("ok\n  FAIL 1c back: x\nok\n") == ([], [])


def test_a_failing_suites_cases_follow_its_note_line():
    # `tests/all.sh` prints a note at the left edge between the label and the cases
    text = "FAIL s\ntests/all.sh: exited with status 1\n  FAIL old\n  PASS new\n"
    assert main_red.results(text) == (["s", "old"], ["new"])


def test_the_cases_of_a_failing_suite_end_with_the_next_result_line():
    text = "FAIL s\n  FAIL old\nPASS t\n  FAIL sample\n"
    assert main_red.results(text) == (["s", "old"], ["t"])

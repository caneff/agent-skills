import importlib.util
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
spec = importlib.util.spec_from_file_location(
    "git_guard_read", HERE / "git-guard-read.py"
)
reader = importlib.util.module_from_spec(spec)
spec.loader.exec_module(reader)


def walked(command):
    fields = reader.walk(command, reader.changes_directory)
    if fields[0].startswith("X"):
        return fields[0][1:]
    assert fields[-1] == "OK"
    pairs = fields[:-1]
    return [(pairs[i][1:], pairs[i + 1][1:]) for i in range(0, len(pairs), 2)]


@pytest.fixture
def dirs(tmp_path, monkeypatch):
    for name in ("a", "b"):
        (tmp_path / name).mkdir()
    monkeypatch.setenv("HOME", str(tmp_path))
    return tmp_path


@pytest.mark.parametrize("sep", [" && ", "; ", "\n"])
def test_a_leading_cd_sets_the_directory_after_any_accepted_separator(dirs, sep):
    got = walked(f"cd {dirs}/a{sep}git push origin main")
    assert got == [(f"{dirs}/a", "git push origin main")]


def test_a_cd_after_other_commands_sets_the_directory(dirs):
    got = walked(f"tail f; cd {dirs}/a && git add -A && git commit -m x && git push")
    assert got == [(f"{dirs}/a", "git push")]


def test_each_statement_is_placed_in_the_directory_current_at_its_position(dirs):
    got = walked(f"git push; cd {dirs}/a && git push; cd {dirs}/b; git push")
    assert [d for d, _ in got] == ["", f"{dirs}/a", f"{dirs}/b"]


def test_tilde_cd_expands_from_home_and_a_quoted_tilde_does_not(dirs):
    assert walked("cd ~/a && git push") == [(f"{dirs}/a", "git push")]
    assert walked("cd '~/a' && git push").startswith("a cd")


def test_a_push_in_a_substitution_runs_where_its_statement_does(dirs):
    got = walked(f"cd {dirs}/a; x=$(git push)")
    assert got == [(f"{dirs}/a", "git push")]


@pytest.mark.parametrize(
    "command",
    [
        "(cd {a} && git push)",
        "if true; then cd {a}; git push; fi",
        "for i in 1; do cd {a}; git push; done",
        "f() { cd {a}; }; f; git push",
        "true || cd {a}; git push",
        "false && cd {a}; git push",
        "cd {a} || exit 1; git push",
        "cd {a} | cat; git push",
        "cd {a} & git push",
        "pushd {a}; git push",
        "cd {a}/../b; git push",
        "cd $HOME; git push",
        "cd $(pwd); git push",
        "cd {a}/nosuch; git push",
        "cd a; git push",
        "bash -c 'cd {a}; git push'",
        "echo $(cd {a}; git push)",
        "case x in x) cd {a};; esac; git push",
        "if true\nthen\ncd {a}\ngit push\nfi",
        "for i in 1\ndo\ncd {a}\ngit push\ndone",
        "eval 'git push'",  # a command in text the walk does not place
        "echo hi > $(git push)",
    ],
)
def test_other_cds_are_refused(dirs, command):
    got = walked(command.replace("{a}", str(dirs / "a")))
    assert isinstance(got, str), got


def test_a_cd_after_a_cd_or_an_assignment_that_cannot_fail_is_unconditional(dirs):
    got = walked(f"cd {dirs}/a && cd {dirs}/b && git push")
    assert got == [(f"{dirs}/b", "git push")]


@pytest.mark.parametrize(
    "wrapper", ["setsid", "flock /tmp/x", "sudo -E", "time -p", "taskset 1", "doas"]
)
def test_a_wrapper_the_walk_does_not_unwrap_still_places_the_command(dirs, wrapper):
    got = walked(f"cd {dirs}/a; {wrapper} git push origin main")
    assert got == [(f"{dirs}/a", f"{wrapper} git push origin main")]
    assert walked(f"cd {dirs}/a; {wrapper} gh pr create --title t")[0][0] == f"{dirs}/a"


def test_no_interesting_command_means_nothing_to_judge_whatever_the_cds(dirs):
    assert walked("(cd /nowhere && echo hi)") == []


def test_a_literal_assignment_resolves_the_dash_c_and_repo_values(dirs):
    got = walked(f"W={dirs}/a; git -C $W push origin main")
    assert got == [("", f"git -C {dirs}/a push origin main")]
    got = walked("R=caneff/x; gh pr create --repo ${R} --title t")
    assert got == [("", "gh pr create --repo caneff/x --title t")]
    got = walked("R=caneff/x; gh pr create --repo=$R")
    assert got == [("", "gh pr create --repo=caneff/x")]


def test_a_reassigned_literal_resolves_to_the_value_current_at_the_use(dirs):
    assert walked("W=/a; W=/b; git -C $W push") == [("", "git -C /b push")]


@pytest.mark.parametrize(
    "command",
    [
        "W=/a; read W; git -C $W push",
        "W=/a; for W in /x; do git -C $W push; done",
        "W=/a; { W=/z; }; git -C $W push",
        "W=$(pwd); git -C $W push",
        "W=/a/../b; git -C $W push",
        "git -C $W push",
        "true && W=/a; git -C $W push",
        "W=/a; f() { git -C $W push; }; f",
        "W=/a; declare -n r=W; r=/z; git -C $W push",  # a nameref
        "f() { W=/z; }; W=/a; f; git -C $W push",
    ],
)
def test_an_unresolvable_variable_stays_a_dollar_word_or_is_refused(dirs, command):
    got = walked(command)
    # `all` of an empty list is true: a walk that dropped the push would pass.
    assert isinstance(got, str) or (got and all("$W" in source for _, source in got)), (
        got
    )

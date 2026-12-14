"""`pr_settle.py`'s command line against a fake `gh`: the exit status and printed
line are the contract both callers (`drain`, `implement/references/merge.md`)
read."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import pr_settle
from pr_settle_merge_test import BASE
from pr_settle_test import (
    EARLY,
    LATE,
    SHA,
    WF_PR,
    WF_PUSH,
    run_check,
    timed_run,
    view,
)

FAKE_GH = r"""#!/usr/bin/env python3
import json, os, sys
st_path = os.environ["FAKE_STATE"]
st = json.load(open(st_path))
a = sys.argv[1:]
if a[:2] == ["api", "user"]:
    if st.get("login") is None:
        sys.stderr.write("gh: not logged in\n"); sys.exit(1)
    print(st["login"])
elif a[:1] == ["api"] and a[-1].endswith("contents/.github/workflows"):
    if st.get("workflows") is None:
        sys.stderr.write("gh: Not Found (HTTP 404)\n"); sys.exit(1)
    print(json.dumps([{"type": "file", "name": "ci.yml", "path": ".github/workflows/ci.yml"}]))
elif a[:1] == ["api"] and a[-1].startswith("repos/") and a[-1].count("/") == 2:
    print(json.dumps({"full_name": a[-1][6:]}))
elif a[:1] == ["api"] and a[-1].endswith("contents/.github/workflows/ci.yml"):
    print(st["workflows"])
elif a[:2] == ["pr", "view"]:
    reads = st["views"]
    v = reads[min(st["n"], len(reads) - 1)]
    st["n"] += 1
    json.dump(st, open(st_path, "w"))
    print(json.dumps(v))
elif a[:2] == ["pr", "merge"]:
    st.setdefault("merge_calls", []).append(a)
    code, text = st["merge"][min(len(st["merge_calls"]), len(st["merge"])) - 1]
    json.dump(st, open(st_path, "w"))
    sys.stderr.write(text)
    sys.exit(code)
else:
    sys.exit(2)
"""


@pytest.fixture
def cli(tmp_path):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    gh = bindir / "gh"
    gh.write_text(FAKE_GH)
    gh.chmod(0o755)
    state = tmp_path / "state.json"

    def call(
        views, merge=((0, ""),), *args, login="o", pr="7", repo="o/r", workflows=None
    ):
        state.write_text(
            json.dumps(
                {
                    "n": 0,
                    "views": views,
                    "merge": merge,
                    "login": login,
                    "workflows": workflows,
                }
            )
        )
        env = dict(
            os.environ,
            PATH=f"{bindir}:{os.environ['PATH']}",
            FAKE_STATE=str(state),
            PR_SETTLE_POLL="0",
        )
        r = subprocess.run(
            [
                sys.executable,
                str(HERE / "pr_settle.py"),
                pr,
                "--repo",
                repo,
                *args,
            ],
            capture_output=True,
            text=True,
            env=env,
        )
        return r, json.loads(state.read_text())

    return call


def test_cli_prints_draft_state_and_head_and_exits_zero_on_clean(cli):
    r, _ = cli([view("UNKNOWN"), view("CLEAN")])
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == f"draft=false state=CLEAN head={SHA}"


def test_cli_exits_non_zero_on_a_failed_check_and_still_prints_the_line(cli):
    r, _ = cli([view("UNSTABLE", checks=[run_check("COMPLETED", "FAILURE", "check")])])
    assert r.returncode == 1
    assert r.stdout.strip() == f"draft=false state=UNSTABLE head={SHA}"
    assert "check" in r.stderr


def test_cli_merge_squashes_at_the_head(cli):
    r, st = cli([view("CLEAN")], ((0, ""),), "--head", SHA, "--merge")
    assert r.returncode == 0, r.stderr
    call = st["merge_calls"][0]
    assert call[:3] == ["pr", "merge", "7"] and "--squash" in call
    assert call[call.index("--match-head-commit") + 1] == SHA
    assert call[call.index("--repo") + 1] == "o/r"


def test_cli_merge_retries_base_modified(cli):
    r, st = cli([view("CLEAN")], (BASE, (0, "")), "--head", SHA, "--merge")
    assert r.returncode == 0, r.stderr
    assert len(st["merge_calls"]) == 2


def test_cli_without_merge_still_refuses_a_moved_head(cli):
    r, _ = cli([view("CLEAN", head="b" * 40)], ((0, ""),), "--head", SHA)
    assert r.returncode == 1 and "head moved" in r.stderr
    assert "Traceback" not in r.stderr, r.stderr


def test_cli_merge_takes_only_a_pr_number(cli):
    r, st = cli(
        [view("CLEAN")],
        ((0, ""),),
        "--head",
        SHA,
        "--merge",
        pr="https://github.com/other/x/pull/3",
    )
    assert r.returncode == 2 and "merge_calls" not in st


def test_cli_merge_takes_only_an_owner_slash_name_repo(cli):
    r, st = cli(
        [view("CLEAN")], ((0, ""),), "--head", SHA, "--merge", repo="github.com/o/r"
    )
    assert (
        r.returncode == 1
        and "merge_calls" not in st
        and r.stderr.startswith("pr-settle: 7: refusing")
    )


def test_cli_merge_needs_head(cli):
    r, st = cli([view("CLEAN")], ((0, ""),), "--merge")
    assert r.returncode == 2 and "merge_calls" not in st


def test_cli_accepts_clean_with_no_check_when_the_repo_has_no_workflows(cli):
    r, _ = cli([view("CLEAN")])
    assert r.returncode == 0, r.stderr


def test_cli_accepts_clean_with_no_check_when_the_workflows_do_not_run_on_pull_request(
    cli,
):
    r, _ = cli([view("CLEAN")], workflows=WF_PUSH)
    assert r.returncode == 0, r.stderr


def test_cli_waits_for_a_check_to_register_in_a_pull_request_repo(cli):
    r, st = cli([view("CLEAN"), view("CLEAN", checks=[run_check()])], workflows=WF_PR)
    assert r.returncode == 0, r.stderr
    assert st["n"] == 2


def test_cli_merge_waits_for_a_check_to_register_in_a_pull_request_repo(cli):
    r, st = cli(
        [view("CLEAN"), view("CLEAN", checks=[run_check()])],
        ((0, ""),),
        "--merge",
        "--head",
        SHA,
        workflows=WF_PR,
    )
    assert r.returncode == 0, r.stderr
    assert st["n"] >= 2 and len(st["merge_calls"]) == 1


def test_cli_exits_with_the_pending_code_when_checks_outlast_the_limit(cli):
    running = view("UNSTABLE", checks=[run_check("IN_PROGRESS", "", "gate")])
    r, _ = cli([running], ((0, ""),), "--checks-seconds", "0.001")
    assert r.returncode == pr_settle.PENDING_EXIT == 3, r.stderr
    assert r.stdout.strip() == f"draft=false state=UNSTABLE head={SHA}"
    assert "gate" in r.stderr and "pending" in r.stderr


def test_cli_merge_exits_with_the_pending_code_too(cli):
    running = view("UNSTABLE", checks=[run_check("IN_PROGRESS", "", "gate")])
    r, st = cli(
        [running], ((0, ""),), "--merge", "--head", SHA, "--checks-seconds", "0.001"
    )
    assert r.returncode == pr_settle.PENDING_EXIT, r.stderr
    assert "merge_calls" not in st


def test_cli_a_failed_check_keeps_exit_one_beside_the_pending_code(cli):
    r, _ = cli(
        [view("UNSTABLE", checks=[run_check("COMPLETED", "FAILURE", "c")])],
        ((0, ""),),
        "--checks-seconds",
        "0.001",
    )
    assert r.returncode == 1 and r.stderr.startswith("pr-settle: 7: has a failed")


@pytest.mark.parametrize("bad", ["nan", "-5", "0", "inf", "soon"])
def test_cli_refuses_a_checks_limit_that_is_not_a_finite_positive_number(cli, bad):
    running = view("UNSTABLE", checks=[run_check("IN_PROGRESS", "", "gate")])
    r, _ = cli([running], ((0, ""),), "--checks-seconds", bad)
    assert r.returncode == 2, r.stderr
    assert "--checks-seconds" in r.stderr


def test_cli_passes_a_cancelled_run_superseded_by_a_passing_one(cli):
    rollup = [timed_run("CANCELLED", EARLY), timed_run("SUCCESS", LATE)]
    r, _ = cli([view("CLEAN", checks=rollup)], ((0, ""),))
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == f"draft=false state=CLEAN head={SHA}"


def test_cli_fails_on_a_cancelled_run_with_no_passing_twin(cli):
    r, _ = cli([view("UNSTABLE", checks=[timed_run("CANCELLED", EARLY)])], ((0, ""),))
    assert r.returncode == 1
    assert "Traceback" not in r.stderr, r.stderr
    assert "has a failed check: gate" in r.stderr


def test_cli_merge_of_a_one_way_pr_exits_four_and_merges_nothing(cli):
    r, st = cli([view(body="Closes #1")], ((0, ""),), "--head", SHA, "--merge")
    assert r.returncode == pr_settle.ONE_WAY_EXIT == 4, r.stderr
    assert "one-way door" in r.stderr and not st.get("merge_calls")


def test_cli_without_merge_does_not_judge_the_door(cli):
    r, _ = cli([view(body="Closes #1")])
    assert r.returncode == 0, r.stderr

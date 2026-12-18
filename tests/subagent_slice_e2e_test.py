"""End-to-end test for a spec-run slice worked by a background subagent.

One subagent slice's life through the run file, which is the one record every
reader of a slice shares, in a throwaway checkout with the run cache under
`SPEC_RUN_CACHE_DIR` and a fake HOME for the hook's settings:

- `runfile.py clump` registers a slice whose workspace is the isolation
  worktree Claude Code made for it (`.claude/worktrees/agent-<id>`) as a
  **subagent** clump, beside an ordinary pane clump, and refuses another
  agent's worktree;
- `runfile.py resume` lists it under "resume by `SendMessage` to the agent
  id", apart from the pane worker it re-announces to;
- `loop.sweep` reports it `not probed` and never asks herdr for it;
- `drain_worker.subagent_trees` finds its worktree for each of its tickets, so
  `slices_working` can look for live work there;
- the named-ask hook, fed a `PreToolUse` event carrying that agent id and an
  ask-gated command, answers `ask` naming the slice's tickets and run id, and
  answers nothing for the main session's call;
- a plain ticket's worker is registered the same way in a run file of its own,
  started by the dispatching session outside any spec run, and every reader
  above reads it (`test_a_plain_worker_in_its_own_run_file_is_read_by_every_reader`);
- `runfile.py resume` with no run id lists the plain worker from the repo's
  run files, which is how a compacted or resumed session finds its workers;
- once the slice lands, resume, the sweep and drain all drop it.

Not driven here, though the same `bash tests/all.sh` runs them:
`implement-dispatch --subagent` and `merge-cleanup --unlock-agent` are the
Rust lane's, each driven through its own CLI by
`flow/lane/tests/implement_dispatch/` and
`flow/lane/tests/merge_cleanup/`. They meet this test's chain
at the run file only through the controller's own steps (the `Agent` call
between the prep and `runfile.py clump`), which no test can drive.

What a green run does NOT cover (the seam is blind to it):
- Claude Code itself: that the `Agent` call makes the `agent-<id>` worktree,
  that the hook's `ask` reason reaches the permission prompt, and that a
  subagent resumes after `claude --resume`. Those are checked by opening the
  real thing (Chris, 2026-12-10, after #2402);
- whether a controller or a slice worker follows the prose in
  `implement-spec/SKILL.md` and `implement/SKILL.md`.
"""

import json
import os
import subprocess
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "implement-spec"))
sys.path.insert(0, str(ROOT / "drain"))
import drain_worker
import fixture_identity
import loop
import runfile

RUNFILE = ROOT / "implement-spec" / "runfile.py"
HOOK = ROOT / "flow" / "claude" / "hooks" / "name-slice-ask.sh"
RUN = "spec-7-run"
AGENT = "a1b2c3d4e5f6"
ASK_RULE = "Bash(taskkill*obs64*)"
ASK_COMMAND = "taskkill.exe /IM obs64-canary-none.exe"


@pytest.fixture
def life(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(fixture_identity.env())
    env["SPEC_RUN_CACHE_DIR"] = str(tmp_path / "cache")
    env["HOME"] = str(tmp_path / "home")
    settings = tmp_path / "home" / ".claude" / "settings.json"
    settings.parent.mkdir(parents=True)
    settings.write_text(json.dumps({"permissions": {"ask": [ASK_RULE]}}))

    def git(*args):
        return subprocess.run(
            ["git", "-C", str(repo), *args],
            env=env,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    repo.mkdir()
    git("init", "-q", "-b", "main")
    git("commit", "-q", "--allow-empty", "-m", "root")
    tree = repo / ".claude" / "worktrees" / f"agent-{AGENT}"
    git("worktree", "add", "-q", "--detach", str(tree))
    monkeypatch.setenv("SPEC_RUN_CACHE_DIR", env["SPEC_RUN_CACHE_DIR"])

    def cli(*args, ok=True):
        done = subprocess.run(
            [sys.executable, str(RUNFILE), *args],
            env=env,
            capture_output=True,
            text=True,
        )
        assert (done.returncode == 0) == ok, done.stdout + done.stderr
        return done.stdout + done.stderr

    def hook(event):
        return subprocess.run(
            ["bash", str(HOOK)],
            input=json.dumps(event),
            env=env,
            capture_output=True,
            text=True,
            check=True,
        ).stdout

    cli("start", RUN, "--slots", "3", "--controller", "ctl", "--repo", str(repo))
    return types.SimpleNamespace(
        repo=repo, tree=tree, cli=cli, hook=hook, sha=git("rev-parse", "HEAD")
    )


def clumps():
    return runfile.load(RUN, runfile.env_root())["clumps"]


def test_a_subagent_slice_is_read_the_same_way_by_every_reader(life):
    pane = life.repo / ".claude" / "worktrees" / "implement-9"
    life.cli(
        "clump",
        RUN,
        "--tickets",
        "7,8",
        "--workspace",
        str(life.tree),
        "--agent",
        AGENT,
    )
    life.cli(
        "clump", RUN, "--tickets", "9", "--workspace", str(pane), "--agent", "skills-9"
    )
    refused = life.cli(
        "clump",
        RUN,
        "--tickets",
        "10",
        "--workspace",
        str(life.tree),
        "--agent",
        "someone-else",
        ok=False,
    )
    assert "not of agent 'someone-else'" in refused

    shown = life.cli("show", RUN)
    assert f"subagent {AGENT}" in shown
    assert "pane skills-9" in shown

    resumed = life.cli("resume", RUN, "--live", "skills-9", "--controller", "ctl")
    lines = resumed.splitlines()
    header = lines.index("resume by `SendMessage` to the agent id:")
    assert any(AGENT in line for line in lines[header + 1 :])
    assert not any(AGENT in line for line in lines[:header])
    assert any(line.startswith("re-announce  skills-9") for line in lines)

    asked = []

    def get(agent, timeout):
        asked.append(agent)
        return {"result": {"agent": {"agent_status": "working"}}}

    verdicts = {r["agent"]: r["verdict"] for r in loop.sweep(clumps(), get)["workers"]}
    assert verdicts[AGENT] == "not probed"
    assert AGENT not in asked

    trees, settled, unread = drain_worker.subagent_trees(
        types.SimpleNamespace(root=str(life.repo))
    )
    assert unread is None
    assert trees == {7: [str(life.tree)], 8: [str(life.tree)]}
    assert settled == set()

    out = json.loads(
        life.hook(
            {
                "agent_id": AGENT,
                "tool_name": "Bash",
                "tool_input": {"command": ASK_COMMAND},
            }
        )
    )
    decision = out["hookSpecificOutput"]
    assert decision["permissionDecision"] == "ask"
    assert f"worker #7 #8 of run {RUN}" in decision["permissionDecisionReason"]
    assert ASK_RULE in decision["permissionDecisionReason"]
    assert (
        life.hook({"tool_name": "Bash", "tool_input": {"command": ASK_COMMAND}}) == ""
    )

    life.cli("land", RUN, "--clump", "7", "--sha", life.sha)
    resumed = life.cli("resume", RUN, "--live", "skills-9", "--controller", "ctl")
    assert "resume by `SendMessage`" not in resumed
    assert AGENT not in [r["agent"] for r in loop.sweep(clumps(), get)["workers"]]
    trees, settled, _ = drain_worker.subagent_trees(
        types.SimpleNamespace(root=str(life.repo))
    )
    assert trees == {}
    assert settled == {7, 8}


def test_a_plain_worker_in_its_own_run_file_is_read_by_every_reader(life):
    plain_run = "plain-2905-run"
    plain_agent = "f6e5d4c3b2a1"
    tree = life.repo / ".claude" / "worktrees" / f"agent-{plain_agent}"
    subprocess.run(
        ["git", "-C", str(life.repo), "worktree", "add", "-q", "--detach", str(tree)],
        check=True,
        capture_output=True,
        env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        | fixture_identity.env(),
    )
    life.cli("start", plain_run, "--repo", str(life.repo))
    life.cli(
        "clump",
        plain_run,
        "--tickets",
        "2905",
        "--workspace",
        str(tree),
        "--agent",
        plain_agent,
    )
    run = runfile.load(plain_run, runfile.env_root())
    assert run["controller"] is None
    assert [(c["tickets"], c["kind"], c["agent"]) for c in run["clumps"]] == [
        ([2905], "subagent", plain_agent)
    ]
    assert "resume by `SendMessage`" in life.cli("resume", plain_run)
    # After a compaction the session has no run id to give: the repo's run
    # files answer "which workers are mine", this one's plain worker included.
    listed = life.cli("resume", "--repo", str(life.repo))
    assert f"subagent   {plain_agent}  #2905  in flight" in listed
    assert f"run {plain_run}" in listed
    verdicts = {
        r["agent"]: r["verdict"]
        for r in loop.sweep(run["clumps"], lambda a, t: {})["workers"]
    }
    assert verdicts[plain_agent] == "not probed"
    trees, _, unread = drain_worker.subagent_trees(
        types.SimpleNamespace(root=str(life.repo))
    )
    assert unread is None
    assert trees[2905] == [str(tree)]
    out = json.loads(
        life.hook(
            {
                "agent_id": plain_agent,
                "tool_name": "Bash",
                "tool_input": {"command": ASK_COMMAND},
            }
        )
    )
    assert (
        f"worker #2905 of run {plain_run}"
        in out["hookSpecificOutput"]["permissionDecisionReason"]
    )


def test_an_agy_subagent_clump_records_backend_kind_and_branch_and_legacy_loads_as_claude(
    life, tmp_path
):
    # Pre-existing run file written before `backend` existed loads as "claude".
    life.cli(
        "clump",
        RUN,
        "--tickets",
        "7",
        "--workspace",
        str(life.tree),
        "--agent",
        AGENT,
    )
    run_path = Path(runfile.path(RUN, runfile.env_root()))
    raw = json.loads(run_path.read_text())
    raw["clumps"][0].pop("backend", None)
    raw["clumps"][0].pop("subagent_branch", None)
    run_path.write_text(json.dumps(raw))
    assert runfile.load(RUN, runfile.env_root())["clumps"][0]["backend"] == "claude"

    agy_run = "plain-3017-run"
    conv_id = "conv-3017-uuid"
    branch = "subagent-Worker-3017-self-abcd"
    agy_ws = (
        tmp_path
        / "home"
        / ".gemini"
        / "antigravity-cli"
        / "worktrees"
        / "parent"
        / branch
    )
    agy_ws.mkdir(parents=True)
    life.cli("start", agy_run, "--repo", str(life.repo))

    # Even if a Claude agent-<conv_id> worktree exists on disk, --backend agy
    # must refuse omitting --workspace rather than falling back to agent_tree().
    claude_shadow = life.repo / ".claude" / "worktrees" / f"agent-{conv_id}"
    subprocess.run(
        [
            "git",
            "-C",
            str(life.repo),
            "worktree",
            "add",
            "-q",
            "--detach",
            str(claude_shadow),
        ],
        check=True,
        capture_output=True,
        env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        | fixture_identity.env(),
    )

    for bad_args, want in (
        (("--workspace", str(agy_ws)), "--subagent-branch"),
        (
            ("--workspace", str(agy_ws), "--subagent-branch", "implement-3017"),
            "subagent_branch",
        ),
        (
            ("--workspace", str(agy_ws), "--subagent-branch", "subagent-"),
            "subagent_branch",
        ),
        (
            ("--workspace", str(agy_ws), "--subagent-branch", "subagent-bad branch"),
            "subagent_branch",
        ),
        (("--subagent-branch", branch), "--backend agy requires --workspace"),
    ):
        refused = life.cli(
            "clump",
            agy_run,
            "--tickets",
            "3017",
            "--agent",
            conv_id,
            "--backend",
            "agy",
            *bad_args,
            ok=False,
        )
        assert want in refused, (bad_args, refused)
    assert runfile.load(agy_run, runfile.env_root())["clumps"] == []

    claude_refused = life.cli(
        "clump",
        agy_run,
        "--tickets",
        "3017",
        "--workspace",
        str(life.tree),
        "--agent",
        AGENT,
        "--backend",
        "claude",
        "--subagent-branch",
        branch,
        ok=False,
    )
    assert "subagent-branch" in claude_refused

    life.cli(
        "clump",
        agy_run,
        "--tickets",
        "3017",
        "--workspace",
        str(agy_ws),
        "--agent",
        conv_id,
        "--backend",
        "agy",
        "--subagent-branch",
        branch,
    )
    loaded = runfile.load(agy_run, runfile.env_root())["clumps"][0]
    assert loaded["backend"] == "agy"
    assert loaded["kind"] == "subagent"
    assert loaded["subagent_branch"] == branch
    assert f"subagent   {conv_id}  #3017  in flight" in life.cli(
        "resume", "--repo", str(life.repo)
    )
    assert "resume by `SendMessage`" in life.cli("resume", agy_run)
    verdicts = {
        r["agent"]: r["verdict"]
        for r in loop.sweep([loaded], lambda a, t: {})["workers"]
    }
    assert verdicts[conv_id] == "not probed"

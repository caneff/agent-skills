"""The Drain button's endpoint against the fixture world and a fake `job-run` that records
its argv: the token and Origin checks, the exact line per repo, and a refusal passed on."""

import json
import re
import urllib.error
import urllib.request

import board_actions
import pytest
from board_testlib import page_token

RECORDING_JOB_RUN = """#!/usr/bin/env python3
import os, sys, time
if sys.argv[1] == "--status":
    print("unknown")
    sys.exit(0)
d = os.environ["FAKE_STATUS_DIR"]
open(os.path.join(d, "calls"), "a").write(" ".join(sys.argv[1:]) + "\\n")
print("the drain's own output")
jobs = os.environ["DRAIN_BOARD_JOBS_DIR"]
os.makedirs(os.path.join(jobs, sys.argv[2]), exist_ok=True)
open(os.path.join(jobs, sys.argv[2], "progress"), "w").write("2026-12-20T00:00:00Z bundle started: #1 X\\n")
slow = os.path.join(d, "slow")
if os.path.exists(slow):  # held on the launch lock before it answers
    time.sleep(float(open(slow).read()))
refusal = os.path.join(d, "refusal")
if os.path.exists(refusal):
    sys.stderr.write(open(refusal).read().strip() + "\\n")
    sys.exit(1)
"""


@pytest.fixture
def recorder(world, tmp_path):
    path = tmp_path / "bin" / "job-run"
    path.write_text(RECORDING_JOB_RUN)
    calls = tmp_path / "status" / "calls"
    refusal = tmp_path / "status" / "refusal"

    class Recorder:
        def lines(self):
            return calls.read_text().splitlines() if calls.exists() else []

        def refuse(self, text):
            refusal.write_text(text)

        def hold(self, seconds):
            (tmp_path / "status" / "slow").write_text(str(seconds))

    return Recorder()


NO_BODY = object()  # a post with no body of its own sends the repo form


def post(
    get,
    repo,
    token="from-page",
    origin="same",
    headers=None,
    path="/api/drain",
    body=NO_BODY,
):
    port = get.port
    if token == "from-page":
        token = page_token(port)
    sent = {"Content-Type": "application/json"}
    if token is not None:
        sent["X-Board-Token"] = token
    if origin == "same":
        origin = f"http://127.0.0.1:{port}"
    if origin is not None:
        sent["Origin"] = origin
    sent.update(headers or {})
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=(
            json.dumps(body) if body is not NO_BODY else f'{{"repo": "{repo}"}}'
        ).encode(),
        headers=sent,
        method="POST",
    )
    try:
        with urllib.request.urlopen(request) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as err:
        return err.code, err.read().decode()


def test_the_page_carries_a_token_and_never_the_placeholder(world, get):
    page = urllib.request.urlopen(f"http://127.0.0.1:{get.port}/").read().decode()
    assert "__BOARD_TOKEN__" not in page
    assert re.search(r'name="board-token" content="[\w-]{20,}"', page)


def test_a_post_without_the_token_or_with_a_wrong_one_starts_nothing(
    world, get, recorder
):
    for token in (None, "wrong"):
        code, _ = post(get, world.repos["alpha"], token=token)
        assert code == 403
    assert recorder.lines() == []


def test_a_post_with_a_foreign_or_missing_origin_starts_nothing(world, get, recorder):
    for origin in ("http://evil.example", None):
        code, _ = post(get, world.repos["alpha"], origin=origin)
        assert code == 403
    assert recorder.lines() == []


def test_a_repo_that_is_not_listed_starts_nothing(world, get, recorder):
    code, _ = post(get, "/etc")
    assert code == 404
    assert recorder.lines() == []


def test_drain_runs_the_exact_job_run_line_named_for_the_checkout_directory(
    world, get, recorder
):
    for name in ("alpha", "beta"):
        # the drain's own output is not the answer, nor kept by the board
        assert post(get, world.repos[name]) == (200, f"started drain-{name}")
    assert recorder.lines() == [
        f"--name drain-{n} --timeout 0 --memory 3G -- drain --repo {world.repos[n]}"
        for n in ("alpha", "beta")
    ]


def test_a_job_run_refusal_reaches_the_page_verbatim(world, get, recorder):
    recorder.refuse("job-run: drain-alpha is already alive")
    code, text = post(get, world.repos["alpha"])
    assert (code, text) == (409, "job-run: drain-alpha is already alive")


def test_a_refusal_after_a_slow_launch_is_a_refusal_not_a_start(
    world, get, recorder, monkeypatch
):
    monkeypatch.setattr(board_actions, "ADMISSION_SECONDS", 0.2)
    recorder.hold(1)  # job-run waits on its launch lock, then refuses
    recorder.refuse("job-run: not enough free memory")
    code, text = post(get, world.repos["alpha"])
    assert (code, text) == (409, "job-run: not enough free memory")


def test_a_post_with_a_foreign_host_starts_nothing(world, get, recorder):
    code, text = post(get, world.repos["alpha"], headers={"Host": "evil.example"})
    assert (code, text) == (403, "foreign Host")
    assert recorder.lines() == []


def test_an_unreadable_repos_list_is_said_and_not_called_an_unlisted_repo(
    world, get, recorder, tmp_path
):
    (tmp_path / "REPOS.md").unlink()
    code, text = post(get, world.repos["alpha"])
    assert code == 503 and "cannot read" in text and "REPOS.md" in text
    assert recorder.lines() == []


FAKE_HERDR = """#!/usr/bin/env python3
import json, os, sys
d = os.environ["FAKE_STATUS_DIR"]
state = json.load(open(os.path.join(d, "herdr_state.json")))
args = sys.argv[1:]
open(os.path.join(d, "herdr_calls"), "a").write(" ".join(args) + "\\n")
if args[:2] == ["workspace", "list"]:
    print(json.dumps({"result": {"workspaces": state["workspaces"]}}))
elif args[:2] == ["agent", "list"]:
    print(json.dumps({"result": {"agents": state["agents"]}}))
elif args[:2] in (["workspace", "create"], ["tab", "create"]):
    print(json.dumps({"result": {"root_pane": {"pane_id": "wNEW:p1"}}}))
elif args[:2] == ["agent", "start"] and state.get("start_refuses"):
    sys.stderr.write(state["start_refuses"]); sys.exit(1)
else:
    print(json.dumps({"result": {"type": "ok"}}))
"""


@pytest.fixture
def herdr(world, tmp_path):
    (tmp_path / "bin" / "herdr").write_text(FAKE_HERDR)
    (tmp_path / "bin" / "herdr").chmod(0o755)
    status = tmp_path / "status"
    calls = status / "herdr_calls"

    class Herdr:
        def state(self, workspaces=(), agents=(), **more):
            (status / "herdr_state.json").write_text(
                json.dumps(
                    {"workspaces": list(workspaces), "agents": list(agents), **more}
                )
            )

        def calls(self):
            return calls.read_text().splitlines() if calls.exists() else []

    h = Herdr()
    h.state()
    return h


def space(repo, wid="wA", **extra):
    return {
        "workspace_id": wid,
        "label": "whatever",
        "worktree": {"checkout_path": str(repo)},
        **extra,
    }


def test_triage_with_a_tab_open_starts_a_session_there_and_creates_no_workspace(
    world, get, herdr
):
    repo = world.repos["alpha"]
    herdr.state([space(repo)])
    code, _ = post(get, repo, path="/api/triage")
    assert code == 200
    assert herdr.calls() == [
        "workspace list",
        f"tab create --workspace wA --cwd {repo} --label triage --focus",
        "agent start triage-alpha --kind claude --pane wNEW:p1",
        "agent prompt triage-alpha /triage",
    ]


def test_triage_with_no_tab_creates_a_workspace_with_the_repo_cwd_and_label_then_the_session(
    world, get, herdr
):
    repo = world.repos["alpha"]
    herdr.state([space(world.repos["beta"], wid="wB")])
    code, _ = post(get, repo, path="/api/triage")
    assert code == 200
    assert herdr.calls() == [
        "workspace list",
        f"workspace create --cwd {repo} --label alpha --focus",
        "agent start triage-alpha --kind claude --pane wNEW:p1",
        "agent prompt triage-alpha /triage",
    ]


def test_triage_finds_a_tab_by_its_label_when_it_has_no_checkout(world, get, herdr):
    repo = world.repos["alpha"]
    herdr.state([{"workspace_id": "wL", "label": "alpha"}])
    post(get, repo, path="/api/triage")
    assert herdr.calls()[1].startswith("tab create --workspace wL ")


def test_the_tab_link_focuses_the_workspace_then_the_agent_at_the_repo(
    world, get, herdr
):
    repo = world.repos["alpha"]
    herdr.state(
        [space(repo)],
        [
            {"workspace_id": "wA", "pane_id": "wA:p2", "cwd": "/elsewhere"},
            {"workspace_id": "wA", "pane_id": "wA:p1", "cwd": str(repo)},
            {"workspace_id": "wZ", "pane_id": "wZ:p1", "cwd": str(repo)},
        ],
    )
    code, _ = post(get, repo, path="/api/focus")
    assert code == 200
    assert herdr.calls() == [
        "workspace list",
        "agent list",
        "workspace focus wA",
        "agent focus wA:p1",
    ]


def test_the_tab_link_with_no_tab_focuses_nothing(world, get, herdr):
    code, text = post(get, world.repos["alpha"], path="/api/focus")
    assert code == 404 and "no herdr tab" in text
    assert [c for c in herdr.calls() if "focus" in c] == []


def test_a_herdr_refusal_reaches_the_page_and_no_prompt_is_sent(world, get, herdr):
    herdr.state(start_refuses="pane is not at a shell prompt")
    code, text = post(get, world.repos["alpha"], path="/api/triage")
    assert code == 502 and "pane is not at a shell prompt" in text
    assert not any(c.startswith("agent prompt") for c in herdr.calls())


@pytest.mark.parametrize("path", ["/api/triage", "/api/focus"])
def test_triage_and_focus_need_the_token_and_a_listed_repo(world, get, herdr, path):
    assert post(get, world.repos["alpha"], path=path, token="wrong")[0] == 403
    assert (
        post(get, world.repos["alpha"], path=path, origin="http://evil.example")[0]
        == 403
    )
    assert post(get, "/etc", path=path)[0] == 404
    assert herdr.calls() == []

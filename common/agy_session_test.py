"""The login check and the browser stubs every `agy` launch goes through
(`common/agy_session.py`). HOME is a temporary directory and `agy` a recording stub."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agy_session

REASON = (
    "agy not logged in: no refresh token in "
    "~/.gemini/antigravity-cli/antigravity-oauth-token"
)


def write_token(home, refresh="r-token", raw=None):
    path = Path(home) / agy_session.TOKEN
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        raw if raw is not None else json.dumps({"token": {"refresh_token": refresh}})
    )


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    return tmp_path


def test_a_missing_token_file_is_not_logged_in(home):
    assert agy_session.login_problem() == REASON


@pytest.mark.parametrize(
    "raw",
    [
        "not json",
        "[]",
        "{}",
        '{"token": []}',
        '{"token": {}}',
        '{"token": {"refresh_token": ""}}',
        '{"token": {"refresh_token": null}}',
        '{"token": {"refresh_token": 5}}',
    ],
)
def test_a_token_file_without_a_refresh_token_is_not_logged_in(home, raw):
    write_token(home, raw=raw)
    assert agy_session.login_problem() == REASON


def test_a_refresh_token_is_logged_in(home):
    write_token(home)
    assert agy_session.login_problem() is None


def test_require_login_raises_refused_with_the_reason(home):
    with pytest.raises(agy_session.Refused) as e:
        agy_session.require_login()
    assert str(e.value) == REASON
    assert e.value.status == 127


def test_the_launch_path_starts_with_stubs_that_exit_1(home):
    write_token(home)
    with agy_session.launch_env({"PATH": "/usr/bin"}) as env:
        first = env["PATH"].split(os.pathsep)[0]
        assert env["PATH"].endswith(os.pathsep + "/usr/bin")
        for name in ("xdg-open", "wslview", "rundll32"):
            stub = Path(first) / name
            assert subprocess.run([str(stub), "https://x"]).returncode == 1
    assert not Path(first).exists(), "the stub directory is removed afterwards"


def test_launch_env_without_a_login_refuses_before_making_stubs(home):
    with pytest.raises(agy_session.Refused, match="not logged in"):
        with agy_session.launch_env({"PATH": "/usr/bin"}):
            raise AssertionError("entered without a login")


def test_run_without_a_login_never_starts_agy(home, tmp_path_factory, monkeypatch):
    bindir = tmp_path_factory.mktemp("bin")
    agy = bindir / "agy"
    agy.write_text(f"#!/bin/sh\necho called >> {home}/agy-called\n")
    agy.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bindir}:{os.environ['PATH']}")
    with pytest.raises(agy_session.Refused, match="not logged in"):
        agy_session.run(["hi"], str(home), 5)
    assert not (home / "agy-called").exists()


# --- verify: where a tool call may read (#2263) --------------------------------------------------

COPY = "/tmp/gemini-pass-abc/pr"


def transcript(home, calls, cid="c1", sent=("MSG",)):
    """A transcript under `home` hearing `sent` and holding one step with `calls`."""
    logs = Path(home) / agy_session.BRAIN / cid / ".system_generated" / "logs"
    logs.mkdir(parents=True)
    steps = [{"type": "USER_INPUT", "status": "DONE", "content": m} for m in sent]
    steps.append({"type": "PLANNER_RESPONSE", "status": "DONE", "tool_calls": calls})
    (logs / "transcript_full.jsonl").write_text(
        "".join(json.dumps(s) + "\n" for s in steps)
    )


def verify(home, calls, root=COPY):
    transcript(home, calls)
    agy_session.verify(
        {"conversation_id": "c1"}, "S1", ["MSG"], ["S1"], tools=True, read_root=root
    )


def read(path):
    return {"name": "read_file", "args": {"Path": path}}


@pytest.mark.parametrize(
    "path",
    [f"{COPY}/a.py", f"{COPY}", "a.py", "sub/../a.py", f"{COPY}/sub/../a.py"],
    ids=["file", "the root", "relative", "relative dotdot", "absolute dotdot"],
)
def test_a_read_inside_the_copy_passes(home, path):
    verify(home, [read(path)])


def test_no_tool_calls_pass(home):
    verify(home, [])


def test_a_tool_that_reads_no_path_is_allowed_for_search_web_only(home):
    verify(home, [{"name": "search_web", "args": {"query": "q", "domain": "d"}}])


@pytest.mark.parametrize(
    "path",
    [
        "~/.gemini/antigravity-cli/brain/c1/x.jsonl",
        "/home/u/.gemini/antigravity-cli/brain/c1/x.jsonl",
        "/tmp/gemini-pass-abc/pr-other/a.py",
        "/tmp/gemini-pass-abc/pr/../secret",
        "../a.py",
        "/",
    ],
)
def test_a_read_outside_the_copy_is_refused_naming_the_path(home, path):
    with pytest.raises(agy_session.Refused) as e:
        verify(home, [read(path)])
    assert str(e.value).startswith(
        f"the model read {path} outside the disposable copy {COPY}: "
    ), str(e.value)


@pytest.mark.parametrize(
    "call",
    [
        {"name": "read_file", "args": {"StartLine": 1}},
        {"name": "read_file", "args": {}},
        {"name": "read_file"},
        {"name": "read_file", "args": None},
        {"name": "read_file", "args": {"Path": ""}},
        {"name": "read_file", "args": {"Path": None}},
        {"name": "read_file", "args": {"Path": 7}},
        {"name": "read_file", "args": {"Path": "a\0b"}},
        {"name": "run_command", "args": {"CommandLine": "cat x"}},
        {"args": {"Path": "a.py"}},
    ],
    ids=[
        "no path key",
        "empty args",
        "no args",
        "args null",
        "empty path",
        "path null",
        "path a number",
        "path with NUL",
        "a shell command",
        "no tool name",
    ],
)
def test_a_call_whose_path_cannot_be_resolved_counts_as_outside(home, call):
    with pytest.raises(agy_session.Refused) as e:
        verify(home, [call])
    assert any(
        why in str(e.value)
        for why in ("names no path", "unresolvable path", "names no tool")
    ), str(e.value)


def test_one_outside_read_among_inside_ones_is_refused(home):
    with pytest.raises(agy_session.Refused, match="outside the disposable copy"):
        verify(home, [read("a.py"), read("/etc/passwd"), read("b.py")])


def test_tools_allowed_without_a_read_root_is_a_programming_error(home):
    transcript(home, [read("a.py")])
    with pytest.raises(ValueError, match="read_root"):
        agy_session.verify({"conversation_id": "c1"}, "S1", ["MSG"], ["S1"], tools=True)

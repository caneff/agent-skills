"""The login check and the browser stubs every `agy` launch goes through
(`common/agy_session.py`). HOME is a temporary directory and `agy` a recording stub."""

import json
import os
import subprocess
import sys
from pathlib import Path

import agy_session
import pytest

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
        '{"token": {"refresh_token": "  "}}',
    ],
)
def test_a_token_file_without_a_refresh_token_is_not_logged_in(home, raw):
    write_token(home, raw=raw)
    assert agy_session.login_problem() == REASON


def test_a_refresh_token_is_logged_in(home):
    write_token(home)
    assert agy_session.login_problem() is None


def test_launch_env_without_a_login_raises_refused_with_the_reason_and_127(home):
    with pytest.raises(agy_session.Refused) as e, agy_session.launch_env():
        raise AssertionError("entered without a login")
    assert str(e.value) == REASON
    assert e.value.status == 127


def test_the_launch_path_starts_with_stubs_that_exit_1(home):
    write_token(home)
    with agy_session.launch_env({"PATH": "/usr/bin"}) as env:
        first = env["PATH"].split(os.pathsep)[0]
        assert env["PATH"].endswith(os.pathsep + "/usr/bin")
        assert set(agy_session.BROWSER_OPENERS) >= {
            "xdg-open",
            "wslview",
            "rundll32",
            "rundll32.exe",
        }
        for name in agy_session.BROWSER_OPENERS:
            stub = Path(first) / name
            r = subprocess.run([str(stub), "https://x"], capture_output=True, text=True)
            assert r.returncode == 1 and r.stderr == "", r.stderr
    assert not Path(first).exists(), "the stub directory is removed afterwards"


@pytest.mark.parametrize("given", [True, False], ids=["env-passed", "env-default"])
def test_no_herdr_variable_reaches_the_child(home, monkeypatch, given):
    write_token(home)
    herdr = {
        "HERDR_ENV": "1",
        "HERDR_SOCKET_PATH": "/run/herdr.sock",
        "HERDR_PANE_ID": "w1:p1",
        "HERDR_ADDED_LATER": "x",
    }
    for name, value in herdr.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("KEPT", "yes")
    passed = dict(os.environ) if given else None
    with agy_session.launch_env(passed) as env:
        # a real child, so the claim is about what a launched process sees
        child = subprocess.run(
            ["/usr/bin/env"], env=env, capture_output=True, text=True, check=True
        ).stdout.splitlines()
    assert [line for line in child if line.startswith("HERDR_")] == []
    assert "KEPT=yes" in child


def test_launch_env_without_a_login_refuses_before_making_stubs(home):
    with (
        pytest.raises(agy_session.Refused, match="not logged in"),
        agy_session.launch_env({"PATH": "/usr/bin"}),
    ):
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


def test_run_passes_session_settings_to_agy(home, tmp_path, monkeypatch):
    write_token(home)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "agy").write_text(
        f"#!{sys.executable}\nimport json,sys,os\n"
        "open(os.environ['HOME']+'/argv','w').write(json.dumps(sys.argv[1:]))\n"
        "print(json.dumps({'event':'result','result':{'status':'SUCCESS','response':'x'}}))\n"
    )
    (bindir / "agy").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bindir}:{os.environ['PATH']}")
    agy_session.run(["hi"], str(home), 5, settings={"permissions": {"deny": ["a(*)"]}})
    argv = json.loads((home / "argv").read_text())
    assert json.loads(argv[argv.index("--settings") + 1]) == {
        "permissions": {"deny": ["a(*)"]}
    }


def test_run_starts_agy_without_herdr_variables(home, tmp_path, monkeypatch):
    write_token(home)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "agy").write_text(
        f"#!{sys.executable}\nimport json,os\n"
        "open(os.environ['HOME']+'/herdr','w').write("
        "json.dumps([k for k in os.environ if k.startswith('HERDR_')]))\n"
        "print(json.dumps({'event':'result','result':{'status':'SUCCESS','response':'x'}}))\n"
    )
    (bindir / "agy").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bindir}:{os.environ['PATH']}")
    monkeypatch.setenv("HERDR_PANE_ID", "w1:p1")
    agy_session.run(["hi"], str(home), 5)
    assert json.loads((home / "herdr").read_text()) == []


def test_run_with_no_agy_on_the_path_refuses_with_127(home, tmp_path, monkeypatch):
    write_token(home)
    empty = tmp_path / "bin"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    with pytest.raises(agy_session.Refused, match="cannot run `agy`") as raised:
        agy_session.run(["hi"], str(home), 5)
    assert raised.value.status == 127


def test_run_with_an_agy_that_never_finishes_kills_it_and_refuses_with_124(
    home, tmp_path, monkeypatch
):
    write_token(home)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    # A shell stub: it must write its pid inside the one second `run` allows, and `sh` starts
    # far faster than a Python interpreter on a loaded box.
    (bindir / "agy").write_text('#!/bin/sh\necho $$ > "$HOME/pid"\nexec sleep 300\n')
    (bindir / "agy").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bindir}:{os.environ['PATH']}")
    # `run` waits `timeout + 30`s: -29 makes that one second without a sleeping test.
    with pytest.raises(agy_session.Refused, match="did not finish in 1s") as raised:
        agy_session.run(["hi"], str(home), -29)
    assert raised.value.status == 124
    pid = int((home / "pid").read_text())
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)  # `run` took it down with the refusal


def test_the_model_is_neon_at_whatever_effort():
    # The family only: the effort suffix is `MODEL`'s one-line knob.
    assert agy_session.MODEL.startswith("gemini-4-neon-")

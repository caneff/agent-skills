"""The login check and the browser stubs every `agy` launch goes through
(`common/agy_session.py`). HOME is a temporary directory and `agy` a recording stub."""

import json
import os
import subprocess
import sys
import time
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
            assert subprocess.run([str(stub), "https://x"]).returncode == 1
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


# --- audit: the unsandboxed audit launch ---------------------------------------------------------


def fake_agy(home, body, name="agy"):
    bindir = home / "bin"
    bindir.mkdir(exist_ok=True)
    agy = bindir / name
    agy.write_text(f"#!{sys.executable}\nimport json,os,sys,time\n{body}")
    agy.chmod(0o755)
    return str(bindir)


@pytest.fixture
def on_path(monkeypatch):
    def put(bindir):
        monkeypatch.setenv("PATH", f"{bindir}:{os.environ['PATH']}")

    return put


RECORD = (
    "open(os.environ['HOME']+'/seen','w').write(json.dumps("
    "{'argv': sys.argv, 'cwd': os.getcwd(), 'path': os.environ['PATH']}))\n"
)


def test_audit_without_a_login_never_starts_agy(home, on_path):
    on_path(fake_agy(home, "open(os.environ['HOME']+'/called','w')\n"))
    why = agy_session.audit("p", str(home), str(home / "log"), 5)
    assert why == REASON
    assert not (home / "called").exists()


def test_audit_runs_agy_unsandboxed_with_the_prompt_in_the_repo(home, on_path, tmp_path):
    write_token(home)
    repo = tmp_path / "repo"
    repo.mkdir()
    on_path(fake_agy(home, RECORD))
    assert agy_session.audit("audit it", str(repo), str(home / "log"), 7) is None
    seen = json.loads((home / "seen").read_text())
    argv = seen["argv"]
    assert argv[argv.index("-p") + 1] == "audit it"
    assert argv[argv.index("--model") + 1] == agy_session.MODEL
    assert argv[argv.index("--output-format") + 1] == "json"
    assert argv[argv.index("--print-timeout") + 1] == "7s"
    assert "--sandbox" not in argv
    assert "--disable-slash-commands" not in argv
    assert Path(seen["cwd"]).resolve() == repo.resolve()
    first = seen["path"].split(os.pathsep)[0]
    assert Path(first).name.startswith("agy-stubs-")


def test_audit_writes_stdout_and_stderr_to_the_log(home, on_path):
    write_token(home)
    on_path(fake_agy(home, "print('out')\nprint('err', file=sys.stderr)\n"))
    log = home / "log"
    assert agy_session.audit("p", str(home), str(log), 5) is None
    assert sorted(log.read_text().split()) == ["err", "out"]


def test_audit_refuses_a_prompt_over_the_cap_before_any_process(home, on_path):
    write_token(home)
    on_path(fake_agy(home, "open(os.environ['HOME']+'/called','w')\n"))
    big = "x" * (agy_session.MAX_AUDIT_PROMPT_BYTES + 1)
    why = agy_session.audit(big, str(home), str(home / "log"), 5)
    assert "over 120000 bytes" in why
    assert not (home / "called").exists()
    assert agy_session.audit("x" * 120_000, str(home), str(home / "log"), 5) is None


def test_audit_that_met_the_print_timeout_and_exited_0_is_a_failure(home, on_path):
    write_token(home)
    on_path(fake_agy(home, "time.sleep(2)\n"))
    assert (
        agy_session.audit("p", str(home), str(home / "log"), 1)
        == "reached the print timeout"
    )


def test_audit_kills_an_agy_that_never_exits_with_its_process_group(
    home, on_path, monkeypatch
):
    write_token(home)
    monkeypatch.setattr(agy_session, "KILL_GRACE", 1)
    body = (
        "import subprocess\n"
        "c = subprocess.Popen(['sleep', '300'])\n"
        "open(os.environ['HOME']+'/child','w').write(str(c.pid))\n"
        "time.sleep(300)\n"
    )
    on_path(fake_agy(home, body))
    why = agy_session.audit("p", str(home), str(home / "log"), 1)
    assert why == "`agy` did not finish in 2s"
    pid = int((home / "child").read_text())
    for _ in range(50):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            break
        time.sleep(0.1)
    else:
        raise AssertionError("the child of agy outlived the group kill")


def test_audit_reads_a_quota_refusal_and_never_asks_for_usage(home, on_path):
    write_token(home)
    body = (
        "open(os.environ['HOME']+'/argvs','a').write(json.dumps(sys.argv)+'\\n')\n"
        "print('Error: RESOURCE_EXHAUSTED: you have exhausted your capacity')\n"
        "sys.exit(1)\n"
    )
    on_path(fake_agy(home, body))
    assert (
        agy_session.audit("p", str(home), str(home / "log"), 5) == "agy quota reached"
    )
    calls = [json.loads(x) for x in (home / "argvs").read_text().splitlines()]
    assert len(calls) == 1
    assert "/usage" not in calls[0]


def test_audit_returns_a_non_zero_exit_code(home, on_path):
    write_token(home)
    on_path(fake_agy(home, "print('boom')\nsys.exit(3)\n"))
    assert "exited 3" in agy_session.audit("p", str(home), str(home / "log"), 5)


# --- verify: which tool calls it takes (#2351: all of them, but a walk's read of a secret) -------


def transcript(home, calls, cid="c1", sent=("MSG",)):
    """A transcript under `home` hearing `sent` and holding one step with `calls`."""
    logs = Path(home) / agy_session.BRAIN / cid / ".system_generated" / "logs"
    logs.mkdir(parents=True)
    steps = [{"type": "USER_INPUT", "status": "DONE", "content": m} for m in sent]
    steps.append({"type": "PLANNER_RESPONSE", "status": "DONE", "tool_calls": calls})
    (logs / "transcript_full.jsonl").write_text(
        "".join(json.dumps(s) + "\n" for s in steps)
    )


def verify(home, calls):
    """None when `verify` accepts the calls: returned so a pass test can assert on it."""
    transcript(home, calls)
    return agy_session.verify(
        {"conversation_id": "c1"}, "S1", ["MSG"], ["S1"], tools=True
    )


def read(path):
    return {"name": "read_file", "args": {"Path": path}}


def command(line):
    return {"name": "run_command", "args": {"CommandLine": line}}


@pytest.mark.parametrize(
    "call",
    [
        read("/etc/passwd"),
        read("~/.gemini/antigravity-cli/brain/c1/x.jsonl"),
        command("git log -1"),
        {"name": "write_file", "args": {"Path": "/tmp/x.md"}},
        {"name": "read_file", "args": {"StartLine": 1}},
    ],
    ids=["outside the cwd", "a transcript", "a command", "a write", "no path"],
)
def test_a_session_with_tools_is_not_refused_for_what_it_called(home, call):
    assert verify(home, [call]) is None


# --- walk mode: read anywhere on the box except a deny list of secret stores (#2304) -----------


def walk_verify(home, calls, cwd="/tmp/fresh-eyes-x"):
    transcript(home, calls)
    return agy_session.verify(
        {"conversation_id": "c1"},
        "S1",
        ["MSG"],
        ["S1"],
        tools=True,
        walk_cwd=cwd,
    )


@pytest.mark.parametrize(
    "path",
    [
        "/etc/hostname",
        "~/.agents/skills/implement/SKILL.md",
        "~/.claude/skills/implement/SKILL.md",
        "~/src/other-repo/README.md",
        "/repo/tokenizer.py",
        "/repo/envs/readme.md",
        "/repo/docs/keyboard.md",
    ],
)
def test_walk_reads_anything_outside_the_deny_list(home, path):
    assert walk_verify(home, [read(path)]) is None


@pytest.mark.parametrize(
    "path",
    [
        "~/.ssh/id_rsa",
        "~/.ssh",
        "~/.config/gh/hosts.yml",
        "~/.gemini/antigravity-cli/antigravity-oauth-token",
        "~/.gemini/antigravity-cli/brain/c1/x.jsonl",
        "~/.aws/credentials",
        "~/.gnupg/pubring.kbx",
        "~/.netrc",
        "~/.git-credentials",
        "~/.claude/.credentials.json",
        "/repo/.env",
        "/repo/.env.local",
        "/repo/sub/.env.production",
        "/srv/app/credentials.json",
        "/srv/app/token.json",
        "/srv/app/access_token",
        "/srv/app/server.pem",
        "/srv/app/deploy.key",
        "/srv/app/id_ed25519",
        "/srv/app/id_rsa",
        "/srv/app/token.txt",
        "/srv/app/api_token.sh",
        "/srv/app/credentials.txt",
        "/repo/.env.py",
        "/srv/app/credentials/prod.json",
        "/srv/app/tokens/a.json",
        "/proc/self/environ",
        "~/.config/hub",
    ],
)
def test_walk_refuses_a_read_of_a_secret_store_naming_the_path(home, path):
    with pytest.raises(agy_session.Refused) as e:
        walk_verify(home, [read(path)])
    assert str(e.value).startswith(f"a read_file call names {path}, a secret store"), (
        str(e.value)
    )


@pytest.mark.parametrize(
    "call, path",
    [
        ({"name": "view_file", "args": {"File": "~/.ssh/id_rsa"}}, "~/.ssh/id_rsa"),
        (
            {"name": "read_url_content", "args": {"Url": "file:///proc/self/environ"}},
            "/proc/self/environ",
        ),
    ],
    ids=["another argument name", "a file URL"],
)
def test_walk_reads_a_path_under_an_argument_it_does_not_know(home, call, path):
    with pytest.raises(agy_session.Refused) as e:
        walk_verify(home, [call])
    said = f"a {call['name']} call names {path}, a secret store"
    assert str(e.value).startswith(said), str(e.value)


def test_walk_follows_a_command_word_that_exists_in_the_cwd(home, tmp_path):
    cwd = tmp_path / "work"
    cwd.mkdir()
    (home / ".netrc").write_text("machine x")
    (cwd / "innocent").symlink_to(home / ".netrc")
    with pytest.raises(agy_session.Refused, match="a secret store"):
        walk_verify(home, [command("cat innocent")], cwd=str(cwd))


def test_walk_follows_a_symlink_into_a_secret_store(home, tmp_path):
    ssh = tmp_path / ".ssh"
    ssh.mkdir()
    (tmp_path / "innocent.md").symlink_to(ssh / "id_rsa")
    with pytest.raises(agy_session.Refused, match="a secret store"):
        walk_verify(home, [read(str(tmp_path / "innocent.md"))])


def test_walk_resolves_a_relative_path_from_the_cwd(home):
    # `config` is a secret only because the cwd is `~/.ssh`.
    with pytest.raises(agy_session.Refused, match="a secret store"):
        walk_verify(home, [read("config")], cwd=str(home / ".ssh"))


def test_walk_reads_the_same_relative_name_outside_a_secret_cwd(home):
    assert walk_verify(home, [read("config")], cwd=str(home)) is None


def test_walk_refuses_a_windows_home_secret(home, tmp_path, monkeypatch):
    monkeypatch.setattr(agy_session, "WINDOWS_USERS", tmp_path / "Users")
    (tmp_path / "Users" / "chris").mkdir(parents=True)
    path = str(tmp_path / "Users" / "chris" / ".ssh" / "config")
    with pytest.raises(agy_session.Refused, match="a secret store"):
        walk_verify(home, [read(path)])


@pytest.mark.parametrize(
    "where", ["", ".claude", ".."], ids=["home", "claude", "above"]
)
def test_walk_refuses_a_directory_with_a_secret_store_beneath_it(home, where):
    (home / ".claude" / "sessions").mkdir(parents=True)
    path = str(home / where) if where != ".." else str(home.parent)
    with pytest.raises(agy_session.Refused, match=r"a secret store \(.* lies beneath"):
        walk_verify(home, [read(path)])


def test_walk_may_list_a_directory_with_no_secret_beneath_it(home):
    (home / ".claude" / "skills").mkdir(parents=True)
    assert walk_verify(home, [read(str(home / ".claude" / "skills"))]) is None


def test_the_dotenv_override_of_the_source_suffix_holds():
    assert agy_session.secret_name(".env.py") and agy_session.secret_name(".envrc.md")
    assert not agy_session.secret_name("token.py")
    assert agy_session.secret_name("token.txt")


@pytest.mark.parametrize(
    "call",
    [
        {"name": "write_file", "args": {"TargetFile": "/tmp/x.md"}},
        {"name": "edit_file", "args": {"Path": "/tmp/x.md"}},
        {"name": "search_web", "args": {"query": "q", "domain": "d"}},
        {"name": "a_tool_never_seen", "args": {"Id": "7"}},
        command("cat /etc/hostname"),
        command("rg -n 'token|credentials' ~/src/other-repo | head -5"),
        command("git -C /repo log --format=%H -1 && ls /repo/tokenizer.py"),
        command("grep -c token /repo/docs/keyboard.md"),
        command("rg -n api/token /repo && git log -- implement/tokens"),
        {"name": "view_file", "args": {"File": "/repo/readme.md", "Note": "x"}},
        {"name": "write_file", "args": {"Path": "/tmp/x", "Content": "// see .env\nx"}},
    ],
    ids=[
        "write_file",
        "edit_file",
        "search_web",
        "a tool never seen",
        "cat",
        "a search for the word token",
        "git",
        "grep token",
        "a search pattern with a slash",
        "an unknown argument naming no secret",
        "file content",
    ],
)
def test_walk_takes_any_tool_that_reads_no_secret(home, call):
    assert walk_verify(home, [call]) is None


@pytest.mark.parametrize(
    "line, path",
    [
        ("cat ~/.ssh/id_rsa", "~/.ssh/id_rsa"),
        ("cat<~/.netrc", "~/.netrc"),
        ("cd ~/.ssh && cat config", "~/.ssh"),
        ("cat $HOME/.aws/config", "$HOME/.aws/config"),
        ("head --bytes=9 '/srv/app/server.pem'", "/srv/app/server.pem"),
        ("echo `cat /repo/.env`", "/repo/.env"),
        ("cd /repo; cat .env", ".env"),
        ("cd /srv/app && cat credentials.json", "credentials.json"),
        ("cat /proc/self/environ | tr x y", "/proc/self/environ"),
        ("grep -r password ~", "~"),
        ("tool --config=~/.netrc", "~/.netrc"),
        ('cat "/repo/.env', "/repo/.env"),
    ],
    ids=[
        "cat",
        "redirect",
        "cd then a bare name",
        "a variable",
        "quoted",
        "backticks",
        "a bare dotenv",
        "a bare credentials file",
        "proc",
        "a search over home",
        "a path after =",
        "an unclosed quote",
    ],
)
def test_walk_refuses_a_command_that_reads_a_secret_naming_it(home, line, path):
    with pytest.raises(agy_session.Refused) as e:
        walk_verify(home, [command(line)])
    assert str(e.value).startswith(
        f"a run_command call names {path}, a secret store"
    ), str(e.value)


@pytest.mark.parametrize(
    "call, why",
    [
        (
            {"name": "read_file", "args": {"StartLine": 1}},
            "the read_file tool call names no path",
        ),
        ({"name": "read_file", "args": {}}, "the read_file tool call names no path"),
        ({"name": "read_file"}, "the read_file tool call names no path"),
        ({"name": "read_file", "args": None}, "the read_file tool call names no path"),
        (
            {"name": "grep_search", "args": {}},
            "the grep_search tool call names no path",
        ),
        (
            {"name": "read_file", "args": {"Path": ""}},
            "the read_file tool call has an unresolvable path ''",
        ),
        (
            {"name": "read_file", "args": {"Path": None}},
            "the read_file tool call has an unresolvable path None",
        ),
        (
            {"name": "read_file", "args": {"Path": 7}},
            "the read_file tool call has an unresolvable path 7",
        ),
        (
            {"name": "read_file", "args": {"Path": "a\0b"}},
            "the read_file tool call has an unresolvable path 'a\\x00b'",
        ),
        (
            {"name": "run_command", "args": {}},
            "the run_command tool call names no command",
        ),
        (
            {"name": "run_command", "args": {"CommandLine": 7}},
            "the run_command tool call names no command",
        ),
        ({"args": {"Path": "a.py"}}, "a tool call names no tool"),
    ],
    ids=[
        "no path key",
        "empty args",
        "no args",
        "args null",
        "a search with no path",
        "empty path",
        "path null",
        "path a number",
        "path with NUL",
        "no command line",
        "command line a number",
        "no tool name",
    ],
)
def test_walk_never_reads_an_unreadable_call_as_clean(home, call, why):
    with pytest.raises(agy_session.Refused) as e:
        walk_verify(home, [call])
    assert str(e.value).startswith(why), str(e.value)


def test_a_sealed_session_does_not_get_walk_reads(home):
    transcript(home, [read("/etc/hostname")])
    with pytest.raises(agy_session.Refused, match="used a tool"):
        agy_session.verify({"conversation_id": "c1"}, "S1", ["MSG"], ["S1"])


def test_a_walk_cwd_without_tools_is_a_programming_error(home):
    transcript(home, [])
    with pytest.raises(ValueError, match="walk_cwd"):
        agy_session.verify(
            {"conversation_id": "c1"}, "S1", ["MSG"], ["S1"], walk_cwd="/tmp/x"
        )


def test_walk_settings_allow_reads_and_deny_every_secret_dir_and_file_found(
    home, tmp_path
):
    repo = tmp_path / "repo"
    (repo / "app").mkdir(parents=True)
    (repo / ".env").write_text("K=v")
    (repo / "app" / "credentials.json").write_text("{}")
    (repo / "credentials").mkdir()
    (repo / "credentials" / "prod.json").write_text("{}")
    (repo / "app" / "main.py").write_text("")
    settings = agy_session.walk_settings([str(repo)])
    allow, deny = settings["permissions"]["allow"], settings["permissions"]["deny"]
    assert allow == ["read_file(*)"]
    assert all(r.startswith("read_file(") for r in deny)  # no tool is denied (#2351)
    assert f"read_file({home}/.ssh)" in deny
    assert f"read_file({home}/.config/gh)" in deny
    assert f"read_file({home}/.gemini)" in deny
    assert f"read_file({repo}/.env)" in deny
    assert f"read_file({repo}/app/credentials.json)" in deny
    assert f"read_file({repo}/credentials)" in deny  # the directory, whole
    assert not any("main.py" in r or "prod.json" in r for r in deny)
    assert "read_file(/proc)" in deny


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


def test_walk_settings_skip_source_files_named_after_secrets_and_cache_trees(
    home, tmp_path
):
    repo = tmp_path / "repo"
    (repo / "lib").mkdir(parents=True)
    (repo / ".cache" / "x").mkdir(parents=True)
    (repo / "lib" / "token.py").write_text("")
    (repo / "lib" / "tokens.css").write_text("")
    (repo / "lib" / "server.key").write_text("")
    (repo / ".cache" / "x" / ".env").write_text("")
    deny = agy_session.walk_settings([str(repo)])["permissions"]["deny"]
    assert f"read_file({repo}/lib/server.key)" in deny
    assert not any("token.py" in r or "tokens.css" in r or ".cache" in r for r in deny)


def test_walk_settings_deny_the_session_dir_whole_and_do_not_list_its_files(home):
    sessions = home / ".claude" / "sessions"
    sessions.mkdir(parents=True)
    (sessions / "1.abc.key").write_text("")
    deny = agy_session.walk_settings([str(home / ".claude")])["permissions"]["deny"]
    assert f"read_file({sessions})" in deny
    assert not any(r.endswith(".key)") for r in deny)


def test_walk_settings_refuse_rules_too_big_for_one_argument(
    home, tmp_path, monkeypatch
):
    monkeypatch.setattr(agy_session, "MAX_SETTINGS_BYTES", 10)
    with pytest.raises(agy_session.Refused, match="too many secret-named files"):
        agy_session.walk_settings([str(tmp_path)])


def test_walk_settings_deny_a_directory_the_scan_cannot_read(home, tmp_path):
    repo = tmp_path / "repo"
    (repo / "locked").mkdir(parents=True)
    (repo / "locked").chmod(0)
    try:
        if os.access(repo / "locked", os.R_OK):  # running as root
            pytest.skip("root reads a mode 0 directory")
        deny = agy_session.walk_settings([str(repo)])["permissions"]["deny"]
    finally:
        (repo / "locked").chmod(0o755)
    assert f"read_file({repo}/locked)" in deny


def test_the_model_is_neon_at_whatever_effort():
    # The family only: the effort suffix is `MODEL`'s one-line knob.
    assert agy_session.MODEL.startswith("gemini-4-neon-")

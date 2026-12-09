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
    """None when `verify` accepts the calls: returned so a pass test can assert on it."""
    transcript(home, calls)
    return agy_session.verify(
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
    assert verify(home, [read(path)]) is None


def test_no_tool_calls_pass(home):
    assert verify(home, []) is None


def test_a_tool_that_reads_no_path_is_allowed_for_search_web_only(home):
    call = {"name": "search_web", "args": {"query": "q", "domain": "d"}}
    assert verify(home, [call]) is None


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
            {"name": "run_command", "args": {"CommandLine": "cat x"}},
            "the run_command tool call names no path",
        ),
        ({"args": {"Path": "a.py"}}, "a tool call names no tool"),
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
def test_a_call_whose_path_cannot_be_resolved_counts_as_outside(home, call, why):
    with pytest.raises(agy_session.Refused) as e:
        verify(home, [call])
    assert str(e.value).startswith(why), str(e.value)
    assert f"inside the disposable copy {COPY}" in str(e.value)


def test_a_symlink_out_of_the_copy_is_followed_and_refused(home, tmp_path):
    copy = tmp_path / "copy"
    copy.mkdir()
    (tmp_path / "secret").mkdir()
    (copy / "link").symlink_to(tmp_path / "secret")
    with pytest.raises(agy_session.Refused) as e:
        verify(home, [read("link/x")], root=str(copy))
    assert str(e.value).startswith(
        f"the model read link/x outside the disposable copy {copy}: "
    )


def test_one_outside_read_among_inside_ones_is_refused(home):
    with pytest.raises(agy_session.Refused, match="outside the disposable copy"):
        verify(home, [read("a.py"), read("/etc/passwd"), read("b.py")])


def test_tools_allowed_without_a_read_root_is_a_programming_error(home):
    transcript(home, [read("a.py")])
    with pytest.raises(ValueError, match="read_root"):
        agy_session.verify({"conversation_id": "c1"}, "S1", ["MSG"], ["S1"], tools=True)


# --- walk mode: read anywhere on the box except a deny list of secret stores (#2304) -----------


def walk_verify(home, calls, cwd="/tmp/fresh-eyes-x"):
    transcript(home, calls)
    return agy_session.verify(
        {"conversation_id": "c1"},
        "S1",
        ["MSG"],
        ["S1"],
        tools=True,
        read_root=cwd,
        anywhere=True,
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
    assert str(e.value).startswith(f"the model read {path}, a secret store"), str(
        e.value
    )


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
        {"name": "edit_file", "args": {"TargetFile": "/tmp/x.md"}},
        {"name": "run_command", "args": {"CommandLine": "cat /etc/hostname"}},
        {"name": "write_to_file", "args": {"Path": "/tmp/x.md"}},
    ],
    ids=["write_file", "edit_file", "run_command", "a tool never seen"],
)
def test_walk_refuses_a_tool_outside_the_read_tools_naming_it(home, call):
    with pytest.raises(agy_session.Refused, match=call["name"]):
        walk_verify(home, [call])


def test_walk_still_refuses_a_call_with_no_path_without_naming_a_copy(home):
    with pytest.raises(agy_session.Refused, match="names no path") as e:
        walk_verify(home, [{"name": "read_file", "args": {"StartLine": 1}}])
    assert "disposable copy" not in str(e.value)


def test_a_sealed_session_does_not_get_walk_reads(home):
    transcript(home, [read("/etc/hostname")])
    with pytest.raises(agy_session.Refused, match="used a tool"):
        agy_session.verify({"conversation_id": "c1"}, "S1", ["MSG"], ["S1"])


def test_anywhere_without_tools_is_a_programming_error(home):
    transcript(home, [])
    with pytest.raises(ValueError, match="anywhere"):
        agy_session.verify(
            {"conversation_id": "c1"}, "S1", ["MSG"], ["S1"], anywhere=True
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
    for rule in agy_session.DENY_RULES:
        assert rule in deny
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


def test_check_deny_rules_refuses_a_user_file_lacking_a_rule(home):
    path = home / agy_session.SETTINGS
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"permissions": {"deny": ["command(*)"]}}))
    with pytest.raises(agy_session.Refused, match=r"write_file\(\*\)"):
        agy_session.check_deny_rules()
    path.write_text(json.dumps({"permissions": {"deny": list(agy_session.DENY_RULES)}}))
    assert agy_session.check_deny_rules() is None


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

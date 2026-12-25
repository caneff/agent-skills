"""The audit launch (`common/agy_audit.py`). HOME is a temporary directory and `agy`
a recording stub; no test starts the real `agy`."""

import json
import os
import sys
import time
from pathlib import Path

import agy_audit
import agy_session
import agy_transcript
import agy_walk
import pytest

REASON = agy_session.NOT_LOGGED_IN


def write_token(home):
    path = Path(home) / agy_session.TOKEN
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"token": {"refresh_token": "r-token"}}))


# --- audit: the audit launch ---------------------------------------------------------------------


def fake_agy(home, body):
    bindir = home / "bin"
    bindir.mkdir(exist_ok=True)
    agy = bindir / "agy"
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
    why = agy_audit.audit("p", str(home), str(home / "log"), 5)
    assert why == REASON
    assert not (home / "called").exists()


def test_audit_runs_agy_outside_auto_mode_with_the_prompt_in_the_repo(
    home, on_path, tmp_path
):
    write_token(home)
    repo = tmp_path / "repo"
    repo.mkdir()
    on_path(fake_agy(home, RECORD))
    assert agy_audit.audit("audit it", str(repo), str(home / "log"), 7) is None
    seen = json.loads((home / "seen").read_text())
    argv = seen["argv"]
    assert argv[argv.index("-p") + 1] == "audit it"
    assert argv[argv.index("--model") + 1] == agy_session.MODEL
    assert argv[argv.index("--output-format") + 1] == "json"
    assert argv[argv.index("--print-timeout") + 1] == "7s"
    assert "--sandbox" not in argv
    assert argv[argv.index("--mode") + 1] == "accept-edits"
    assert "--disable-slash-commands" not in argv
    assert Path(seen["cwd"]).resolve() == repo.resolve()
    first = seen["path"].split(os.pathsep)[0]
    assert Path(first).name.startswith("agy-stubs-")


def test_audit_writes_stdout_and_stderr_to_the_log(home, on_path):
    write_token(home)
    on_path(fake_agy(home, "print('out')\nprint('err', file=sys.stderr)\n"))
    log = home / "log"
    assert agy_audit.audit("p", str(home), str(log), 5) is None
    assert sorted(log.read_text().split()) == ["err", "out"]


def test_audit_refuses_a_prompt_over_the_cap_before_any_process(home, on_path):
    write_token(home)
    on_path(fake_agy(home, "open(os.environ['HOME']+'/called','w')\n"))
    big = "x" * (agy_audit.MAX_AUDIT_PROMPT_BYTES + 1)
    why = agy_audit.audit(big, str(home), str(home / "log"), 5)
    assert "over 120000 bytes" in why
    assert not (home / "called").exists()
    assert agy_audit.audit("x" * 120_000, str(home), str(home / "log"), 5) is None


def test_audit_that_met_the_print_timeout_and_exited_0_is_a_failure(home, on_path):
    write_token(home)
    on_path(fake_agy(home, "time.sleep(2)\n"))
    assert (
        agy_audit.audit("p", str(home), str(home / "log"), 1)
        == "reached the print timeout"
    )


def test_audit_kills_an_agy_that_never_exits_with_its_process_group(
    home, on_path, monkeypatch
):
    write_token(home)
    monkeypatch.setattr(agy_audit, "KILL_GRACE", 1)
    body = (
        "import subprocess\n"
        "c = subprocess.Popen(['sleep', '300'])\n"
        "open(os.environ['HOME']+'/child','w').write(str(c.pid))\n"
        "time.sleep(300)\n"
    )
    on_path(fake_agy(home, body))
    why = agy_audit.audit("p", str(home), str(home / "log"), 1)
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
    assert agy_audit.audit("p", str(home), str(home / "log"), 5) == "agy quota reached"
    calls = [json.loads(x) for x in (home / "argvs").read_text().splitlines()]
    assert len(calls) == 1
    assert "/usage" not in calls[0]


def test_audit_exit_zero_with_a_quota_phrase_in_the_answer_succeeds(home, on_path):
    write_token(home)
    on_path(
        fake_agy(home, "print('the doc says: quota exceeded, RESOURCE_EXHAUSTED')\n")
    )
    assert agy_audit.audit("p", str(home), str(home / "log"), 5) is None


def test_audit_returns_a_non_zero_exit_code(home, on_path):
    write_token(home)
    on_path(fake_agy(home, "print('boom')\nsys.exit(3)\n"))
    assert "exited 3" in agy_audit.audit("p", str(home), str(home / "log"), 5)


# --- audit: the per-session permissions (#2593) --------------------------------------------------


def user_settings(home, text):
    path = home / ".gemini/antigravity-cli/settings.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def sent_permissions(home, on_path, repo):
    write_token(home)
    on_path(fake_agy(home, RECORD))
    assert agy_audit.audit("p", str(repo), str(home / "log"), 5) is None
    argv = json.loads((home / "seen").read_text())["argv"]
    return json.loads(argv[argv.index("--settings") + 1])["permissions"]


def test_audit_allows_every_read_command_and_mcp_and_denies_nothing_of_its_own(
    home, on_path
):
    (home / ".env").write_text("x")
    got = sent_permissions(home, on_path, home)
    assert got == {
        "allow": ["command(*)", "read_file(*)", "mcp(*)"],
        "deny": [],
        "ask": [],
    }


def test_audit_carries_the_users_own_rules_which_a_session_list_would_replace(
    home, on_path
):
    user_settings(
        home,
        json.dumps(
            {
                "permissions": {
                    "allow": ["command(gh pr view)"],
                    "deny": ["mcp(c4ai/crawl)"],
                    "ask": ["command(rm -rf)"],
                }
            }
        ),
    )
    got = sent_permissions(home, on_path, home)
    assert got["allow"] == [
        "command(gh pr view)",
        "command(*)",
        "read_file(*)",
        "mcp(*)",
    ]
    assert got["deny"] == ["mcp(c4ai/crawl)"]
    assert got["ask"] == ["command(rm -rf)"]


@pytest.mark.parametrize(
    "text",
    ["{not json", "[]", '{"permissions": []}', '{"permissions": {"deny": "mcp(x)"}}'],
)
def test_audit_refuses_user_settings_it_cannot_read_and_starts_no_agy(
    home, on_path, text
):
    write_token(home)
    user_settings(home, text)
    on_path(fake_agy(home, "open(os.environ['HOME']+'/called','w')\n"))
    why = agy_audit.audit("p", str(home), str(home / "log"), 5)
    assert "settings.json" in why, why
    assert not (home / "called").exists()


def test_audit_refuses_settings_too_big_for_one_argument(home, on_path):
    write_token(home)
    rules = ["command(" + "x" * 1000 + ")"] * 200
    user_settings(home, json.dumps({"permissions": {"allow": rules}}))
    on_path(fake_agy(home, "open(os.environ['HOME']+'/called','w')\n"))
    why = agy_audit.audit("p", str(home), str(home / "log"), 5)
    assert "over" in why and "bytes" in why, why
    assert not (home / "called").exists()


# --- bypass_reason: a command that left the mount sandbox (#2637) --------------------------------


def transcript(home, cid, calls=(), children=()):
    """`cid`'s transcript holding `calls`, and a subagent record for each of `children`."""
    system = home / agy_session.BRAIN / cid / ".system_generated"
    (system / "logs").mkdir(parents=True, exist_ok=True)
    step = {"type": "PLANNER_RESPONSE", "tool_calls": list(calls)}
    (system / "logs" / "transcript_full.jsonl").write_text(json.dumps(step) + "\n")
    for child in children:
        (system / "subagents").mkdir(exist_ok=True)
        (system / "subagents" / f"{child}.json").write_text("{}")


def command(bypass=None):
    args = {"CommandLine": "ls"}
    if bypass is not None:
        args["BypassSandbox"] = bypass
    return {"name": "run_command", "args": args}


SPAWN = {"name": "invoke_subagent", "args": {"Prompt": "p"}}


def answer_log(home, cid="c1"):
    log = home / "log"
    said = json.dumps({"conversation_id": cid, "status": "SUCCESS"})
    log.write_text(f"root agent idle\n{said}\n")
    return str(log)


@pytest.mark.parametrize("bypass", [None, False, "false"])
def test_a_run_whose_commands_stayed_sandboxed_has_no_bypass_reason(home, bypass):
    transcript(home, "c1", [command(bypass)])
    assert agy_audit.bypass_reason(answer_log(home)) is None


@pytest.mark.parametrize("bypass", [True, "true"])
def test_a_command_with_bypass_sandbox_is_named(home, bypass):
    transcript(home, "c1", [command(), command(bypass), command(bypass)])
    why = agy_audit.bypass_reason(answer_log(home))
    assert why == "bypassed the sandbox (BypassSandbox on 2 `run_command` calls)"


def test_a_bypass_in_a_subagents_subagent_is_named(home):
    transcript(home, "c1", [SPAWN], ["kid"])
    transcript(home, "kid", [SPAWN], ["grandkid"])
    transcript(home, "grandkid", [command(True)])
    why = agy_audit.bypass_reason(answer_log(home))
    assert why == "bypassed the sandbox (BypassSandbox on 1 `run_command` calls)"


@pytest.mark.parametrize(
    "written",
    [None, "", "{not json\n", "[1]\n", '{"tool_calls": [3]}\n'],
    ids=["missing", "empty", "not json", "not a step", "not a call"],
)
def test_a_transcript_that_cannot_be_read_is_never_no_bypass(home, written):
    if written is not None:
        transcript(home, "c1")
        logs = home / agy_session.BRAIN / "c1" / ".system_generated" / "logs"
        (logs / "transcript_full.jsonl").write_text(written)
    why = agy_audit.bypass_reason(answer_log(home))
    assert why.startswith("sandbox bypass not checked: cannot check "), why
    assert "transcript_full.jsonl" in why


def test_a_subagent_transcript_that_is_missing_is_not_checked(home):
    transcript(home, "c1", [SPAWN], ["kid"])
    why = agy_audit.bypass_reason(answer_log(home))
    assert why.startswith("sandbox bypass not checked: cannot check "), why
    assert "kid" in why


def test_a_subagent_call_with_no_record_is_not_checked(home):
    transcript(home, "c1", [SPAWN, SPAWN], ["kid"])
    transcript(home, "kid")
    why = agy_audit.bypass_reason(answer_log(home))
    assert why == (
        "sandbox bypass not checked: conversation c1 made 2 `invoke_subagent` calls"
        " and records 1 subagents"
    )


def test_a_bypass_is_still_named_when_another_transcript_cannot_be_read(home):
    transcript(home, "c1", [command(True), SPAWN], ["kid"])
    why = agy_audit.bypass_reason(answer_log(home))
    assert why.startswith("bypassed the sandbox (BypassSandbox on 1 "), why
    assert "; sandbox bypass not checked: cannot check " in why


@pytest.mark.parametrize(
    "text", ["", "noise\n", '{"status": "SUCCESS"}\n', '{"conversation_id": ""}\n']
)
def test_a_log_that_names_no_conversation_is_not_checked(home, text):
    (home / "log").write_text(text)
    why = agy_audit.bypass_reason(str(home / "log"))
    assert why == "sandbox bypass not checked: the log names no conversation"


def test_a_run_with_no_log_is_not_checked(home):
    why = agy_audit.bypass_reason(str(home / "log"))
    assert why.startswith("sandbox bypass not checked: cannot read "), why


def test_a_transcript_in_which_no_tool_call_is_found_is_not_checked(home):
    transcript(home, "c1")
    why = agy_audit.bypass_reason(answer_log(home))
    assert why == (
        "sandbox bypass not checked: no tool call found in the transcript of c1"
    )


def test_audit_says_when_it_has_started_agy_and_not_before(home, on_path):
    started = []
    on_path(fake_agy(home, ""))
    note = lambda: started.append(True)
    assert agy_audit.audit("p", str(home), str(home / "log"), 5, note) == REASON
    assert started == []
    write_token(home)
    assert agy_audit.audit("p", str(home), str(home / "log"), 5, note) is None
    assert started == [True]


# --- class check: a renamed `tool_calls` key is never read as clean (#2732) -----------------------


def walk_steps(key):
    """One walk as `agy` records it: the message, a sandboxed command under `key`, its result
    (a `GENERIC` step) and the answer."""
    return [
        {"type": "USER_INPUT", "status": "DONE", "content": "MSG S1"},
        {"type": "PLANNER_RESPONSE", "status": "DONE", key: [command()]},
        {"type": "GENERIC", "status": "DONE", "content": "hi"},
        {"type": "PLANNER_RESPONSE", "status": "DONE", "content": "S1"},
    ]


def verified(**how):
    try:
        agy_transcript.verify(
            {"conversation_id": "c1"}, "S1", ["MSG S1"], ["S1"], **how
        )
    except agy_session.Refused as e:
        return str(e)


def walked(home, steps):
    """`secret_read` over a step list: it takes calls, which `tool_calls` reads from the steps."""
    try:
        return agy_walk.secret_read(agy_transcript.tool_calls(steps), str(home))
    except ValueError as e:
        return str(e)


READERS = {
    "sealed verify": lambda home, steps: verified(),
    "verify with tools": lambda home, steps: verified(tools=True),
    "verify of a walk": lambda home, steps: verified(tools=True, walk_cwd=str(home)),
    "secret_read": walked,
    "bypass_reason": lambda home, steps: agy_audit.bypass_reason(answer_log(home)),
}

# The whole walk, and one cut off after its call, before any result was written.
LENGTHS = {"whole": 4, "cut off": 2}


def write_steps(home, cid, steps):
    path = home / agy_session.BRAIN / cid / ".system_generated" / "logs"
    (path / "transcript_full.jsonl").write_text(
        "".join(json.dumps(s) + "\n" for s in steps)
    )


def read_steps(home, reader, steps):
    transcript(home, "c1")
    write_steps(home, "c1", steps)
    return READERS[reader](home, steps)


@pytest.mark.parametrize("length", LENGTHS)
@pytest.mark.parametrize("reader", READERS)
def test_a_renamed_tool_calls_key_is_never_read_as_clean(home, reader, length):
    assert read_steps(home, reader, walk_steps("toolCalls")[: LENGTHS[length]])


# A sealed `verify` refuses any tool call, so it has no clean reading of a walk.
@pytest.mark.parametrize("reader", [r for r in READERS if r != "sealed verify"])
def test_the_same_steps_under_the_right_key_are_clean(home, reader):
    assert read_steps(home, reader, walk_steps("tool_calls")) is None


# The records reshaped as well as the key renamed: only the result still shows a tool ran.
@pytest.mark.parametrize("reader", [r for r in READERS if r != "bypass_reason"])
def test_a_tool_result_with_no_readable_call_is_refused_for_it(home, reader):
    steps = walk_steps("tool_calls")
    steps[1] = {**steps[1], "tool_calls": [], "actions": [{"tool": "run_command"}]}
    assert "a tool result and no tool call" in read_steps(home, reader, steps)


@pytest.mark.parametrize("length", LENGTHS)
def test_a_subagents_renamed_key_is_not_hidden_by_the_roots_calls(home, length):
    transcript(home, "c1", [SPAWN], ["kid"])
    transcript(home, "kid")
    write_steps(home, "kid", walk_steps("toolCalls")[: LENGTHS[length]])
    why = agy_audit.bypass_reason(answer_log(home))
    assert why is not None
    assert why.startswith("sandbox bypass not checked: cannot check "), why


def test_ask_passes_custom_model_and_reads_multiline_json_response(home, on_path):
    write_token(home)
    on_path(
        fake_agy(
            home,
            RECORD
            + "print('noise on stderr')\n"
            + "print(json.dumps({'status': 'SUCCESS', 'response': 'done'}, indent=2))\n",
        )
    )
    log = home / "ask.log"
    log.write_text("header\n")
    code, text = agy_audit.ask(
        "choose", str(home), str(log), 5, model="gemini-helium-high"
    )
    assert (code, text) == (0, "done")
    argv = json.loads((home / "seen").read_text())["argv"]
    assert argv[argv.index("--model") + 1] == "gemini-helium-high"
    assert "header\n" in log.read_text() and "noise on stderr" in log.read_text()


def test_ask_raises_quota_reached_even_on_exit_zero_error_result(home, on_path):
    write_token(home)
    on_path(
        fake_agy(
            home,
            "print(json.dumps({'status': 'ERROR', 'error': 'RESOURCE_EXHAUSTED: quota reached'}))\n",
        )
    )
    with pytest.raises(agy_session.QuotaReached, match="agy quota reached"):
        agy_audit.ask("choose", str(home), str(home / "ask.log"), 5)


@pytest.mark.parametrize(
    "payload, expected",
    [
        (
            {"status": "SUCCESS", "response": "ok", "denied_actions": ["command"]},
            "denied action",
        ),
        ({"status": "SUCCESS", "response": "   "}, "empty answer"),
        ({"status": "SUCCESS", "response": 42}, "empty answer"),
        ({"status": "ERROR", "response": "ok"}, "returned ERROR"),
        ({"response": "ok"}, "returned None"),
    ],
)
def test_ask_refuses_denied_empty_non_success_and_missing_status(
    home, on_path, payload, expected
):
    write_token(home)
    on_path(fake_agy(home, f"print(json.dumps({payload!r}))\n"))
    with pytest.raises(agy_session.Refused, match=expected):
        agy_audit.ask("choose", str(home), str(home / "ask.log"), 5)


def test_ask_raises_quota_reached_when_status_omitted_with_quota_error(home, on_path):
    write_token(home)
    on_path(
        fake_agy(
            home,
            "print(json.dumps({'error': 'RESOURCE_EXHAUSTED: quota reached'}))\n",
        )
    )
    with pytest.raises(agy_session.QuotaReached, match="agy quota reached"):
        agy_audit.ask("choose", str(home), str(home / "ask.log"), 5)


def test_audit_reads_an_exit_zero_quota_error_as_quota_even_past_the_timeout(
    home, on_path
):
    write_token(home)
    on_path(
        fake_agy(
            home,
            "time.sleep(2)\n"
            "print(json.dumps({'status': 'ERROR', 'error': 'RESOURCE_EXHAUSTED'}))\n",
        )
    )
    why = agy_audit.audit("p", str(home), str(home / "log"), 1)
    assert why == agy_audit.QUOTA_REASON


def test_audit_reads_an_exit_zero_non_success_status_as_a_failure(home, on_path):
    write_token(home)
    on_path(fake_agy(home, "print(json.dumps({'status': 'ERROR', 'error': 'boom'}))\n"))
    why = agy_audit.audit("p", str(home), str(home / "log"), 5)
    assert why == "`agy` returned ERROR: boom"


def test_audit_reads_a_non_zero_exit_with_a_quota_phrase_as_quota_past_the_timeout(
    home, on_path
):
    write_token(home)
    on_path(fake_agy(home, "time.sleep(2)\nprint('quota exceeded')\nsys.exit(1)\n"))
    assert (
        agy_audit.audit("p", str(home), str(home / "log"), 1) == agy_audit.QUOTA_REASON
    )


def test_audit_reads_an_exit_zero_answer_with_no_status_as_a_failure(home, on_path):
    write_token(home)
    on_path(fake_agy(home, "print(json.dumps({'error': 'boom'}))\n"))
    why = agy_audit.audit("p", str(home), str(home / "log"), 5)
    assert why == "`agy` returned None: boom"


def test_audit_with_a_conversation_continues_it(home, on_path, tmp_path):
    write_token(home)
    on_path(fake_agy(home, RECORD))
    assert (
        agy_audit.audit("p", str(home), str(home / "log"), 5, conversation="c-1")
        is None
    )
    argv = json.loads((home / "seen").read_text())["argv"]
    assert argv[argv.index("--conversation") + 1] == "c-1"


def test_conversation_id_is_the_last_one_a_log_names(tmp_path):
    log = tmp_path / "log"
    log.write_text('noise\n{"conversation_id": "a"}\n{"conversation_id": "b"}\n')
    assert agy_audit.conversation_id(str(log)) == "b"
    log.write_text('{"status": "SUCCESS"}\n')
    assert agy_audit.conversation_id(str(log)) is None
    assert agy_audit.conversation_id(str(tmp_path / "missing")) is None

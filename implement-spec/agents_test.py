"""Tests for agent counting and the worker probes: the process, herdr and
session-file counts, and `_proc_start`'s read of a fake `/proc`.
The `loop.py box` CLI that reads them is tested in `loop_test.py`.
"""

import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agents
import box_caps
import runfile


@pytest.fixture(autouse=True)
def empty_run_cache(tmp_path, monkeypatch):
    """No run file unless a test writes one: `agent_count` reads the cache."""
    monkeypatch.setenv("SPEC_RUN_CACHE_DIR", str(tmp_path / "no-runs"))


@pytest.fixture
def tmp(tmp_path):
    """`tmp_path` as the string the helpers here join paths onto."""
    return str(tmp_path)


def test_agent_processes_are_counted_by_command_name_not_arguments():
    listing = "bash\nclaude\nnode\nclaude\nchrome\nclaude-hook\n"
    assert agents.count_agent_processes(lambda cmd: (0, listing)) == 2


# The last: a healthy listing with no claude in it. The controller is one,
# so zero means the name did not match, and reading it as zero agents
# would switch the cap off.
@pytest.mark.parametrize(
    "failed", [(1, ""), (0, ""), (1, "bash\nclaude\n"), (0, "bash\nnode\n" * 95)]
)
def test_an_unmeasurable_box_is_a_refusal_not_zero_agents(failed):
    with pytest.raises(agents.AgentError) as exc:
        agents.count_agent_processes(lambda cmd: failed)
    assert "count" in str(exc.value) and "--processes" in str(exc.value)


def herdr_listing(*agents):
    """A `herdr agent list` answer: one entry per (session_id, status)."""
    return json.dumps(
        {
            "result": {
                "agents": [
                    {
                        "name": f"a{i}",
                        "agent_status": status,
                        "agent_session": {"value": sid},
                    }
                    for i, (sid, status) in enumerate(agents)
                ]
            }
        }
    )


def pid_comm_listing(*pids, comm="claude", others=(("9", "bash"),)):
    """A `ps -eo pid,comm` answer: one `claude` line per pid given, plus
    whatever non-claude lines `others` names."""
    lines = [f"{pid} {comm}" for pid in pids]
    lines += [f"{pid} {name}" for pid, name in others]
    return "\n".join(lines) + "\n"


def sessions_map(mapping):
    """A `sessions` stand-in: `{sessionId: pid}` returned as-is, the
    contract `count_working_herdr_agents` reads the registry through."""
    return lambda: dict(mapping)


def test_working_herdr_agents_counts_working_panes_plus_unlisted_pids():
    # sid-A -> pid 100, working; sid-B -> pid 101, idle (matched, not
    # working); pid 102 is a claude process no listed pane resolves to (a
    # subagent or headless run) and fail-closes as working.
    listing = herdr_listing(("sid-A", "working"), ("sid-B", "idle"))
    ps = lambda cmd: (0, pid_comm_listing(100, 101, 102))
    herdr = lambda cmd: (0, listing)
    sessions = sessions_map({"sid-A": 100, "sid-B": 101})
    working, unlisted = agents.count_working_herdr_agents(
        ps=ps, herdr=herdr, sessions=sessions
    )
    assert (working, unlisted) == (1, 1), (working, unlisted)


def test_an_unresolvable_listed_pane_fails_closed_as_working():
    # sid-A resolves and is working (so the listing is not a total
    # mismatch); sid-B cannot be resolved to any pid at all and fails
    # closed as working rather than being dropped.
    listing = herdr_listing(("sid-A", "working"), ("sid-B", "idle"))
    ps = lambda cmd: (0, pid_comm_listing(100, 101, 102))
    herdr = lambda cmd: (0, listing)
    sessions = sessions_map({"sid-A": 100})
    working, unlisted = agents.count_working_herdr_agents(
        ps=ps, herdr=herdr, sessions=sessions
    )
    assert (working, unlisted) == (2, 2), (working, unlisted)


def test_a_matched_but_all_idle_listing_is_trusted_at_zero_working():
    listing = herdr_listing(("sid-A", "idle"), ("sid-B", "done"))
    ps = lambda cmd: (0, pid_comm_listing(100, 101))
    herdr = lambda cmd: (0, listing)
    sessions = sessions_map({"sid-A": 100, "sid-B": 101})
    working, unlisted = agents.count_working_herdr_agents(
        ps=ps, herdr=herdr, sessions=sessions
    )
    assert (working, unlisted) == (0, 0), (working, unlisted)


def test_a_resolved_pane_with_no_or_unknown_status_counts_as_working():
    # A missing agent_status and an unrecognised string are neither
    # "idle" nor "done" — only those two exclude a pane, so both count.
    panes = [
        {"name": "a0", "agent_session": {"value": "sid-A"}},
        {"name": "a1", "agent_status": "wedged", "agent_session": {"value": "sid-B"}},
    ]
    listing = json.dumps({"result": {"agents": panes}})
    ps = lambda cmd: (0, pid_comm_listing(100, 101))
    herdr = lambda cmd: (0, listing)
    sessions = sessions_map({"sid-A": 100, "sid-B": 101})
    working, unlisted = agents.count_working_herdr_agents(
        ps=ps, herdr=herdr, sessions=sessions
    )
    assert (working, unlisted) == (2, 0), (working, unlisted)


def test_a_stale_session_record_does_not_swallow_a_live_unlisted_pid(tmp):
    # sid-A's registry record claims pid 100, but its procStart is stale
    # (pid 100 is now a different, unlisted claude process — a WSL restart
    # or an ordinary pid reuse). sid-B is a genuine, valid match, so the
    # listing is not a total mismatch. Before the fix, the stale record
    # resolved anyway, pid 100 landed in matched_pids, dropped out of
    # unlisted, and sid-A's idle status added nothing — the live process
    # at pid 100 went uncounted entirely.
    with Path(tmp, "100.json").open("w") as fh:
        json.dump({"pid": 100, "sessionId": "sid-A", "procStart": "111"}, fh)
    with Path(tmp, "101.json").open("w") as fh:
        json.dump({"pid": 101, "sessionId": "sid-B", "procStart": "222"}, fh)
    proc_start = lambda pid: "222" if pid == 101 else "999"
    sessions = lambda: agents._session_pids(tmp, proc_start=proc_start)
    listing = herdr_listing(("sid-A", "idle"), ("sid-B", "working"))
    ps = lambda cmd: (0, pid_comm_listing(100, 101))
    herdr = lambda cmd: (0, listing)
    working, unlisted = agents.count_working_herdr_agents(
        ps=ps, herdr=herdr, sessions=sessions
    )
    # pid 100 is no longer silently absorbed by sid-A's stale match —
    # it counts, via unlisted; sid-A's own pane fails closed as
    # working too, since it could not be resolved to any pid at all.
    assert unlisted == 1, (working, unlisted)
    assert working == 2, (working, unlisted)


# Empty, and non-empty-but-unresolvable, are the same failure: herdr's
# registry reads as broken, not the box as idle.
@pytest.mark.parametrize(
    "listing", [herdr_listing(), herdr_listing(("sid-Z", "working"))]
)
def test_a_herdr_listing_that_matches_none_of_the_boxs_pids_is_a_refusal(listing):
    ps = lambda cmd: (0, pid_comm_listing(100, 101))
    with pytest.raises(agents.AgentError) as exc:
        agents.count_working_herdr_agents(
            ps=ps, herdr=lambda cmd: (0, listing), sessions=sessions_map({})
        )
    assert "claude pid" in str(exc.value) or "none" in str(exc.value)


@pytest.mark.parametrize(
    "failed",
    [
        (1, ""),
        (0, "not json"),
        (0, json.dumps({"result": {}})),
        (0, json.dumps({"error": {"code": "some_error"}})),
        (0, json.dumps({"result": {"agents": "nope"}})),
    ],
)
def test_an_unreadable_herdr_listing_is_a_refusal_not_zero_agents(failed):
    ps = lambda cmd: (0, pid_comm_listing(100))
    with pytest.raises(agents.AgentError) as exc:
        agents.count_working_herdr_agents(
            ps=ps, herdr=lambda cmd: failed, sessions=sessions_map({})
        )
    assert "herdr agent list" in str(exc.value)


@pytest.mark.parametrize("failed", [(1, ""), (0, "")])
def test_working_herdr_agents_refuses_when_ps_pid_listing_cannot_be_taken(failed):
    herdr = lambda cmd: (0, herdr_listing())
    with pytest.raises(agents.AgentError) as exc:
        agents.count_working_herdr_agents(
            ps=lambda cmd: failed, herdr=herdr, sessions=sessions_map({})
        )
    assert "pid" in str(exc.value)


def test_session_pids_reads_the_registry_directory_given(tmp):
    with Path(tmp, "100.json").open("w") as fh:
        json.dump({"pid": 100, "sessionId": "sid-A", "procStart": "111"}, fh)
    # Not a session file; skipped rather than raising.
    with Path(tmp, "not-json.json").open("w") as fh:
        fh.write("{not json")
    with Path(tmp, "ignored.txt").open("w") as fh:
        fh.write("100")
    proc_start = lambda pid: "111" if pid == 100 else None
    assert agents._session_pids(tmp, proc_start=proc_start) == {"sid-A": 100}


def test_session_pids_drops_a_record_whose_procstart_no_longer_matches(tmp):
    # pid 100 is alive, but `/proc`'s own start-time fingerprint no longer
    # matches the registry record's — a WSL restart or an ordinary pid
    # reuse left a stale record behind, now naming a different process.
    with Path(tmp, "100.json").open("w") as fh:
        json.dump({"pid": 100, "sessionId": "sid-A", "procStart": "111"}, fh)
    proc_start = lambda pid: "999"
    assert agents._session_pids(tmp, proc_start=proc_start) == {}


def test_session_pids_on_a_missing_directory_is_an_empty_mapping():
    assert agents._session_pids("/no/such/registry/dir") == {}


def idle_box_listing(agents):
    """~190 OS processes, `agents` of them claude sessions."""
    others = ["bash", "node"] * ((190 - agents) // 2)
    return "\n".join(["claude"] * agents + others) + "\n"


def dual_ps(pid_out, comm_out):
    """A `ps` stand-in for `agent_count`'s two call shapes: `pid,comm` for
    the herdr path, bare `comm=` for the process-count fallback."""

    def ps(cmd):
        return (0, pid_out) if "pid,comm" in cmd else (0, comm_out)

    return ps


def test_agent_count_prefers_herdrs_working_plus_unlisted_over_ps_alone():
    class Args:
        processes = None

    listing = herdr_listing(("sid-A", "working"), ("sid-B", "idle"))
    ps = dual_ps(pid_comm_listing(100, 101, 102), "claude\nclaude\nclaude\nbash\n")
    count, counter, working, unlisted = agents.agent_count(
        Args,
        herdr=lambda cmd: (0, listing),
        ps=ps,
        sessions=sessions_map({"sid-A": 100, "sid-B": 101}),
    )
    assert (count, working, unlisted) == (2, 1, 1)
    assert box_caps.box_check(count, 0, counter=counter)["ok"] is True
    assert "herdr" in counter and "working" in counter


def test_agent_count_falls_back_to_the_process_count_when_herdr_cannot_answer():
    class Args:
        processes = None

    idle = idle_box_listing(19)
    count, counter, working, unlisted = agents.agent_count(
        Args,
        herdr=lambda cmd: (1, "herdr: connection refused"),
        ps=lambda cmd: (0, idle),
    )
    assert count == 19
    assert (working, unlisted) == (None, None)
    assert box_caps.box_check(count, 0, counter=counter)["ok"] is True
    count, counter, working, unlisted = agents.agent_count(
        Args, herdr=lambda cmd: (1, ""), ps=lambda cmd: (0, idle_box_listing(28))
    )
    refused = box_caps.box_check(count, 0, counter=counter)
    assert refused["ok"] is False
    assert "28 agent processes" in refused["refusals"][0], refused
    assert "comm=" in refused["refusals"][0], refused
    assert "herdr" in refused["refusals"][0], refused


def test_a_processes_override_of_zero_is_used_not_measured():
    class Args:
        processes = 0

    got = agents.agent_count(Args, herdr=lambda cmd: (1, ""), ps=lambda cmd: (1, ""))
    assert got == (0, "passed by --processes", None, None), got


def fake_proc(root, pid, comm, start="4242"):
    """A `/proc/<pid>/stat` under `root`: pid, `(comm)`, then fields 3-22,
    field 22 being `start`."""
    Path(root, str(pid)).mkdir(parents=True)
    rest = ["S"] + [str(n) for n in range(4, 22)] + [start, "99", "100"]
    with Path(root, str(pid), "stat").open("w") as fh:
        fh.write(f"{pid} ({comm}) " + " ".join(rest) + "\n")


@pytest.mark.parametrize("comm", ["claude", "a b) (c", "x)"])
def test_proc_start_reads_field_22_past_the_last_paren(tmp, comm):
    # A comm with spaces or a `)` of its own would shift every field of a
    # whitespace split; the read splits on the last `)` instead.
    fake_proc(tmp, 100, comm)
    assert agents._proc_start(100, proc_root=tmp) == "4242"


def test_proc_start_is_none_for_a_gone_process(tmp):
    assert agents._proc_start(100, proc_root=tmp) is None


@pytest.mark.parametrize("text", ["100 claude S 4 5\n", "100 (claude) S 4 5\n"])
def test_proc_start_is_none_for_a_stat_it_cannot_read(tmp, text):
    Path(tmp, "100").mkdir(parents=True)
    with Path(tmp, "100", "stat").open("w") as fh:
        fh.write(text)
    assert agents._proc_start(100, proc_root=tmp) is None


def test_session_pids_validates_records_against_a_fake_proc(tmp_path):
    # The registry read end to end through `_proc_start`: a record whose
    # procStart matches the fake `/proc` resolves, a stale one and one
    # whose pid is gone do not.
    proc, reg = tmp_path / "proc", tmp_path / "sessions"
    reg.mkdir()
    fake_proc(str(proc), 100, "claude", start="111")
    fake_proc(str(proc), 101, "claude", start="999")
    for pid, sid in ((100, "sid-A"), (101, "sid-B"), (102, "sid-C")):
        (reg / f"{pid}.json").write_text(
            json.dumps({"pid": pid, "sessionId": sid, "procStart": "111"})
        )
    got = agents._session_pids(
        str(reg), proc_start=lambda pid: agents._proc_start(pid, str(proc))
    )
    assert got == {"sid-A": 100}


@pytest.mark.parametrize(
    "answer",
    [
        '{"result":{"agent":{"agent_status":"working"}}}',
        '{"result":{"agent":"claude","agent_status":"working"}}',  # the flat shape
    ],
)
def test_herdr_get_reads_both_answer_shapes_as_working(tmp_path, monkeypatch, answer):
    herdr = tmp_path / "herdr"
    herdr.write_text(f"#!/bin/sh\necho '{answer}'\n")
    herdr.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    assert agents.verdict(agents.herdr_get("w", timeout=10)) == ("working", "working")


def ps_table(*rows):
    return (
        0,
        "".join(f"{pid} {ppid} {comm} {args}\n" for pid, ppid, comm, args in rows),
    )


def session_answer(sid):
    return {
        "result": {"agent": {"agent_status": "idle", "agent_session": {"value": sid}}}
    }


def test_live_jobs_reads_shell_children_of_the_session_and_ignores_mcp_servers():
    table = ps_table(
        (100, 1, "claude", "claude"),
        (101, 100, "uv", "uv tool uvx google-docs-mcp"),
        (102, 100, "bash", "/bin/bash -c source snap && node --test"),
        (103, 102, "node", "node --test suites"),
        (200, 1, "claude", "claude"),
        (201, 200, "uv", "uv tool uvx google-docs-mcp"),
    )
    sessions = lambda: {"sid-1": 100, "sid-2": 200}
    assert (
        agents.live_jobs(
            session_answer("sid-2"), sessions=sessions, ps=lambda cmd: table
        )
        == []
    )
    found = agents.live_jobs(
        session_answer("sid-1"), sessions=sessions, ps=lambda cmd: table
    )
    assert len(found) == 1 and "node --test suites" in found[0], found


def test_live_jobs_refuses_an_unresolvable_session_or_a_failed_ps():
    with pytest.raises(agents.AgentError):
        agents.live_jobs(
            session_answer("nope"), sessions=dict, ps=lambda cmd: (0, "1 0 a b\n")
        )
    with pytest.raises(agents.AgentError):
        agents.live_jobs(
            session_answer("s"), sessions=lambda: {"s": 5}, ps=lambda cmd: (1, "")
        )


def subagent_run(root, run_id, *clumps):
    """A run file under `root` holding one subagent clump per ticket given;
    `(ticket, "closed")` settles it."""
    runfile.start(run_id, 2, repo=str(Path(__file__).resolve().parent), root=root)
    for ticket, state in clumps:
        agent = f"a{ticket}"
        runfile.clump(
            run_id,
            [ticket],
            f"/w/.claude/worktrees/agent-{agent}",
            agent,
            root=root,
        )
        if state == "closed":
            runfile.close(run_id, ticket, "abandoned", root=root)


def test_run_file_subagents_counts_unsettled_clumps_across_run_files(tmp):
    subagent_run(tmp, "run-a", (901, None), (902, "closed"))
    subagent_run(tmp, "run-b", (903, None))
    assert agents.run_file_subagents(tmp) == 2


def test_run_file_subagents_skips_json_that_is_no_run_file(tmp):
    subagent_run(tmp, "run-a", (901, None))
    Path(tmp, "burn.candidates.json").write_text("[1, 2]")
    assert agents.run_file_subagents(tmp) == 1


def test_run_file_subagents_is_zero_for_no_cache_directory(tmp):
    assert agents.run_file_subagents(os.path.join(tmp, "absent")) == 0


@pytest.mark.parametrize("text", ["{not json", '{"run_id": "broken"}'])
def test_run_file_subagents_refuses_a_run_file_it_cannot_read(tmp, text):
    subagent_run(tmp, "run-a", (901, None))
    Path(tmp, "broken.json").write_text(text)
    with pytest.raises(agents.AgentError, match="broken.json"):
        agents.run_file_subagents(tmp)


def test_agent_count_adds_unsettled_subagent_clumps_to_the_herdr_count(tmp):
    class Args:
        processes = None

    subagent_run(tmp, "run-a", (901, None), (902, None), (903, "closed"))
    listing = herdr_listing(("sid-A", "working"))
    ps = dual_ps(pid_comm_listing(100), "claude\n")
    count, _counter, working, unlisted = agents.agent_count(
        Args,
        herdr=lambda cmd: (0, listing),
        ps=ps,
        sessions=sessions_map({"sid-A": 100}),
        runs_root=tmp,
    )
    assert (count, working, unlisted) == (3, 3, 0)


def test_agent_count_adds_them_to_the_fallback_count_and_refuses_on_a_bad_run_file(tmp):
    class Args:
        processes = None

    subagent_run(tmp, "run-a", (901, None))
    count, _c, _w, _u = agents.agent_count(
        Args,
        herdr=lambda cmd: (1, ""),
        ps=lambda cmd: (0, idle_box_listing(5)),
        runs_root=tmp,
    )
    assert count == 6
    Path(tmp, "broken.json").write_text('{"run_id": "broken"}')
    with pytest.raises(agents.AgentError):
        agents.agent_count(
            Args,
            herdr=lambda cmd: (1, ""),
            ps=lambda cmd: (0, idle_box_listing(5)),
            runs_root=tmp,
        )

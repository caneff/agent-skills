"""Contract tests for flow/bin/mcp-exit-log (#2349).

Each test runs the wrapper the way the MCP registration does, as a process in
front of a stand-in server, with HOME pointed at a temp directory.
"""

import json
import os
import re
import select
import signal
import subprocess
import sys
import time
from pathlib import Path

SCRIPT = Path(__file__).with_name("mcp-exit-log")


def argv(server_code):
    """The wrapper's command line in front of a Python stand-in server."""
    return [sys.executable, str(SCRIPT), "srv", sys.executable, "-c", server_code]


def run(tmp_path, server_code, stdin=b""):
    return subprocess.run(
        argv(server_code),
        input=stdin,
        capture_output=True,
        env={**os.environ, "HOME": str(tmp_path)},
        timeout=30,
    )


def records(tmp_path):
    log = tmp_path / ".cache" / "mcp-exit" / "srv.log"
    return [json.loads(line) for line in log.read_text().splitlines()]


def test_a_clean_exit_is_logged_and_stdio_passes_through(tmp_path):
    echo = (
        "import sys; data = sys.stdin.buffer.read(); "
        "sys.stdout.buffer.write(data); sys.stderr.write('bye\\n')"
    )
    done = run(tmp_path, echo, stdin=b'{"id":1}\r\n\x00\xff')

    assert done.returncode == 0
    assert done.stdout == b'{"id":1}\r\n\x00\xff'
    assert done.stderr == b"bye\n"
    [record] = records(tmp_path)
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", record.pop("time"))
    assert record == {"exit": 0, "client": os.getpid(), "stderr": ["bye"]}


def test_a_failing_exit_is_logged_with_its_code_and_last_stderr_lines(tmp_path):
    fail = (
        "import sys; [sys.stderr.write(f'line {i}\\n') for i in range(30)]; sys.exit(3)"
    )
    done = run(tmp_path, fail)

    assert done.returncode == 3
    assert done.stderr.decode().splitlines() == [f"line {i}" for i in range(30)]
    [record] = records(tmp_path)
    assert record["exit"] == 3
    assert record["stderr"] == [f"line {i}" for i in range(10, 30)]


def test_a_killed_server_is_logged_with_the_signal(tmp_path):
    die = (
        "import os, signal, sys; sys.stderr.write('going\\n'); sys.stderr.flush(); "
        "os.kill(os.getpid(), signal.SIGKILL)"
    )
    done = run(tmp_path, die)

    assert done.returncode == 128 + signal.SIGKILL
    [record] = records(tmp_path)
    assert record["signal"] == "SIGKILL"
    assert "exit" not in record
    assert record["stderr"] == ["going"]


def start(tmp_path, server_code):
    return subprocess.Popen(
        argv(server_code),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env={**os.environ, "HOME": str(tmp_path)},
    )


def test_stderr_without_a_newline_is_passed_through_while_the_server_runs(tmp_path):
    wrapper = start(
        tmp_path,
        "import sys; sys.stderr.write('half'); sys.stderr.flush(); sys.stdin.read()",
    )
    readable, _, _ = select.select([wrapper.stderr], [], [], 10)
    early = os.read(wrapper.stderr.fileno(), 100) if readable else b""
    wrapper.communicate(timeout=10)

    assert early == b"half"
    assert records(tmp_path)[0]["stderr"] == ["half"]


def test_a_signal_to_the_wrapper_reaches_the_server_and_is_recorded(tmp_path):
    wrapper = start(tmp_path, "import time; print('up', flush=True); time.sleep(20)")
    assert wrapper.stdout.readline() == b"up\n"
    wrapper.send_signal(signal.SIGTERM)
    wrapper.communicate(timeout=10)

    assert wrapper.returncode == 128 + signal.SIGTERM
    [record] = records(tmp_path)
    assert record["signal"] == "SIGTERM"
    assert record["received"] == "SIGTERM"


def test_a_server_that_cannot_start_is_logged(tmp_path):
    done = subprocess.run(
        [sys.executable, str(SCRIPT), "srv", str(tmp_path / "gone.exe")],
        capture_output=True,
        env={**os.environ, "HOME": str(tmp_path)},
        timeout=30,
    )

    assert done.returncode == 127
    assert b"gone.exe" in done.stderr
    [record] = records(tmp_path)
    assert record["exit"] == 127
    assert "gone.exe" in record["error"]


def test_a_child_left_holding_stderr_does_not_delay_the_record(tmp_path):
    orphan = (
        "import subprocess, sys; "
        "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(20)'], "
        "stdout=subprocess.DEVNULL); print(p.pid, flush=True); sys.exit(4)"
    )
    wrapper = start(tmp_path, orphan)
    pid = int(wrapper.stdout.readline())
    try:
        assert wrapper.wait(timeout=10) == 4
        assert records(tmp_path)[0]["exit"] == 4
    finally:
        os.kill(pid, signal.SIGKILL)


def test_an_unwritable_log_keeps_the_server_exit_code_and_says_so(tmp_path):
    (tmp_path / ".cache").write_text("a file where the log directory goes")
    done = run(tmp_path, "raise SystemExit(5)")

    assert done.returncode == 5
    assert b"mcp-exit-log: cannot write" in done.stderr


def test_a_signal_after_the_server_has_exited_is_not_blamed_for_the_end(tmp_path):
    # The sleeping child holds stderr, so the wrapper is still draining it.
    server = (
        "import os, subprocess, sys; "
        "p = subprocess.Popen(['sleep', '20'], stdout=subprocess.DEVNULL); "
        "print(os.getpid(), p.pid, flush=True); sys.exit(4)"
    )
    wrapper = start(tmp_path, server)
    server_pid, orphan_pid = map(int, wrapper.stdout.readline().split())
    try:
        deadline = time.monotonic() + 10
        while Path(f"/proc/{server_pid}").exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        wrapper.send_signal(signal.SIGTERM)

        assert wrapper.wait(timeout=10) == 4
        [record] = records(tmp_path)
        assert record["exit"] == 4
        assert "received" not in record
    finally:
        os.kill(orphan_pid, signal.SIGKILL)


def test_stderr_written_just_after_the_server_exits_is_recorded(tmp_path):
    late = (
        "import subprocess; "
        "subprocess.Popen(['sh', '-c', 'sleep 0.3; echo late >&2'], "
        "stdout=subprocess.DEVNULL)"
    )
    done = run(tmp_path, late)

    assert done.stderr == b"late\n"
    assert records(tmp_path)[0]["stderr"] == ["late"]


# Sends the wrapper a signal in the gap between its handlers going in and the
# server existing, which no outside sender can hit on purpose.
SIGNAL_DURING_START = """
import runpy, signal, subprocess, sys
real = subprocess.Popen
def late(*args, **kwargs):
    signal.raise_signal(signal.SIGTERM)
    return real(*args, **kwargs)
subprocess.Popen = late
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""


def test_a_signal_while_the_server_is_starting_still_reaches_it(tmp_path):
    command = argv("import time; time.sleep(20)")[1:]
    done = subprocess.run(
        [sys.executable, "-c", SIGNAL_DURING_START, *command],
        capture_output=True,
        env={**os.environ, "HOME": str(tmp_path)},
        timeout=10,
    )

    assert done.returncode == 128 + signal.SIGTERM
    assert records(tmp_path)[0]["received"] == "SIGTERM"


def test_a_client_that_closed_stderr_still_gets_a_record(tmp_path):
    wrapper = start(tmp_path, "import sys; sys.stdin.read(); sys.stderr.write('x\\n')")
    wrapper.stderr.close()
    wrapper.stdin.close()

    assert wrapper.wait(timeout=10) == 0
    assert records(tmp_path)[0]["stderr"] == ["x"]

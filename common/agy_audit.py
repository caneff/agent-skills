"""The unsandboxed `agy` audit launch (#2478), the long-run counterpart of `agy_session.run`.

Kept beside `agy_session.py`, not in it: that file is over the size cap and may not grow
(`tests/file-size-exceptions.txt`). It goes through `agy_session.launch_env`, so the login check,
the browser-opener stubs and the `HERDR_*` drop apply as for every other launch."""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agy_session
import shellcmd

MAX_AUDIT_PROMPT_BYTES = 120_000
KILL_GRACE = 30


def audit(prompt: str, repo: str, log: str, timeout: int) -> str | None:
    """Start one unsandboxed `agy` audit session in `repo`; None on success, else why it failed.

    argv is `agy -p <prompt> --model MODEL --output-format json --print-timeout <timeout>s`: no
    `--sandbox` (a sandboxed `agy` cannot read ~/.agents/skills or reach the network, probed
    2026-12-11) and slash commands left on. stdout and stderr go to the file `log`. It runs inside
    `launch_env`, so no login means no `agy` process. There is no usage reading and no Budget
    (ruled 2026-12-11). `agy` cancels a turn at its print timeout and still exits 0, so a run
    whose wall time reached `timeout` is a failure; the quota phrases (`agy_session.QUOTA`) count
    only on a failed exit, as in `run`, so an answer that quotes one is not a quota failure; its process group is killed at
    `timeout + KILL_GRACE`, as `run` does. `run` is unchanged."""
    if len(prompt.encode()) > MAX_AUDIT_PROMPT_BYTES:
        return f"prompt over {MAX_AUDIT_PROMPT_BYTES} bytes: `agy` was not started"
    argv = [
        "agy", "-p", prompt,
        "--model", agy_session.MODEL,
        "--output-format", "json",
        "--print-timeout", f"{timeout}s",
    ]  # fmt: skip
    try:
        with (
            agy_session.launch_env({**shellcmd.scrubbed_env(), "PWD": repo}) as env,
            Path(log).open("w+", errors="replace") as out,
        ):
            started = time.monotonic()
            proc = subprocess.Popen(
                argv,
                cwd=repo,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
            hung = False
            try:
                proc.wait(timeout=timeout + KILL_GRACE)
            except subprocess.TimeoutExpired:
                hung = True
            finally:
                elapsed = time.monotonic() - started
                with contextlib.suppress(OSError):  # whatever it started goes with it
                    os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
            out.seek(0)
            said = out.read()
    except agy_session.Refused as e:
        return str(e)
    except OSError as e:
        return f"cannot run `agy`: {e}"
    if hung:
        return f"`agy` did not finish in {timeout + KILL_GRACE}s"
    if elapsed >= timeout:
        return "reached the print timeout"
    if proc.returncode != 0:
        if agy_session.QUOTA.search(said):
            return "agy quota reached"
        return f"`agy` exited {proc.returncode}"
    return None

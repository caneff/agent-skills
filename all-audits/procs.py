"""How the sweep driver and its modules start a child process: never with
a leaked git-redirecting variable in its environment."""

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).absolute().parent / ".." / "common"))

from shellcmd import GIT_REDIRECT_VARS, scrubbed_env  # noqa: F401  (one definition: common/shellcmd.py)


def claude_env():
    """`scrubbed_env` plus an unlimited `claude -p` background-task wait:
    an audit fans out shards that outlive `claude -p`'s 600 s
    default wait ceiling, which terminates the process with no report; `0`
    waits forever."""
    return {**scrubbed_env(), "CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS": "0"}


def run(cmd, cwd=None, env=None):
    return subprocess.run(
        cmd,
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
        env=env or scrubbed_env(),
    )

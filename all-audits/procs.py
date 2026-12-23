"""How the sweep driver and its modules start a child process: never with
a leaked git-redirecting variable in its environment."""

import dataclasses
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).absolute().parent / ".." / "common"))

from shellcmd import GIT_REDIRECT_VARS, scrubbed_env  # noqa: F401  (one definition: common/shellcmd.py)


def claude_env():
    """`scrubbed_env` plus an unlimited `claude -p` background-task wait:
    an audit fans out shards that outlive `claude -p`'s 600 s
    default wait ceiling, which terminates the process with no report; `0`
    waits forever. `AUDITS_NO_OPEN=1` too (#3196): an audit child opens no page, only the
    driver's final index does; the driver's own environment is left alone."""
    return {
        **scrubbed_env(),
        "CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS": "0",
        "AUDITS_NO_OPEN": "1",
    }


CLAUDE_FLAGS = ["-p", "--permission-mode", "auto"]

CLAUDE, AGY = "claude", "agy"
BACKENDS = (CLAUDE, AGY)


def cache_entry(backend):
    """The staleness cache's name for `backend`'s own entry; None is Claude's."""
    return AGY if backend == AGY else None


def caller_backend(env):
    """The backend of a run that names none (#2932): Claude only from a Claude
    Code session. agy's own marker wins, since an agy started from a Claude
    session inherits `CLAUDECODE`
    (docs/research/agy-headless-cli-reference.md, section 13)."""
    if env.get("ANTIGRAVITY_AGENT"):
        return AGY
    return CLAUDE if env.get("CLAUDECODE") == "1" else AGY


def audit_failure(returncode, manifest_check=lambda: None):
    """Why one audit's child run failed, or None: a nonzero exit, else what
    `manifest_check()` finds wrong with its manifest. The one source of
    'exit N'."""
    return f"exit {returncode}" if returncode != 0 else manifest_check()


@dataclasses.dataclass(frozen=True)
class Backend:
    """What runs an audit: a name and one `launch(prompt, repo, log_path)`
    that runs the child and returns a failure reason or None. It judges the
    exit only; `run_one` checks the manifest, and asks `why_no_manifest(log_path)`
    for the cause of a missing one (None when the log names none). Every run, passed or
    failed, then goes to `also_wrong(log_path)`, whose answer is reported beside its
    reason."""

    name: str
    launch: object
    why_no_manifest: object = lambda log_path: None
    also_wrong: object = lambda log_path: None


def _claude_launch(prompt, repo, log_path):
    with Path(log_path).open("a", encoding="utf-8") as log:
        r = subprocess.run(
            ["claude", *CLAUDE_FLAGS, prompt],
            stdout=log,
            stderr=subprocess.STDOUT,
            check=False,
            env=claude_env(),
        )
    return audit_failure(r.returncode)


CLAUDE_BACKEND = Backend(CLAUDE, _claude_launch)


def run(cmd, cwd=None, env=None):
    return subprocess.run(
        cmd,
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
        env=env or scrubbed_env(),
    )

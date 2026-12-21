"""Helpers more than one `drain` suite uses."""
# test-only: the drain suites'

import contextlib
import importlib.util
import json
import os
import shutil
import signal
import subprocess
import time
from pathlib import Path

import drain_config
import drain_dispatch
import drain_errors
import drain_proc
import drain_shell
import drain_worker
from drain_sandbox import HERE, SPEC, write


def ticket_render_module():
    """`implement/ticket_render_program.py`, whose `FETCH_RE` finds the ticket render in the skill."""
    spec = importlib.util.spec_from_file_location(
        "ticket_render_program",
        Path(HERE).parent / "implement" / "ticket_render_program.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def rendered(comments):
    """`implement/SKILL.md`'s ticket render of an issue carrying `comments`, all the owner's."""
    assert shutil.which("jq"), "jq must be on PATH: this runs the skill's jq program"
    skill = Path(HERE).parent / "implement" / "SKILL.md"
    program = ticket_render_module().FETCH_RE.search(skill.read_text())["program"]
    issue = {
        "body": "BODY",
        "comments": [
            {
                "author": {"login": "me"},
                "authorAssociation": "OWNER",
                "createdAt": "2026-09-19T09:00:00Z",
                "isMinimized": False,
                "body": b,
            }
            for b in comments
        ],
    }
    return subprocess.run(
        ["jq", "-r", program],
        input=json.dumps(issue),
        text=True,
        capture_output=True,
        check=True,
    ).stdout


def defer_seam(sb, *lines):
    """A seam that defers the PR of ticket 1 (the tree holds `work-1.txt`) once per line of
    `lines`, printing `obs: <line>` last and exiting 75, then passes; every other tree passes."""
    left = str(Path(sb.tmp, "defers-left"))
    write(left, "".join(x + "\n" for x in lines))
    sb.set_seam(
        f"if test -e work-1.txt && test -s {left}; then echo starting; "
        f'echo "obs: $(head -n 1 {left})"; sed -i 1d {left}; exit 75; fi'
    )


def handed(sb, n=1):
    """Ticket `n`'s one hand-over comment."""
    (comment,) = sb.handed_comment(n)
    return comment


def deferred_notes(sb, pr=101):
    return [
        b
        for p, b in sb.state().get("pr_comments", [])
        if p == str(pr) and b.startswith("deferred:")
    ]


def _cross_spec_state(sb, upstream, landed=True):
    """Spec #10 has a clear slice #11 and a slice #12 blocked by #21, a slice of spec #20 that is
    merged into `spec-20` (its PR body says `Closes #21`) and still open (#2166)."""
    sb.write_state(
        {
            10: SPEC,
            11: {"parent": 10},
            12: {"parent": 10, "body": "## Blocked by\n\n- #21\n"},
            20: upstream,
            21: {"parent": 20, "labels": ["in-progress"]},
            22: {"parent": 20},
        }
    )
    st = sb.state()
    st["merged_prs"] = {"spec-20": ["x\n\nCloses #21\n"] if landed else []}
    sb.save(st)


def _upstream_issues():
    return [
        mem_issue(1, ["spec"]),
        mem_issue(2, [], parent=1, blockers=[3]),
        mem_issue(3, [], parent=4),
        mem_issue(4, ["spec"]),
    ]


_UPSTREAM_BUCKETS = {
    "upstream": [],
    "blocked": [{"number": 2, "blockers": [], "why": "native dependencies"}],
}


class SteppedClock:
    """A stand-in for drain's `time`: `sleep` advances one tick, whatever it is asked."""

    def __init__(self):
        self.tick = 0

    def monotonic(self):
        return self.tick

    def sleep(self, _seconds):
        self.tick += 1


@contextlib.contextmanager
def session(tmp_path, ws, body):
    """A live process standing in for a worker's `claude` session, running in `ws` and running
    the script `body`. The script is a file, so the session's own command line never carries the
    marker a harness shell's does. Yields once the script has touched `ready`."""
    ws.mkdir(parents=True, exist_ok=True)
    script, ready = tmp_path / "session.sh", tmp_path / "ready"
    script.write_text(body.replace("READY", str(ready)) + "\nwait\n")
    proc = subprocess.Popen(["bash", str(script)], cwd=ws, start_new_session=True)
    try:
        for _ in range(500):
            if ready.exists():
                break
            time.sleep(0.01)
        assert ready.exists(), "the stand-in session never started its shell"
        yield
    finally:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()


# How the harness starts a Bash tool shell: its snapshot is in the command line. The trailing
# `:` keeps bash from exec'ing `sleep` over itself.
SNAPSHOT = "/h/.claude/shell-snapshots/snapshot-bash-1.sh"


SHELL = f"bash -c 'touch READY; sleep 30; :' {SNAPSHOT} &"


class ResumeRig:
    """An idle worker or spec run with no PR on a stepped clock, `herdr agent prompt`
    recorded, not run."""

    def __init__(self, d, ctx, monkeypatch, grace=3, pr_at=None):
        self.clock, self.prompts, self.said = SteppedClock(), [], []
        monkeypatch.setattr(drain_worker, "time", self.clock)
        monkeypatch.setattr(drain_config, "IDLE_GRACE_SECONDS", grace)
        monkeypatch.setattr(drain_config, "SPEC_WALL_CLOCK_SECONDS", 100)
        monkeypatch.setattr(drain_config, "WALL_CLOCK_SECONDS", 100)
        monkeypatch.setattr(drain_dispatch, "agent_status", lambda name: "idle")
        monkeypatch.setattr(drain_worker, "slices_working", lambda ctx, spec: False)
        monkeypatch.setattr(drain_worker, "live_job", lambda ws: None)
        monkeypatch.setattr(drain_proc, "live_shell", lambda ws, own_cwd=False: False)
        monkeypatch.setattr(drain_shell, "say", self.said.append)
        monkeypatch.setattr(
            drain_shell,
            "run_group",
            lambda cmd, cwd, timeout, preexec=None: (self.prompts.append(cmd), (0, ""))[
                1
            ],
        )
        monkeypatch.setattr(
            drain_worker,
            "open_pr",
            lambda ctx, branch: (
                {"number": 1}
                if pr_at is not None and self.clock.tick >= pr_at
                else None
            ),
        )


def wait_outcome(ctx, branch, agent, bundle, spec=None):
    """`wait_for_worker`'s outcome, a failed build returned as its error text, so a
    test's own `== "pr"` is what goes red (#2573)."""
    try:
        return drain_worker.wait_for_worker(ctx, branch, agent, bundle, spec=spec)
    except drain_errors.DrainError as exc:
        return f"{type(exc).__name__}: {exc}"


def _barren_ctx(issues, broken=None):
    import tracker_memory

    return type(
        "Ctx",
        (),
        {"repo": "o/r", "tracker": tracker_memory.MemoryTracker(issues, broken=broken)},
    )()


def pr_comments(sb):
    return [b for _, b in sb.state().get("pr_comments", [])]


def mem_issue(n, labels, body="", parent=None, **extra):
    return {
        "number": n,
        "title": f"t{n}",
        "state": "open",
        "body": body,
        "assignees": [],
        "comments": [],
        "labels": [{"name": x} for x in labels],
        **({"parent": parent} if parent else {}),
        **extra,
    }


AT_HEAD = "Seam run at: {head}"


SKIPPED = "seam rerun skipped"

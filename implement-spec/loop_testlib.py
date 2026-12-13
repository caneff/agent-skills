"""Setup the split loop suites share; not a suite itself."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import holds as holds_mod
import runfile
from run_fixtures import drop_job, drop_repo_field

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
import fixture_identity

# A real git checkout to record as a run's target when the case is not about it.
REPO = str(Path(__file__).resolve().parent.parent)


# The fixture, as the run actually stood once the earlier ticket landed:
# `#452`, `#457` and `#458` all include `examples/_shared/line-kind.js`,
# the same file parked `#455` holds open in its workspace; `#501` is
# outside `examples/` entirely. Closures as `closure.py` resolves them —
# the candidates' own files plus every file that includes one of them, one
# hop. What the run file holds for a worker that declared it launched no
# parallel job — the explicit answer, which is not the same as no record at
# all.
NO_JOB = {"state": "none", "cores": 0}


HOT = "examples/_shared/line-kind.js"


def candidates_781():
    return [
        {"tickets": [452], "closure": ["examples/thermo.js", HOT]},
        {"tickets": [457], "closure": ["examples/arrow.js", HOT]},
        {"tickets": [458], "closure": ["examples/whisper.js", HOT]},
        {"tickets": [501], "closure": ["tests/all.sh"]},
    ]


def picked_for(candidates, in_flight, free, holds=None):
    return holds_mod.picks(
        holds_mod.frontier(candidates, in_flight, holds), free, holds
    )[0]


def parked_455():
    return [
        {
            "tickets": [455],
            "workspace": "/w/implement-455",
            "agent": "run-455",
            "closure": ["examples/renban.js", HOT],
            "job": NO_JOB,
        }
    ]


LOOP = str(Path(__file__).resolve().parent / "loop.py")


def loop_py(*args, cwd=None, env=None, real_workspaces=False, holds=()):
    """Runs loop.py. `dispatch` requires --run, so a call that gives none gets
    a run file built from the `job` fields of its --in-flight file — the
    fixture's own record of each worker's job, moved to where dispatch reads
    it."""
    args = list(args)
    tmp = None
    if args[:1] == ["dispatch"] and not real_workspaces:
        args.append("--no-workspace-diff")
    if args[:1] == ["dispatch"] and "--run" not in args and "--in-flight" in args:
        tmp = tempfile.TemporaryDirectory()
        env = {**(env or {}), "SPEC_RUN_CACHE_DIR": tmp.name}
        args += [
            "--run",
            fixture_run(tmp.name, args[args.index("--in-flight") + 1], holds),
        ]
    try:
        return subprocess.run(
            [sys.executable, LOOP, *args],
            capture_output=True,
            text=True,
            timeout=60,
            cwd=cwd,
            env=None if env is None else {**os.environ, **env},
        )
    finally:
        if tmp:
            tmp.cleanup()


def fixture_run(cache, in_flight_path, holds=()):
    """A run file in `cache` holding each in-flight fixture entry as a clump,
    with its `job` recorded when the fixture carries one, else left unrecorded."""

    runfile.start("fixture", 5, None, root=cache, repo=REPO)
    with Path(in_flight_path).open() as fh:
        clumps = json.load(fh)
    for entry in clumps:
        try:
            lowest = min(entry["tickets"])
            runfile.clump(
                "fixture",
                entry["tickets"],
                entry["workspace"],
                entry.get("agent", f"agent-{lowest}"),
                root=cache,
            )
            job = entry.get("job")
            if job is not None:
                runfile.job(
                    "fixture", lowest, job["state"], job.get("cores", 0), root=cache
                )
            else:
                # A registration records `none`; the fixture's "no job" is
                # the legacy no-record state.
                drop_job("fixture", cache, lowest)
        except (KeyError, TypeError, ValueError, AttributeError, runfile.RunFileError):
            # A malformed entry is the test's subject: dispatch's own reader
            # refuses it before the run file is consulted.
            continue
    for ticket in holds:
        runfile.hold("fixture", ticket, "ruled: wait for the live worker", root=cache)
    return "fixture"


def agent_stub(answers, calls):
    """Stands in for `herdr agent get <name>` as the sweep calls it: one
    decoded answer per agent, and a list the test reads to count the calls."""

    def get(agent, timeout):
        calls.append(agent)
        assert timeout > 0, f"a probe was called with {timeout}s left"
        answer = answers[agent]
        if isinstance(answer, Exception):
            raise answer
        return answer

    return get


def herdr_agent(status):
    return {
        "id": "cli:agent:get",
        "result": {"agent": "claude", "agent_status": status, "name": "skills-1"},
    }


HERDR_GONE = {
    "id": "cli:agent:get",
    "error": {"code": "agent_not_found", "message": "agent target skills-3 not found"},
}


def live_clumps():
    # skills-2 has sent "PR up", so an `idle` answer for it passes through as
    # herdr's word rather than reading `stalled`.
    return [
        {"tickets": [1], "workspace": "/w/1", "agent": "skills-1"},
        {"tickets": [2], "workspace": "/w/2", "agent": "skills-2", "pr_up": 1160},
        {"tickets": [3], "workspace": "/w/3", "agent": "skills-3"},
    ]


def in_flight_clumps(job=None, other=None):
    """Two live clumps as `loop.py dispatch --in-flight` reads them: the run
    file's entries, each carrying its worker's job state, plus the closure
    re-resolved at dispatch."""
    return [
        {
            "tickets": [351],
            "workspace": "/w/351",
            "agent": "sm-351",
            "closure": ["verify.py"],
            "job": job,
        },
        {
            "tickets": [412],
            "workspace": "/w/412",
            "agent": "sm-412",
            "closure": ["other.py"],
            "job": other,
        },
    ]


def dispatch_files(tmp, job, candidate_closure="fresh.py"):
    """The two files `loop.py dispatch` reads: one fresh candidate, and the
    live clumps as the run file holds them — each with its worker's job
    state, and its closure re-resolved at dispatch."""
    cand = str(Path(tmp, "candidates.json"))
    live = str(Path(tmp, "live.json"))
    with Path(cand).open("w") as fh:
        json.dump([{"tickets": [500], "closure": [candidate_closure]}], fh)
    with Path(live).open("w") as fh:
        json.dump(in_flight_clumps(job=job, other=NO_JOB), fh)
    return cand, live


def run_file_dispatch(tmp, recorded, repo=REPO, legacy=False):
    """`closure.py --json` plus workspace as the controller builds it — no
    `job` field — and a run file in a private cache dir. `recorded` is the
    `runfile.py job` call for clump 351, or None to record nothing. `repo` is
    the run's target checkout; `legacy` writes a run file from before the
    field."""

    cache = str(Path(tmp, "cache"))
    Path(cache).mkdir(parents=True)
    runfile.start("run-t", 5, None, root=cache, repo=repo)
    if legacy:
        drop_repo_field("run-t", cache)
    runfile.clump("run-t", [351], "/w/351", "sm-351", root=cache)
    runfile.clump("run-t", [412], "/w/412", "sm-412", root=cache)
    runfile.job("run-t", 412, "none", root=cache)
    if recorded:
        runfile.job("run-t", 351, *recorded, root=cache)
    else:
        drop_job("run-t", cache, 351)
    cand = str(Path(tmp, "candidates.json"))
    live = str(Path(tmp, "live.json"))
    with Path(cand).open("w") as fh:
        json.dump([{"tickets": [500], "closure": ["fresh.py"]}], fh)
    clumps = in_flight_clumps()
    for clump in clumps:
        del clump["job"]
    with Path(live).open("w") as fh:
        json.dump(clumps, fh)
    return cand, live, {"SPEC_RUN_CACHE_DIR": cache}


def run_in(cwd, *cmd):
    return subprocess.run(
        cmd, cwd=cwd, check=True, capture_output=True, text=True
    ).stdout


def make_workspace(tmp, changed, default="main"):
    """A real clone whose branch adds each of `changed`, one commit apiece,
    past its origin's `default` branch."""
    origin = str(Path(tmp, "origin.git"))
    work = str(Path(tmp, "work"))
    run_in(tmp, "git", "init", "-q", "--bare", "-b", default, origin)
    run_in(tmp, "git", "clone", "-q", origin, work)
    fixture_identity.configure(work, tmp)
    with Path(work, "a.txt").open("w") as fh:
        fh.write("a")
    run_in(work, "git", "add", "a.txt")
    run_in(work, "git", "commit", "-qm", "a")
    run_in(work, "git", "push", "-q", "origin", f"HEAD:{default}")
    run_in(work, "git", "remote", "set-head", "origin", default)
    run_in(work, "git", "checkout", "-q", "-b", "implement-1")
    for name in changed:
        with Path(work, name).open("w") as fh:
            fh.write("b")
        run_in(work, "git", "add", name)
        run_in(work, "git", "commit", "-qm", f"add {name}")
    return work

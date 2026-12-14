"""The recording directory: `--record` writes it, `--recording` reads it."""

import json
import os
import subprocess
import time
from pathlib import Path

from perf_base import (
    DurationsFailed,
    auditlib,
    is_number,
    lens_not_run,
)
from perf_cost import context_sole_covers, parse_junit, run_audit
from perf_patterns import pattern_rows

WAIT_SECONDS = 540  # how long `--run` waits for a sweep's recording to appear
POLL_SECONDS = 10
STAMP = "run.json"
JUNIT = "junit.xml"
RECORDER = "crap-audit"  # the audit whose suite run the test-cost lens reads
# crap-audit's preload, which instruments sources as Node loads them
HOOK = "node-coverage-hook"


def sweep_spawns(sweep):
    """The audits the sweep in directory `sweep` starts, from the driver's
    `plan.json`. A sweep with no readable plan is read as starting every
    audit, so the lens waits rather than giving up on a run that may come."""
    try:
        with (Path(sweep) / "plan.json").open(encoding="utf-8") as f:
            return set(json.load(f)["spawned"])
    except (OSError, ValueError, KeyError, TypeError):
        return {RECORDER}


def sweep_id(manifest):
    """The sweep an audit runs in: the run directory its manifest path
    (`<run>/manifests/<audit>/manifest.json`) sits three levels under."""
    return os.path.realpath(Path(manifest).parent.parent.parent)


def _write_stamp(out, stamp):
    tmp = Path(out) / (STAMP + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(stamp, f)
    tmp.replace(Path(out) / STAMP)  # a waiter never reads half a stamp


def record(
    out,
    command,
    sweep=None,
    contexts=None,
    why=None,
    clock=time.time,
    loadavg=os.getloadavg,
    run=subprocess.call,
    env=os.environ,
):
    """Run the suite `command` and stamp `out/run.json` around it: the sweep,
    start and end times, the larger of the load before and after, the exit
    code, whether crap-audit's Node hook instrumented the run (named in
    `env`'s NODE_OPTIONS or in the command), and the `junit.xml` and coverage
    data it wrote. With no command, stamp `why` there is no recording. Returns
    the command's exit code."""
    Path(out).mkdir(parents=True, exist_ok=True)
    for stale in (STAMP, JUNIT):
        if (Path(out) / stale).exists():
            (Path(out) / stale).unlink()
    hook_seen = [env.get("NODE_OPTIONS", ""), *(command or [])]
    stamp = {
        "sweep": sweep,
        "started_at": clock(),
        "instrumented": any(HOOK in part for part in hook_seen),
    }
    if not command:
        stamp.update(
            finished_at=clock(), load_1min=None, exit_code=0, junit=None, why=why
        )
        _write_stamp(out, stamp)
        return 0
    before = loadavg()[0]
    code = run(command)
    junit = Path(out) / JUNIT
    wrote = junit.is_file()
    has_contexts = bool(contexts) and Path(contexts).is_file()
    stamp.update(
        finished_at=clock(),
        load_1min=max(before, loadavg()[0]),
        exit_code=code,
        junit=JUNIT if wrote else None,
        why=None if wrote else f"the suite run wrote no {junit}",
        contexts=str(Path(os.path.normpath(contexts)).absolute())
        if has_contexts
        else None,
        contexts_why=(
            None
            if has_contexts
            else f"the suite run wrote no coverage data at {contexts}"
            if contexts
            else "the suite run recorded no per-test coverage"
        ),
    )
    _write_stamp(out, stamp)
    return code


def await_stamp(out, sweep, wait, clock=time.monotonic, sleep=time.sleep):
    """The `run.json` in `out` stamped with `sweep`, waiting up to `wait`
    seconds for it to appear; None when it never does."""
    deadline = clock() + wait
    path = Path(out) / STAMP
    while True:
        try:
            with path.open(encoding="utf-8") as f:
                stamp = json.load(f)
        except FileNotFoundError:
            stamp = None
        except (OSError, ValueError) as exc:
            raise DurationsFailed(f"{path} could not be read: {exc}") from None
        if isinstance(stamp, dict) and stamp.get("sweep") == sweep:
            return stamp
        left = deadline - clock()
        if left <= 0:
            return None
        sleep(min(POLL_SECONDS, left))


def read_recording(
    out, root, sweep, wait, now, load, clock=time.monotonic, sleep=time.sleep
):
    """Test-cost rows from the recording directory `out`, or the one
    `lens-not-run` row saying why there is no timing."""
    if sweep is not None and RECORDER not in sweep_spawns(sweep):
        return [
            lens_not_run(
                "test cost", f"{RECORDER} is not in this sweep: no suite run to read"
            ),
            *pattern_rows(root),
        ]
    stamp = await_stamp(out, sweep, wait, clock, sleep)
    if stamp is None:
        if sweep is None:
            raise DurationsFailed(f"{out} holds no {STAMP} from a run outside a sweep")
        return [
            lens_not_run(
                "test cost",
                f"no recording of this sweep appeared in {out} within {wait:g} s",
            ),
            *pattern_rows(root),
        ]
    if stamp.get("exit_code") != 0:
        raise DurationsFailed(
            f"the recorded suite exited {stamp.get('exit_code')}: a failed run is not a timing"
        )
    if stamp.get("instrumented"):
        return [
            lens_not_run(
                "test cost",
                f"the recorded suite ran instrumented ({HOOK}): its durations "
                "are inflated, not a timing",
            ),
            *pattern_rows(root),
        ]
    if not stamp.get("junit"):
        return [
            lens_not_run("test cost", stamp.get("why") or "no junit recorded"),
            *pattern_rows(root),
        ]
    started = stamp.get("started_at")
    junit_path = Path(out) / stamp["junit"]
    junit = str(junit_path)
    try:
        written = junit_path.stat().st_mtime
    except OSError as exc:
        raise DurationsFailed(f"{junit} could not be read: {exc}") from None
    if not is_number(started) or written < started - 1:
        raise DurationsFailed(f"{junit} predates the run {STAMP} stamps")
    tests = parse_junit(junit, set(auditlib.tracked_source(root)))
    recording = {
        "measured_at": stamp.get("finished_at"),
        "load_1min": stamp.get("load_1min"),
        "tests": tests,
    }
    if stamp.get("contexts"):
        sole, why = context_sole_covers(stamp["contexts"], root, tests)
    else:
        why = stamp.get("contexts_why") or "the suite run recorded no per-test coverage"
        sole, why = {t["test"]: None for t in tests}, {t["test"]: why for t in tests}
    return run_audit(
        root, recording, now, load, fresh=sweep is None, sole=sole, sole_why=why
    )

"""The tool-latency and shipped-runtime lenses, run under `--time`."""

import json
import shlex
import statistics
import subprocess
import sys
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parent.parent / "all-audits" / "harness")
)
import auditlib

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
import shellcmd
from perf_base import (
    MAX_LOAD,
    DurationsFailed,
    is_number,
)

# The one home of the shipping-repo list: the repos whose page or script the
# shipped-runtime lens times.
SHIPPING_REPOS = {
    "sudokupad-scripts",
    "penpa-edit",
    "twitch-rules-scroller",
    "sudokumaker-custom-constraints",
}
BASELINE_FILE = "perf-baseline.json"


def repo_name(root):
    """The repo's name from its origin remote, which a sweep's `checkout`
    worktree shares; the directory's basename when there is no GitHub origin."""
    try:
        slug = shellcmd.origin_slug(root)
    except shellcmd.CmdError:
        slug = None
    return slug.split("/", 1)[1] if slug else Path(root).name


def time_command(command, runs, clock, run):
    """`runs` wall-clock seconds of `run(command)`, each measured by `clock`.
    A non-zero exit is a failed audit, not a timing."""
    seconds = []
    for _ in range(runs):
        start = clock()
        code = run(command)
        end = clock()
        if code != 0:
            raise DurationsFailed(f"`{command}` exited {code}, not timed")
        seconds.append(end - start)
    return seconds


def tool_rows(tools, runs, clock, run, load):
    """One `tool-latency` row per tool in `tools` (`{tool, file, command}`), with
    the median and worst of `runs` timed runs. No tool or no run is a lens
    that measured nothing: it raises."""
    if not isinstance(tools, list) or not all(
        isinstance(t, dict)
        and all(isinstance(t.get(k), str) and t[k] for k in ("tool", "file", "command"))
        for t in tools
    ):
        raise DurationsFailed("tool spec is not a list of {tool, file, command}")
    if not tools:
        raise DurationsFailed("tool spec lists no tool: nothing to time")
    if runs < 1:
        raise DurationsFailed(f"{runs} runs per tool: nothing timed")
    rows = []
    for t in tools:
        seconds = time_command(t["command"], runs, clock, run)
        median, worst = statistics.median(seconds), max(seconds)
        rows.append(
            auditlib.finding(
                "unsure",
                t["file"],
                1,
                "tool-latency",
                f"{t['tool']}: median {median:g} s, worst {worst:g} s over {len(seconds)} runs",
                tool=t["tool"],
                runs=len(seconds),
                median=round(median, 4),
                worst=round(worst, 4),
                load_1min=load,
                max_load=MAX_LOAD,
            )
        )
    return rows


def run_timing_script_in(root):
    """A runner for `runtime_rows`: run the script's argv in `root`, read the
    `{metric: seconds}` JSON it prints. Anything else is a failed audit."""

    def run(argv):
        try:
            proc = subprocess.run(
                argv, cwd=root, capture_output=True, text=True, timeout=600
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise DurationsFailed(f"timing script {argv} did not run: {exc}") from None
        if proc.returncode != 0:
            raise DurationsFailed(f"timing script {argv} exited {proc.returncode}")
        try:
            measured = json.loads(proc.stdout)
        except ValueError:
            measured = None
        if not isinstance(measured, dict):
            raise DurationsFailed(f"timing script {argv} did not print a JSON object")
        return measured

    return run


def runtime_rows(root, repo, run, load=None):
    """The shipped-runtime lens for repo `repo`: `[]` when it ships nothing; one
    `no-timing-script` row when the baseline file or its script is missing;
    else a `shipped-runtime` row per metric both baselined and measured now.
    A script that measures none of the baseline's metrics raises."""
    if repo not in SHIPPING_REPOS:
        return []
    path = Path(root) / BASELINE_FILE
    try:
        with path.open(encoding="utf-8") as f:
            baseline = json.load(f)
    except FileNotFoundError:
        baseline = None
    except (OSError, ValueError) as exc:
        raise DurationsFailed(f"{BASELINE_FILE} could not be read: {exc}") from None
    script = baseline.get("script") if isinstance(baseline, dict) else None
    if not isinstance(script, str) or not script.strip():
        return [
            auditlib.finding(
                "unsure",
                BASELINE_FILE,
                1,
                "no-timing-script",
                f"{repo} has no timing script: no `{BASELINE_FILE}` naming one",
            )
        ]
    metrics = baseline.get("metrics")
    if not isinstance(metrics, dict) or not all(
        is_number(v) and v > 0 for v in metrics.values()
    ):
        raise DurationsFailed(f"{BASELINE_FILE} `metrics` is not {{name: seconds > 0}}")
    measured = run(shlex.split(script))
    rows = []
    for name, base in metrics.items():
        now = measured.get(name)
        if not is_number(now) or now < 0:
            continue
        ratio = round(now / base, 3)
        rows.append(
            auditlib.finding(
                "unsure",
                BASELINE_FILE,
                1,
                "shipped-runtime",
                f"{name}: {now:g} s against a baseline of {base:g} s ({ratio:g}x)",
                metric=name,
                baseline=base,
                seconds=now,
                ratio=ratio,
                load_1min=load,
                max_load=MAX_LOAD,
            )
        )
    if not rows:
        raise DurationsFailed(
            f"timing script `{script}` measured none of {sorted(metrics)}"
        )
    return rows

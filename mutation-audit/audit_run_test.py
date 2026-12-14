"""Tests for `audit.py --run` and its CLI results path, against stub tools.

The parsers and candidate selection are tested in `audit_test.py`.
"""

import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

sys.path.insert(
    0, str(Path(__file__).resolve().parent.parent / "all-audits" / "harness")
)
from audit_copy import copy_audit

sys.path.insert(0, str(Path(__file__).parent))
from audit import (
    Inconclusive,
    parse_mutmut_results,
)
from mutation_audit_test_support import JS_FIXTURES, stryker_report

AUDIT_PY = str(Path(__file__).resolve().parent / "audit.py")


def _run_cli(argv, path_dirs, cwd=None, extra_env=None):
    """Run audit.py as a subprocess with PATH limited to `path_dirs`; returns
    (returncode, stdout, stderr)."""
    # PATH is exactly `path_dirs`: the interpreter is run by absolute path. The
    # tools are named through MUTMUT_BIN and STRYKER_BIN, pointed at the first
    # dir (a stub when the test put one there), so the real pinned binaries
    # never run in a stubbed test.
    # MUTATION_CONCURRENCY is dropped first: a value exported in the shell
    # running the gate must not change the default these tests assert.
    base = {k: v for k, v in os.environ.items() if k != "MUTATION_CONCURRENCY"}
    tools = (
        {
            "MUTMUT_BIN": str(Path(path_dirs[0], "mutmut")),
            "STRYKER_BIN": str(Path(path_dirs[0], "stryker")),
        }
        if path_dirs
        else {}
    )
    env = dict(base, PATH=os.pathsep.join(path_dirs), **tools, **(extra_env or {}))
    r = subprocess.run(
        [sys.executable, AUDIT_PY, *argv],
        capture_output=True,
        text=True,
        env=env,
        cwd=cwd,
    )
    return r.returncode, r.stdout, r.stderr


def _stub_mutmut(dirpath, run_exit, results_text, results_exit=0, hang=False):
    """A stand-in `mutmut` using shell builtins only. An invocation it does not
    model exits 99, so a changed command line cannot pass as "mutmut reported
    nothing"."""
    stub = Path(dirpath) / "mutmut"
    body = (
        "while :; do read -t 1 _ 2>/dev/null; done"
        if hang
        else f'echo "stub run output"; exit {run_exit}'
    )
    with stub.open("w", encoding="utf-8") as f:
        f.write(
            "#!/bin/sh\n"
            f'echo "$*" >> "{Path(dirpath) / "mutmut-argv.log"}"\n'
            'case "$*" in\n'
            f'  "run "*) {body};;\n'
            f"  \"results --all true\") printf '%s\\n' '{results_text}'; exit {results_exit};;\n"
            '  *) echo "stub mutmut: unmodelled call: $*" >&2; exit 99;;\n'
            "esac\n"
        )
    stub.chmod(0o755)


def test_inconclusive_when_mutmut_cannot_run():
    """A box without mutmut must say so, exit 3, and print no findings —
    never the empty output of a clean run."""
    with tempfile.TemporaryDirectory() as empty, tempfile.TemporaryDirectory() as cwd:
        code, out, err = _run_cli(["--run", "sample.py"], [empty], cwd)
        assert code == 3, (code, out, err)
        assert "INCONCLUSIVE" in err and "mutmut" in err, err
        assert out == "", out

    # mutmut present but `mutmut run` fails.
    with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as cwd:
        _stub_mutmut(d, 1, "")
        code, out, err = _run_cli(["--run", "sample.py"], [d], cwd)
        assert code == 3, (code, out, err)
        assert "INCONCLUSIVE" in err and "mutmut run failed" in err, err
        assert out == "", out

    # A results file with no mutant lines at all is inconclusive, not clean.
    with tempfile.TemporaryDirectory() as cwd:
        empty_results = str(Path(cwd) / "r.txt")
        Path(empty_results).touch()
        code, out, err = _run_cli([empty_results], [], cwd)
        assert code == 3, (code, out, err)
        assert "INCONCLUSIVE" in err, err


def test_run_inconclusive_on_each_broken_mutmut_output():
    """Each way `mutmut results` can be unusable names its own cause."""
    with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as cwd:
        # mutmut ran and reported nothing: the run path must not read it as clean.
        _stub_mutmut(d, 0, "no mutants here")
        code, out, err = _run_cli(["--run", "sample.py"], [d], cwd)
        assert code == 3 and out == "", (code, out, err)
        assert "no mutant lines" in err, err
        # `mutmut results` itself fails.
        _stub_mutmut(d, 0, "    sample.x_clamp__mutmut_1: survived", results_exit=1)
        code, out, err = _run_cli(["--run", "sample.py"], [d], cwd)
        assert code == 3 and out == "", (code, out, err)
        assert "mutmut results failed" in err, err
        # A hung mutmut is bounded, and says so.
        _stub_mutmut(d, 0, "", hang=True)
        code, out, err = _run_cli(
            ["--run", "sample.py"], [d], cwd, extra_env={"MUTATION_AUDIT_TIMEOUT": "2"}
        )
        assert code == 3 and out == "", (code, out, err)
        assert "timed out" in err, err


def test_unmodelled_status_is_inconclusive():
    """A mutant status the parser neither counts as killed nor emits (timeout,
    suspicious, skipped) must not pass as a clean run."""
    for status in ("timeout", "suspicious", "skipped"):
        line = f"    sample.x_clamp__mutmut_1: {status}"
        with tempfile.TemporaryDirectory() as cwd:
            path = str(Path(cwd) / "r.txt")
            with Path(path).open("w") as f:
                f.write(line + "\n")
            code, out, err = _run_cli([path], [], cwd)
            assert code == 3 and out == "", (status, code, out, err)
            assert (
                "INCONCLUSIVE" in err
                and status in err
                and "sample.x_clamp__mutmut_1" in err
            ), err
    # Mixed with killed mutants it is still inconclusive: the unknown one is unaccounted for.
    try:
        parse_mutmut_results(
            "    sample.x_a__mutmut_1: killed\n    sample.x_a__mutmut_2: timeout"
        )
    except Inconclusive:
        pass
    else:
        raise AssertionError("a timeout mutant beside a killed one was accepted")


def test_run_reports_findings_when_mutmut_present():
    results = "    sample.x_clamp__mutmut_1: survived\n    sample.x_is_adult__mutmut_1: killed"
    with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as cwd:
        _stub_mutmut(d, 0, results)
        code, out, err = _run_cli(["--run", "sample.py"], [d], cwd)
        assert code == 0, (code, out, err)
        rows = [json.loads(line) for line in out.splitlines()]
        assert [r["extra"]["mutant"] for r in rows] == ["sample.x_clamp__mutmut_1"], (
            rows
        )
        # An all-killed run is a real clean run: exit 0, no rows, no INCONCLUSIVE.
        _stub_mutmut(d, 0, "    sample.x_is_adult__mutmut_1: killed")
        code, out, err = _run_cli(["--run", "sample.py"], [d], cwd)
        assert (code, out) == (0, ""), (code, out, err)
        assert "INCONCLUSIVE" not in err, err


def _stub_stryker(dirpath, report_text, exit_code=0, hang=False):
    """A stand-in `stryker` (a Python script run by this interpreter) that records
    its argv and cwd, then writes `report_text` where the config file it was
    handed says the JSON reporter should (writes no file when it is `None`).
    `hang` leaves an orphaned grandchild running and waits: its parent has
    exited, so a walk of the process tree cannot reach it and only the group
    kill can. Its pid goes to `child.pid`."""
    stub = Path(dirpath) / "stryker"
    orphan = (
        "import subprocess, sys\n"
        "sleeper = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(20)'])\n"
        f"open({str(Path(dirpath) / 'child.pid')!r}, 'w').write(str(sleeper.pid))\n"
    )
    with stub.open("w", encoding="utf-8") as f:
        f.write(
            f"#!{sys.executable}\n"
            "import json, os, sys\n"
            f"open({str(Path(dirpath) / 'argv.json')!r}, 'w').write(json.dumps([os.getcwd()] + sys.argv[1:]))\n"
            "conf = [a for a in sys.argv if a.endswith('.json')]\n"
            + (
                f"import subprocess, time\n"
                f"subprocess.run([sys.executable, '-c', {orphan!r}])\n"
                "time.sleep(60)\n"
                if hang
                else ""
            )
            + "if conf and "
            + ("False" if report_text is None else "True")
            + ":\n"
            "    out = json.load(open(conf[0]))['jsonReporter']['fileName']\n"
            f"    open(out, 'w').write({report_text!r})\n"
            f"sys.exit({exit_code})\n"
        )
    stub.chmod(0o755)


def test_run_js_target_through_stryker():
    """`--run x.mjs` runs the installed StrykerJS on x.mjs and only its
    sibling x.test.mjs, writes nothing into the audited checkout, and reports
    the survivors; every way it cannot judge exits 3."""
    with (JS_FIXTURES / "stryker-report.json").open(encoding="utf-8") as f:
        report = f.read()
    with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as cwd:
        _stub_stryker(d, report)
        for name in ("sample.mjs", "sample.test.mjs"):
            (Path(cwd) / name).touch()
        code, out, err = _run_cli(["--run", "sample.mjs"], [d], cwd)
        assert code == 0, (code, out, err)
        assert len(out.splitlines()) == 6, out
        argv = json.loads((Path(d) / "argv.json").read_text())
        assert os.path.realpath(argv[0]) == os.path.realpath(cwd), argv
        args = argv[1:]
        assert args[0] == "run" and args[1].endswith("stryker.conf.json"), args
        tail = args[2:]
        assert tail == [
            "--testRunner",
            "tap",
            "--coverageAnalysis",
            "perTest",
            "--mutate",
            "sample.mjs",
            "--testFiles",
            "sample.test.mjs",
            "--reporters",
            "clear-text,json",
            "--concurrency",
            "2",
        ], tail
        listing = sorted(p.name for p in Path(cwd).iterdir())
        assert listing == ["sample.mjs", "sample.test.mjs"], listing

        # No sibling test file: nothing to run against.
        (Path(cwd) / "sample.test.mjs").unlink()
        code, out, err = _run_cli(["--run", "sample.mjs"], [d], cwd)
        assert (
            code == 3
            and out == ""
            and "INCONCLUSIVE" in err
            and "no sibling test file" in err
        ), (code, out, err)
        (Path(cwd) / "sample.test.mjs").touch()

        # Stryker fails, or writes no report.
        _stub_stryker(d, report, exit_code=1)
        code, out, err = _run_cli(["--run", "sample.mjs"], [d], cwd)
        assert code == 3 and out == "" and "stryker run failed" in err, (code, out, err)
        _stub_stryker(d, None)
        code, out, err = _run_cli(["--run", "sample.mjs"], [d], cwd)
        assert code == 3 and out == "" and "wrote no JSON report" in err, (
            code,
            out,
            err,
        )
        _stub_stryker(d, "")
        code, out, err = _run_cli(["--run", "sample.mjs"], [d], cwd)
        assert code == 3 and out == "" and "not a Stryker JSON report" in err, (
            code,
            out,
            err,
        )
        # A parseable report with nothing judged is not a clean run either.
        _stub_stryker(d, stryker_report("Ignored", "CompileError"))
        code, out, err = _run_cli(["--run", "sample.mjs"], [d], cwd)
        assert code == 3 and out == "" and "no judged mutant" in err, (code, out, err)
        # An all-killed run is a real clean run.
        _stub_stryker(d, stryker_report("Killed", "Timeout"))
        code, out, err = _run_cli(["--run", "sample.mjs"], [d], cwd)
        assert (code, out) == (0, ""), (code, out, err)

        # A hung Stryker is bounded, and its whole process group dies with it.
        # Killing only the direct child leaves the grandchild holding the
        # output pipe open, so the run would not return until it exits (20 s).
        _stub_stryker(d, report, hang=True)
        started = time.monotonic()
        code, out, err = _run_cli(
            ["--run", "sample.mjs"], [d], cwd, extra_env={"MUTATION_AUDIT_TIMEOUT": "2"}
        )
        assert time.monotonic() - started < 10, "the timed-out run waited on its child"
        assert code == 3 and out == "" and "timed out" in err, (code, out, err)
        child = int((Path(d) / "child.pid").read_text())
        for _ in range(50):
            try:
                os.kill(child, 0)
            except ProcessLookupError:
                break
            time.sleep(0.1)
        else:
            os.kill(child, signal.SIGKILL)
            raise AssertionError("the timed-out run left its child process running")

    with tempfile.TemporaryDirectory() as empty, tempfile.TemporaryDirectory() as cwd:
        (Path(cwd) / "sample.mjs").touch()
        (Path(cwd) / "sample.test.mjs").touch()
        code, out, err = _run_cli(["--run", "sample.mjs"], [empty], cwd)
        assert code == 3 and out == "" and "stryker" in err, (code, out, err)


def _stryker_args(d, cwd, extra_env=None):
    """Run `--run sample.mjs` against the stub stryker; return (code, err, argv)."""
    _stub_stryker(d, "{}")
    for name in ("sample.mjs", "sample.test.mjs"):
        (Path(cwd) / name).touch()
    code, _out, err = _run_cli(["--run", "sample.mjs"], [d], cwd, extra_env)
    path = Path(d) / "argv.json"
    return code, err, json.loads(path.read_text())[1:] if path.exists() else None


def test_stryker_concurrency_is_bounded_and_overridable():
    """`--concurrency` is always passed (why: SKILL.md § Whole-repo mode):
    2 by default, `MUTATION_CONCURRENCY` when set, and a value that
    is not a positive integer stops the run before Stryker starts."""
    with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as cwd:
        _code, _err, args = _stryker_args(d, cwd)
        assert args[args.index("--concurrency") + 1] == "2", args
        _code, _err, args = _stryker_args(d, cwd, {"MUTATION_CONCURRENCY": "3"})
        assert args[args.index("--concurrency") + 1] == "3", args
        for bad in ("0", "-1", "many", "", "²"):
            (Path(d) / "argv.json").unlink(missing_ok=True)
            code, err, args = _stryker_args(d, cwd, {"MUTATION_CONCURRENCY": bad})
            assert code == 3 and "MUTATION_CONCURRENCY" in err, (bad, code, err)
            assert args is None, (bad, args)


def test_mutmut_max_children_is_bounded_and_overridable():
    """mutmut gets the same knob and default as Stryker, as `--max-children`."""
    with tempfile.TemporaryDirectory() as d:
        _stub_mutmut(d, 0, "    sample.x_f__mutmut_1: killed")
        _run_cli(["--run", "sample.py"], [d])
        calls = (Path(d) / "mutmut-argv.log").read_text().splitlines()
        run = next(c for c in calls if c.startswith("run "))
        assert run == "run --max-children 2", run
        (Path(d) / "mutmut-argv.log").unlink()
        _run_cli(["--run", "sample.py"], [d], extra_env={"MUTATION_CONCURRENCY": "5"})
        run = next(
            c
            for c in (Path(d) / "mutmut-argv.log").read_text().splitlines()
            if c.startswith("run ")
        )
        assert run == "run --max-children 5", run
        (Path(d) / "mutmut-argv.log").unlink()
        code, _out, err = _run_cli(
            ["--run", "sample.py"], [d], extra_env={"MUTATION_CONCURRENCY": "0"}
        )
        assert code == 3 and "MUTATION_CONCURRENCY" in err, (code, err)
        assert not (Path(d) / "mutmut-argv.log").exists()


@pytest.mark.parametrize(
    ("target", "tool", "install"),
    [("sample.py", "mutmut", "uv sync"), ("sample.mjs", "stryker", "npm ci")],
)
def test_a_missing_install_names_the_install_command(tmp_path, target, tool, install):
    """With nothing installed the run is INCONCLUSIVE naming the command that
    installs the tool. A same-named program on PATH, and `uvx` and `npx`, are
    there and must not run: the audits never fetch and never borrow."""
    root, path_dir, cwd = (tmp_path / n for n in ("skills", "path", "cwd"))
    for d in (path_dir, cwd):
        d.mkdir()
    for name in (tool, "uvx", "npx"):
        (path_dir / name).write_text(f'#!/bin/sh\necho ran > "{tmp_path}/ran"\n')
        (path_dir / name).chmod(0o755)
    for name in ("sample.py", "sample.mjs", "sample.test.mjs"):
        (cwd / name).touch()
    env = {k: v for k, v in os.environ.items() if not k.endswith("_BIN")}
    r = subprocess.run(
        [sys.executable, copy_audit(root, "mutation-audit/audit.py"), "--run", target],
        capture_output=True,
        text=True,
        cwd=cwd,
        env=dict(env, PATH=str(path_dir)),
    )
    assert (r.returncode, r.stdout) == (3, ""), (r.returncode, r.stdout, r.stderr)
    assert f"{tool} is not installed" in r.stderr, r.stderr
    assert f"`{install}` in {root}" in r.stderr, r.stderr
    assert not (tmp_path / "ran").exists(), "a program from PATH ran"

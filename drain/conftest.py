"""The fixtures the `drain` suites share."""

import os
import shutil
from pathlib import Path

import drain_config
import drain_shell
import pytest
import shellcmd
from drain_sandbox import Sandbox
from drain_testlib import mem_issue

import drain


@pytest.fixture(scope="session")
def _herdr_guard_bin(tmp_path_factory):
    """A directory holding a failing `herdr` executable so any un-sandboxed
    subprocess on `PATH` fails instead of reaching the real `herdr`."""
    bin_dir = tmp_path_factory.mktemp("no-herdr")
    stub = Path(bin_dir, "herdr")
    stub.write_text(
        "#!/usr/bin/env python3\n"
        "import sys\n"
        'sys.stderr.write("drain tests must not reach the real herdr; use Sandbox or monkeypatch\\n")\n'
        "sys.exit(1)\n"
    )
    stub.chmod(0o755)
    return str(bin_dir)


@pytest.fixture(autouse=True)
def no_real_herdr(monkeypatch, _herdr_guard_bin):
    """Keep every `drain` test from reaching the real `herdr` daemon: in-process
    calls fail via `pytest.fail` (a `BaseException` that `except Exception` /
    `DrainStop` / `CmdError` cannot swallow) unless `PATH` points `herdr` at a
    sandbox stub (such as `Sandbox.bin/herdr`), and `PATH` puts a failing stub
    ahead of the outer `PATH`."""
    blocked = {
        os.path.realpath(p)
        for p in (str(Path(_herdr_guard_bin, "herdr")), shutil.which("herdr"))
        if p
    }
    monkeypatch.setenv("PATH", _herdr_guard_bin, prepend=os.pathsep)

    def _guard_if_unguarded(exe="herdr"):
        resolved = shutil.which(exe)
        if resolved is None or os.path.realpath(resolved) in blocked:
            pytest.fail(
                "drain tests must not reach the real herdr without a stub or mock"
            )

    def _wrap_herdr(fn):
        def _guarded(*args, **kwargs):
            _guard_if_unguarded()
            return fn(*args, **kwargs)

        return _guarded

    real_run_group = drain_shell.run_group

    def _guarded_run_group(cmd, *args, **kwargs):
        head = cmd[0] if isinstance(cmd, (list, tuple)) and cmd else ""
        if Path(str(head)).name == "herdr":
            _guard_if_unguarded(str(head))
        return real_run_group(cmd, *args, **kwargs)

    monkeypatch.setattr(shellcmd, "herdr", _wrap_herdr(shellcmd.herdr))
    monkeypatch.setattr(shellcmd, "herdr_agent", _wrap_herdr(shellcmd.herdr_agent))
    monkeypatch.setattr(drain_shell, "run_group", _guarded_run_group)


@pytest.fixture(autouse=True)
def clean_backend_env(monkeypatch):
    """Tests start with no outer ANTIGRAVITY_AGENT so `--backend` defaults stay deterministic."""
    monkeypatch.delenv("ANTIGRAVITY_AGENT", raising=False)


@pytest.fixture(autouse=True)
def no_spec_runs(tmp_path_factory, monkeypatch):
    """An empty spec-run cache for every test: `subagent_trees` reads the run files, and
    the real `~/.cache/spec-run` holds hundreds, one parse each per poll. A test that
    needs a run file sets its own."""
    monkeypatch.setenv("SPEC_RUN_CACHE_DIR", str(tmp_path_factory.mktemp("spec-run")))


@pytest.fixture
def sb(tmp_path):
    return Sandbox(tmp_path)


@pytest.fixture
def d(monkeypatch, tmp_path):
    """The drain module with every wait knob shortened for one test; monkeypatch restores them.
    `JOBS_DIR` is an empty directory, so no test reads this machine's live `job-run` jobs."""

    monkeypatch.setattr(drain_config, "POLL_SECONDS", 0.05)
    empty = tmp_path / "no-jobs"
    empty.mkdir()
    monkeypatch.setattr(drain_config, "JOBS_DIR", str(empty))
    return drain


@pytest.fixture
def ctx():
    import tracker_memory

    return type(
        "Ctx",
        (),
        {
            "repo": "o/r",
            "root": "/x/repo",
            "backend": drain_config.CLAUDE,
            "tracker": tracker_memory.MemoryTracker([mem_issue(1, [])]),
        },
    )()

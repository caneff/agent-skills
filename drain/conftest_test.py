"""Tests for `drain/conftest.py`'s fixture-wide guard against reaching the real `herdr`."""

import os
import subprocess

import drain_dispatch
import pytest
import shellcmd


@pytest.mark.parametrize(
    "call",
    [
        lambda ctx: shellcmd.herdr(["--help"]),
        lambda ctx: shellcmd.herdr_agent("x-host"),
        lambda ctx: drain_dispatch.prompt(ctx, "x-host", "hi"),
        lambda ctx: drain_dispatch.ensure_host(ctx),
        lambda ctx: drain_dispatch.stop_worker("x-host"),
    ],
    ids=[
        "shellcmd.herdr",
        "shellcmd.herdr_agent",
        "prompt",
        "ensure_host",
        "stop_worker",
    ],
)
def test_unmocked_herdr_calls_fail_loudly_2973(ctx, tmp_path, call):
    ctx.root = str(tmp_path)
    with pytest.raises(pytest.fail.Exception, match="herdr"):
        call(ctx)


def test_herdr_on_path_is_guarded_against_reaching_the_real_binary_2973(
    tmp_path, monkeypatch, _herdr_guard_bin
):
    spy_log = tmp_path / "spy.log"
    spy_dir = tmp_path / "outer-bin"
    spy_dir.mkdir()
    spy = spy_dir / "herdr"
    spy.write_text(
        f"#!/usr/bin/env python3\nopen({str(spy_log)!r}, 'a').write('called\\n')\n"
    )
    spy.chmod(0o755)
    # Replace every non-guard PATH slot with spy_dir and system dirs so no real
    # ambient `herdr` ever shadows spy_dir, while preserving guard vs outer order.
    parts = [
        p if p == _herdr_guard_bin else str(spy_dir)
        for p in os.environ["PATH"].split(os.pathsep)
    ]
    monkeypatch.setenv(
        "PATH", os.pathsep.join(dict.fromkeys([*parts, "/usr/bin", "/bin"]))
    )
    r = subprocess.run(["herdr", "--help"], capture_output=True, text=True)
    assert r.returncode != 0
    assert r.stderr.startswith("drain tests must not reach the real herdr")
    assert not spy_log.exists()


def test_sandbox_stub_on_path_passes_through_guard_2973(tmp_path, monkeypatch):
    stub = tmp_path / "herdr"
    stub.write_text("#!/bin/sh\necho ok\n")
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=os.pathsep)
    assert shellcmd.herdr(["status"]).stdout.strip() == "ok"

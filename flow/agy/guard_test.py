"""Every agy guard's own `hooks.json` command: it fails closed, and allows when healthy."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from hooks_testlib import argv, guard_handler, run_handler

AGY_DIR = Path(__file__).resolve().parent
CLAUDE_HOOKS_DIR = AGY_DIR.parent / "claude" / "hooks"


# `agy` runs the tool call after any hook failure; only exit 0 with a `deny` blocks
# it (docs/research/agy-headless-cli-reference.md, section 9). So each guard's own
# hooks.json command is run here as `agy` runs it, `sh -c` from the plugin folder.
GUARDS = ("git-guard", "footguns", "host-hazards")


def _plugin_copy(tmp_path: Path) -> Path:
    """This plugin beside the Claude hooks it wraps, copied where a test may break it."""
    flow = tmp_path / "flow"
    shutil.copytree(AGY_DIR, flow / "agy")
    shutil.copytree(CLAUDE_HOOKS_DIR, flow / "claude" / "hooks")
    return flow / "agy"


def _assert_denies(res: subprocess.CompletedProcess, case: str) -> None:
    assert res.returncode == 0, f"{case}: exit {res.returncode}, which agy allows"
    out = json.loads(res.stdout)
    assert out["decision"] == "deny", f"{case}: {out}"
    assert "failed closed" in out["reason"], f"{case}: {out}"


BROKEN_GUARD = {
    "exits non-zero": "import sys\nsys.exit(1)\n",
    "prints malformed JSON": "print('{not json')\n",
    "prints nothing": "",
    "prints no decision": "print('{}')\n",
    "prints an unknown decision": 'print(\'{\\"decision\\": \\"maybe\\"}\')\n',
    "prints two answers": 'print(\'{\\"decision\\": \\"allow\\"}\\n{}\')\n',
    "denies and exits non-zero": 'import sys\nprint(\'{\\"decision\\": \\"deny\\"}\')\nsys.exit(3)\n',
    "runs past its time limit": "import subprocess\nsubprocess.run(['sleep', '5'])\nprint('{\\\"decision\\\": \\\"allow\\\"}')\n",
    "does not parse": "def (\n",
}


@pytest.mark.parametrize("name", GUARDS)
@pytest.mark.parametrize("case", BROKEN_GUARD)
def test_every_guard_denies_when_it_fails(tmp_path: Path, name: str, case: str) -> None:
    plugin = _plugin_copy(tmp_path)
    command = guard_handler(name)["command"]
    script = re.search(r"\./(hooks/\w+\.py)", command).group(1)
    (plugin / script).write_text(BROKEN_GUARD[case], encoding="utf-8")
    # One second stands in for the guard's limit, so the hang case stays short.
    command = re.sub(r"(guard\.sh) \d+", r"\1 1", command)
    _assert_denies(run_handler(command, plugin, tmp_path), case)


@pytest.mark.parametrize("name", GUARDS)
def test_every_guard_denies_when_its_wrapper_is_missing(
    tmp_path: Path, name: str
) -> None:
    plugin = _plugin_copy(tmp_path)
    (plugin / "hooks" / "guard.sh").unlink()
    res = run_handler(guard_handler(name)["command"], plugin, tmp_path)
    _assert_denies(res, "missing guard.sh")


@pytest.mark.parametrize("name", GUARDS)
def test_every_healthy_guard_allows_a_benign_command(tmp_path: Path, name: str) -> None:
    res = run_handler(guard_handler(name)["command"], AGY_DIR, tmp_path)
    assert json.loads(res.stdout) == {"decision": "allow"}, res.stderr


@pytest.mark.parametrize("name", GUARDS)
def test_guard_time_limits_nest_inside_the_agy_timeout(name: str) -> None:
    handler = guard_handler(name)
    parts = argv(handler["command"])
    limit = int(parts[parts.index("./hooks/guard.sh") + 1])
    # guard.sh kills one second after its limit; agy kills at `timeout` and allows.
    assert limit + 1 < handler["timeout"]
    if "--timeout" in parts:
        assert int(parts[parts.index("--timeout") + 1]) < limit


@pytest.mark.parametrize("footguns_py", [None, "import sys\n"])
def test_footguns_guard_that_did_not_run_denies(
    tmp_path: Path, footguns_py: str | None
) -> None:
    plugin = _plugin_copy(tmp_path)
    py = plugin.parent / "claude" / "hooks" / "block-footguns.py"
    if footguns_py is None:
        py.unlink()
    else:
        # The guard's own crash handler: a systemMessage and exit 0.
        py.write_text(
            'print(\'{\\"systemMessage\\": \\"guard did not run\\"}\')\n',
            encoding="utf-8",
        )
    res = run_handler(guard_handler("footguns")["command"], plugin, tmp_path)
    out = json.loads(res.stdout)
    assert out["decision"] == "deny", out
    assert "did not run" in out["reason"]

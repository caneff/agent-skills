"""node-bootstrap.sh never reads an unanswered check as "installed"."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent / "node-bootstrap.sh"


@pytest.mark.parametrize("manifest", ["not json", "{}", '{"devDependencies": {}}'])
def test_a_manifest_naming_no_package_is_not_installed(tmp_path, manifest):
    """With npm's marker present, a package list that cannot be read, or is
    empty, runs the install and then fails: never a silent success."""
    script = tmp_path / "all-audits" / "harness" / "node-bootstrap.sh"
    script.parent.mkdir(parents=True)
    shutil.copy(SCRIPT, script)
    (tmp_path / "package.json").write_text(manifest)
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / ".package-lock.json").write_text("{}")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "npm").write_text(f'#!/bin/sh\necho "$*" > "{tmp_path}/npm-ran"\n')
    (bin_dir / "npm").chmod(0o755)
    r = subprocess.run(
        ["bash", str(script)],
        capture_output=True,
        text=True,
        env=dict(os.environ, PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}"),
    )
    assert r.returncode == 2, (r.returncode, r.stderr)
    assert (tmp_path / "npm-ran").read_text().startswith("ci "), r.stderr

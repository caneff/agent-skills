"""#3196: a sweep's audit children never open their own page. The fake `agy` and
`claude` each run `pagelib.py open` on their report with `AUDITS_NO_OPEN` unset
for the driver; only the driver's final index may open."""

import os
import subprocess
import sys
from pathlib import Path

import agy_session
import pytest
from driver_testlib import (
    DRIVER,
    _fake_openers,
    _init_git_repo,
    _mkdirs,
    _pages_opened,
)

HERE = Path(__file__).absolute().parent
PAGELIB = HERE / "harness" / "pagelib.py"


@pytest.mark.parametrize("backend", ["claude", "agy"])
def test_a_sweep_opens_only_the_index_not_each_audits_report(tmp_path, backend):
    repo, bin_dir, home = _mkdirs(tmp_path, "repo", "bin", "home")
    _init_git_repo(repo)
    opened, env = _fake_openers(bin_dir)  # stubs on PATH; chrome recorded
    for name, fixture in (
        ("claude", "fake_claude_fixture.sh"),
        ("agy", "fake_agy_fixture.sh"),
        ("gh", "fake_gh_fixture.sh"),
    ):
        Path(bin_dir, name).symlink_to(HERE / fixture)
    token = Path(home, agy_session.TOKEN)
    token.parent.mkdir(parents=True)
    token.write_text('{"token": {"refresh_token": "r-token"}}')
    env = {
        **os.environ,
        **env,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "HOME": home,
        "XDG_CACHE_HOME": str(tmp_path / "cache"),
        "XDG_DATA_HOME": str(tmp_path / "data"),
        "AUDITS_NO_SYNTH": "1",
        "CLAUDE_CODE_ENTRYPOINT": "cli",
        "FAKE_OPEN_PAGELIB": str(PAGELIB),
    }
    del env["AUDITS_NO_OPEN"]  # the driver's own process: attended
    out = tmp_path / "out"
    r = subprocess.run(
        [sys.executable, str(DRIVER), "sweep", repo, "--only", "dead-code",
         "--backend", backend, "--out", str(out)],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        env=env,
    )  # fmt: skip
    assert r.returncode == 0, r.stdout + r.stderr
    pages = _pages_opened(opened)
    assert [Path(p).name for p in pages] == ["index.html"], pages + [r.stderr]

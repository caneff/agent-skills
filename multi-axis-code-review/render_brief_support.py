"""Runs the `render-brief.py` CLI and reads what it printed."""
# test-only: the render_brief suites'

import os
import pwd
import re
import subprocess
from pathlib import Path

RENDER = Path(__file__).resolve().parent / "render-brief.py"


def render_line(
    worktree, diff, *extra, axis="standards", explicit_spec=False, repo="skills"
):
    """Run the CLI: (exit code, stdout, stderr). On success stdout is the one dispatch line."""
    real = Path(pwd.getpwuid(os.getuid()).pw_dir).resolve()
    assert Path(os.environ.get("HOME") or real).resolve() != real, (
        "this render would write the real review cache: "
        'mark the suite usefixtures("home")'
    )
    args = [
        "python3",
        RENDER,
        "--axis",
        axis,
        "--repo",
        repo,
        "--worktree",
        worktree,
        "--ticket",
        "1395",
        "--base",
        "origin/main",
        "--diff",
        diff,
        "--diff-command",
        "git -C WT diff origin/main...HEAD",
        "--commit",
        "abc1234 first commit",
        *extra,
    ]
    if (
        axis != "standards"
        and not {"--spec", "--no-spec"} & set(extra)
        and not explicit_spec
    ):
        args.append("--no-spec")
    done = subprocess.run(args, capture_output=True, text=True)
    return done.returncode, done.stdout, done.stderr


def render(worktree, diff, *extra, **kwargs):
    """The rendered brief itself: read from the file the dispatch line names."""
    code, out, err = render_line(worktree, diff, *extra, **kwargs)
    if code != 0:
        return code, out, err
    return code, brief_at(out), err


def brief_at(line):
    path = re.search(r"(/\S+\.md)", line)
    assert path, f"the dispatch line names no brief path: {line!r}"
    with Path(path.group(1)).open() as fh:
        return fh.read()


def section(out, heading):
    """The body of a `## heading` section, or None when there is no such heading."""
    m = re.search(
        rf"^## {re.escape(heading)}[^\n]*\n(.*?)(?=^## |\Z)", out, re.M | re.S
    )
    return m.group(1) if m else None

#!/usr/bin/env python3
"""`review_launch.py --ticket <n> [--ticket <m>...]`: everything before a
review wave's `Agent` calls, in one call (#2866).

In order: the usage gate (`claude-usage-gate.py`), the ticket read with its
comments (the jq program of `implement/SKILL.md` § The brief, run from there),
the diff capture (the blocks of `references/capture.md`, run from there) and
`render-brief.py` for each axis. It prints the prompt each `Agent` call takes,
unedited.

The base is `origin/<default>`, or `origin/spec-<p>` when the branch records
one. Exit 0: spawn all three. Exit 20: the usage gate says capped, nothing was
captured or rendered, spawn none. Exit 1: a step failed, named on stderr, and
no prompt is printed: spawn none. Exit 2: a usage error.
"""

import argparse
import re
import shlex
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
IMPLEMENT = HERE.parent / "implement"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(IMPLEMENT))
sys.path.insert(0, str(HERE.parent / "common"))
import review_cache
import shellcmd
from ticket_render_program import FETCH_RE

AXES = ("standards", "spec", "correctness")
CAPPED = 20


class LaunchError(Exception):
    pass


def run(args, cwd=None, ok=(0,)):
    """`args`' completed process; a status outside `ok`, or no process, raises."""
    try:
        done = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
    except OSError as exc:
        raise LaunchError(f"{args[0]} did not run: {exc}") from exc
    if done.returncode not in ok:
        said = (done.stderr or done.stdout).strip()
        raise LaunchError(f"{' '.join(args[:4])} exited {done.returncode}: {said}")
    return done


def git(worktree, *args):
    return shellcmd.git(["-C", worktree, *args]).stdout.strip()


def usage_gate():
    """`(status, line)`: 0 ok, 30 unread (still spawn), 20 capped."""
    done = run([sys.executable, str(HERE / "claude-usage-gate.py")], ok=(0, 20, 30))
    return done.returncode, done.stdout.strip()


def base_ref(worktree):
    """The fixed point, fetched: the recorded integration branch, else the
    remote's default branch."""
    git(worktree, "fetch", "--quiet", "origin")
    branch = git(worktree, "branch", "--show-current")
    recorded = shellcmd.git(
        ["-C", worktree, "config", f"branch.{branch}.base"], ok=(0, 1)
    ).stdout.strip()
    return f"origin/{recorded}" if recorded else shellcmd.default_branch(worktree)


def render_ticket(worktree, tickets):
    """The path of the spec file: every ticket of the clump, body and trusted
    comments, rendered as in `implement/SKILL.md` § The brief."""
    skill = (IMPLEMENT / "SKILL.md").read_text(encoding="utf-8")
    programs = {m["program"] for m in FETCH_RE.finditer(skill)}
    if len(programs) != 1:
        raise LaunchError(
            f"implement/SKILL.md carries {len(programs)} ticket renderers, not 1"
        )
    program = programs.pop()
    slug = shellcmd.origin_slug(worktree)
    if not slug:
        raise LaunchError("origin is not a github.com repo: the ticket cannot be read")
    parts = []
    for n in tickets:
        out = shellcmd.gh(
            [
                *["issue", "view", str(n), "--repo", slug],
                *["--json", "body,comments", "--jq", program],
            ],
            cwd=worktree,
        ).stdout
        if not out.strip():
            raise LaunchError(f"ticket #{n} rendered as nothing")
        parts.append(f"# Ticket #{n}\n\n{out}")
    path = Path(worktree) / ".scratch" / f"spec-{min(tickets)}.md"
    path.parent.mkdir(exist_ok=True)
    path.write_text("\n\n".join(parts), encoding="utf-8")
    return path


def capture_block(needle):
    """The one fenced block of `references/capture.md` holding `needle`."""
    text = (HERE / "references" / "capture.md").read_text(encoding="utf-8")
    blocks = [
        b for b in re.findall(r"^```\n(.*?)^```$", text, re.M | re.S) if needle in b
    ]
    if len(blocks) != 1:
        raise LaunchError(
            f"references/capture.md holds {len(blocks)} blocks with {needle!r}, not 1"
        )
    return blocks[0]


def capture(worktree, ticket, base):
    """`(patch path, stat line, diff command)` of the diff, captured by the
    documented blocks with this checkout's own scripts."""
    script = capture_block("review_ledger.py cache-dir") + capture_block(
        'diff "$fixed_point"...HEAD'
    )
    script = script.replace("~/.agents/skills/multi-axis-code-review", str(HERE))
    values = {"n": str(ticket), "worktree": worktree, "fixed_point": base}
    for name, value in values.items():
        line = f"{name}={shlex.quote(value)}"
        script, found = re.subn(
            rf"^{name}=<.*$", lambda _, line=line: line, script, flags=re.M
        )
        if found != 1:
            raise LaunchError(f"the capture block sets `{name}=<...>` {found} times")
    # The excludes the block built, for the command the brief carries.
    script += "printf 'pathspecs:%s\\n' \"${excludes[*]@Q}\"\n"
    out = run(["bash", "-c", script], cwd=worktree).stdout.splitlines()
    stat = next((ln for ln in out if ln.startswith("captured: ")), None)
    specs = next(
        (ln[len("pathspecs:") :] for ln in out if ln.startswith("pathspecs:")), None
    )
    patch = next(
        (ln.split()[-1] for ln in reversed(out) if ln.endswith(".patch")), None
    )
    if stat is None or specs is None or patch is None:
        raise LaunchError("the capture printed no stat line or no patch path")
    command = f"git -C {shlex.quote(worktree)} diff {base}...HEAD -- . {specs}".rstrip()
    return patch, stat, command


def test_command(worktree):
    done = run(
        [
            sys.executable,
            str(IMPLEMENT / "selector_check.py"),
            "command",
            "--root",
            worktree,
        ],
        ok=(0, 1),
    )
    return done.stdout.strip()


def render(args, axis, shared):
    argv = [sys.executable, str(HERE / "render-brief.py"), "--axis", axis, *shared]
    if axis == "correctness" and args.test_command:
        argv += ["--test-command", args.test_command]
    if axis != "standards":
        argv += ["--spec", str(args.spec_path)]
    for flag, values in (
        ("--ruling", args.ruling),
        ("--choice", args.choice),
        ("--claim", args.claim),
    ):
        for value in values:
            argv += [flag, value]
    return run(argv).stdout.strip()


def launch(args):
    worktree = git(args.worktree, "rev-parse", "--show-toplevel")
    status, gate = usage_gate()
    print(f"gate      {gate}", flush=True)
    if status == CAPPED:
        print("spawn     none: a capped axis did not run (SKILL.md § 4)")
        return CAPPED
    ticket = min(args.ticket)
    base = base_ref(worktree)
    args.spec_path = render_ticket(worktree, args.ticket)
    patch, stat, command = capture(worktree, ticket, base)
    print(f"spec      {args.spec_path}")
    print(f"capture   {patch}; {stat}")
    args.test_command = args.test_command or test_command(worktree)
    shared = ["--repo", review_cache.repo_for_checkout(worktree)]
    shared += ["--worktree", worktree, "--ticket", str(ticket), "--base", base]
    shared += ["--diff", patch, "--diff-command", command, "--capture-stat", stat]
    shared += ["--workers", str(args.workers), "--ceiling", str(args.ceiling)]
    shared += ["--round", str(args.round)]
    for line in git(worktree, "log", "--format=%h %s", f"{base}..HEAD").splitlines():
        shared += ["--commit", line]
    # Rendered before any line is printed: a failed axis leaves no partial wave to spawn.
    prompts = [(axis, render(args, axis, shared)) for axis in AXES]
    later = f" round {args.round}" if args.round > 1 else ""
    print(
        "Make these three `Agent` calls in one message, subagent_type "
        "`diff-reviewer`, model `opus`, each prompt the line as printed:"
    )
    for axis, prompt in prompts:
        print(f"\ndescription: {axis} review #{ticket}{later}\nprompt: {prompt}")
    return 0


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--ticket", type=int, action="append", required=True)
    ap.add_argument("--worktree", default=".")
    ap.add_argument("--ruling", action="append", default=[])
    ap.add_argument("--choice", action="append", default=[])
    ap.add_argument("--claim", action="append", default=[])
    ap.add_argument("--round", type=int, default=1)
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--ceiling", type=int, default=600)
    ap.add_argument("--test-command")
    args = ap.parse_args(argv)
    try:
        return launch(args)
    except (LaunchError, review_cache.CacheDirError, shellcmd.CmdError, OSError) as exc:
        print(f"review_launch: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

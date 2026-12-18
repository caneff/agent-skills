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
import importlib.util
import math
import os
import re
import shlex
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
IMPLEMENT = HERE.parent / "implement"
SPEC_RUN = HERE.parent / "implement-spec"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(IMPLEMENT))
sys.path.insert(0, str(HERE.parent / "common"))
sys.path.insert(0, str(SPEC_RUN))
import review_cache
import shellcmd
from clump_repo import recorded_base
from holds import LoopError
from ticket_render_program import FETCH_RE

AXES = ("standards", "spec", "correctness")
CAPPED = 20


class LaunchError(Exception):
    pass


def git(worktree, *args):
    return shellcmd.git(["-C", worktree, *args]).stdout.strip()


def resolve_backend(args):
    return args.backend or ("agy" if os.environ.get("ANTIGRAVITY_AGENT") else "claude")


def load_claude_gate():
    spec = importlib.util.spec_from_file_location(
        "claude_usage_gate", HERE / "claude-usage-gate.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def usage_gate(backend):
    """`(status, line)`: 0 ok, 30 unread (still spawn on claude), 20 capped."""
    if backend == "claude":
        done = shellcmd.run(
            [sys.executable, str(HERE / "claude-usage-gate.py")], ok=(0, 20, 30)
        )
        return done.returncode, done.stdout.strip()
    done = shellcmd.run(
        [sys.executable, str(IMPLEMENT / "gemini-usage-gate.py"), "--percent"],
        ok=None,
    )
    out, err = done.stdout.strip(), done.stderr.strip()
    if done.returncode != 0:
        detail = err or out or f"gemini-usage-gate.py exited {done.returncode}"
        if "unknown" not in detail.lower():
            detail = f"gemini usage unknown: {detail}"
        raise LaunchError(detail)
    parts = out.split()
    try:
        pct = float(parts[0]) if len(parts) >= 2 else float("nan")
        reset = int(parts[1]) if len(parts) >= 2 else -1
    except ValueError:
        pct, reset = float("nan"), -1
    if not math.isfinite(pct) or pct < 0 or reset < 0:
        raise LaunchError(f"gemini usage gate gave an unreadable reading: {out!r}")
    gate = load_claude_gate()
    now = time.time()
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(reset))
    word = "resets" if reset > now else "reset"
    if pct >= gate.BLOCK_PERCENT:
        line = f"gemini usage {pct:g}% at or above {gate.BLOCK_PERCENT}%, {word} {when}"
        until = gate.lifted_until(now)
        if until is not None:
            stamp = time.strftime("%Y-%m-%d %H:%M", time.localtime(until))
            return 0, f"{line}; gate lifted until {stamp}"
        return CAPPED, line
    return 0, f"gemini usage {pct:g}% ok, {word} {when}"


def base_ref(worktree):
    """The fixed point, fetched: the recorded integration branch, else the
    remote's default branch."""
    git(worktree, "fetch", "--quiet", "origin")
    branch = git(worktree, "branch", "--show-current")
    return f"origin/{recorded_base(worktree, branch)}"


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
    out = shellcmd.run(["bash", "-c", script], cwd=worktree).stdout.splitlines()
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
    """`(command, '')`, or `('', why)` when the seam section resolves none."""
    done = shellcmd.run(
        [
            *[sys.executable, str(IMPLEMENT / "selector_check.py")],
            *["command", "--root", worktree],
        ],
        ok=(0, 1),
    )
    command = done.stdout.strip()
    return command, "" if command else done.stderr.strip()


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
    return shellcmd.run(argv).stdout.strip()


def launch(args):
    backend = resolve_backend(args)
    worktree = git(args.worktree, "rev-parse", "--show-toplevel")
    status, gate = usage_gate(backend)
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
    if not args.test_command:
        args.test_command, why = test_command(worktree)
        if why:
            print(f"test      no command in the correctness brief: {why}")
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
    if backend == "agy":
        print(
            f"Make these three parallel `invoke_subagent` calls, "
            f'TypeName: "diff-reviewer", Model: {args.review_model}, '
            f"each Prompt the line as printed:"
        )
        for axis, prompt in prompts:
            role = f"{axis.title()} Reviewer #{ticket}{later}"
            print(
                f"\nRole: {role}\nTypeName: diff-reviewer\n"
                f"Model: {args.review_model}\nprompt: {prompt}"
            )
        return 0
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
    ap.add_argument("--backend", choices=("claude", "agy"))
    ap.add_argument("--review-model", choices=("pro", "inherit"))
    ap.add_argument("--ruling", action="append", default=[])
    ap.add_argument("--choice", action="append", default=[])
    ap.add_argument("--claim", action="append", default=[])
    ap.add_argument("--round", type=int, default=1)
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--ceiling", type=int, default=600)
    ap.add_argument("--test-command")
    args = ap.parse_args(argv)
    backend = resolve_backend(args)
    if backend == "agy" and args.review_model is None:
        ap.error("--review-model pro|inherit is required on agy")
    if backend == "claude" and args.review_model is not None:
        ap.error("--review-model is only valid on agy")
    try:
        return launch(args)
    except (
        LaunchError,
        LoopError,
        review_cache.CacheDirError,
        shellcmd.CmdError,
        OSError,
    ) as exc:
        print(f"review_launch: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

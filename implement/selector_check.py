#!/usr/bin/env python3
"""`selector_check.py command|list|comment|seam-section|extra-ran`:
the repo's per-change command, and the evidence a merge leaves on its PR.

`command --root <dir>` prints the command every per-change run uses: the
`**Narrowed**` command in `<dir>` (AGENTS.md § End-to-end seam) if one is
declared, else its `**Seam**` command. It exits
1, printing nothing on stdout and the gap on stderr, when there is no `AGENTS.md` or no such section,
when the section declares neither line, or when the line it would use names no
command: a guessed command is the absent answer read as a benign one
(`AGENTS.md` § Recurring defect classes, class 1). With `--rev <rev>` it reads
`AGENTS.md` as committed at `<rev>` instead of the working tree: a merge's run
passes its base, so a PR that edits its own seam section does not choose the
command that gates it. `list` and `comment` take the same `--rev`.

`--base <ref>` (all three, #1895) replaces the ref after `--changed` in the
declared command, so a slice on a spec's integration branch diffs against
`spec-<p>` and not the default branch: without it each landed slice widens
every later run. A command with no `--changed` is printed as declared.

`ci --root <dir> [--rev <rev>]` (#2277) exits 0 printing `declared` when the
seam section carries the line `- **CI**: runs the seam on PRs into spec-<p>`,
and 1 with the reason on stderr for anything else (`ci_in`). `command --slice`
is a slice's run: for a declared repo it prints no command, says so on stderr
and exits 0; for any other it prints the section's `**Slice**` command when it
declares one (#2601, `--base` rewrites its `--changed` ref as for `Narrowed`),
else the command as always. A `Slice` line naming no command exits 1.

`slice --root <dir> [--rev <rev>]` (#2601) exits 0 printing `declared` when the
seam section carries a usable `**Slice**` line, and 1 with the reason on stderr
for anything else: the merge reads it from the base to know a slice scope is
declared, since `command --slice` prints a command either way.

`deploy --root <dir> --before <sha>` (#2296) runs the repo's `Deploy` line for a
merge `drain` did not make (`run_deploy`).

`seam-section --root <dir> --base-rev <a> --head-rev <b>` (#1911) compares the
`## End-to-end seam` section's gate text (`gate_text`, #1975) at `<b>` with
its text at the merge base of the two, so it answers whether the PR edited it
(#3134): exit 0 printing `same`, 1 printing `differs`, 2 with the reason on
stderr when either cannot be read or has no section. A merge takes the
worker's green run only on a 0 (class 1).

`extra-ran --head <sha> --command <cmd> [--root <dir> --rev <rev>]` (#2066) reads a "PR up" report or PR
body on stdin and answers whether it vouches for one extra run (#1898) at that
head. The worker writes one line per extra run, exactly

    Extra run at: <40-char sha> | <command> | <k> pass, <f> fail

Exit 0 printing `<k> pass, <f> fail` when a line names `<cmd>` whole at
`<sha>` with `<k>` above zero and `<f>` zero, and no other line for that
command at that sha says otherwise. Exit 1 with the reason on stderr for
anything else: no line, a sha that is not a full one, another sha, no pass
count, a failure. Given `--root` and `--rev`, it also exits 1 when the seam
section of `AGENTS.md` at `<rev>` has a block naming `<cmd>` that says the run
is never skipped (`never_skipped`): a repo that wants the run at every merge
says so there. Only a vouched run may be skipped at the merge; on every other
answer it runs (class 1).

`list --root <dir> --state <file>` runs the listing command in `<dir>` and
records its exit status and output in `<file>`, after removing whatever an
earlier run left there. `comment --root <dir> --state <file> [--pr <n>
--repo <owner/name>]` prints the record and, given a PR, posts it; it is run
after the gating run, in the tree that run used, so it can name the suites the
run reused (`cache:`).

The declaration is read by `seam_declaration.py`, the listing and its comment are
`seam_listing.py` (which says what `list` and `comment` record), the gate text and
extra runs are `seam_gate.py`, and the deploy is `seam_deploy.py`.
"""

import argparse
import sys

from seam_declaration import agents_text, ci_of, per_change, slice_scope, unnarrowable
from seam_deploy import run_deploy
from seam_gate import extra_run_vouched, never_skipped, seam_section, seam_section_same
from seam_listing import comment_body, post, read_listing, record_listing

# How `command` starts its refusal on stderr; `drain` reads the reason
# after it.
UNDECLARED = "selector_check.py command: "


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    cmd = sub.add_parser("command")
    lst = sub.add_parser("list")
    cmt = sub.add_parser("comment")
    xr = sub.add_parser("extra-ran")
    xr.add_argument("--head", required=True)
    xr.add_argument("--command", required=True)
    xr.add_argument(
        "--root",
        help="with --rev: refuse when the seam section says the run is never skipped",
    )
    xr.add_argument("--rev")
    sl = sub.add_parser("slice")
    sl.add_argument("--root", required=True)
    sl.add_argument("--rev")
    ci = sub.add_parser("ci")
    ci.add_argument("--root", required=True)
    ci.add_argument("--rev")
    dep = sub.add_parser("deploy")
    dep.add_argument("--root", required=True)
    dep.add_argument(
        "--before", required=True, help="the default branch's sha just before the merge"
    )
    sec = sub.add_parser("seam-section")
    sec.add_argument("--root", required=True)
    sec.add_argument("--base-rev", required=True)
    sec.add_argument("--head-rev", required=True)
    for p in (cmd, lst, cmt):
        p.add_argument(
            "--base",
            help="the ref the narrowed command diffs against, in place of the declared one",
        )
        p.add_argument("--root", required=True)
        p.add_argument(
            "--rev",
            help="read AGENTS.md as committed at this rev, not the working tree",
        )
    cmd.add_argument(
        "--slice",
        action="store_true",
        help="a slice's run: the `Slice` command when declared; no command when the repo declares its CI runs the seam",
    )
    for p in (lst, cmt):
        p.add_argument("--state", required=True)
    cmt.add_argument("--pr")
    cmt.add_argument("--repo")
    return parser


def run_extra_ran(args, parser):
    if bool(args.root) != bool(args.rev):
        parser.error("--root and --rev go together")
    counts, why = extra_run_vouched(sys.stdin.read(), args.head, args.command)
    if not why and args.root:
        text, why = agents_text(args.root, args.rev)
        section = None if why else seam_section(text)
        if not why and section is None:
            why = f"AGENTS.md has no `## End-to-end seam` section at {args.rev}"
        if not why and never_skipped(section, args.command):
            why = f"the seam section says `{args.command}` is never skipped"
    if why:
        print(f"selector_check.py extra-ran: {why}", file=sys.stderr)
        return 1
    print(counts)
    return 0


def run_seam_section(args, parser):
    same, why = seam_section_same(args.root, args.base_rev, args.head_rev)
    if why:
        print(f"selector_check.py seam-section: {why}", file=sys.stderr)
        return 2
    print("same" if same else "differs")
    return 0 if same else 1


def run_slice(args, parser):
    command, why = slice_scope(args.root, args.rev)
    if not command:
        print(
            f"selector_check.py slice: not declared: {why or 'no `Slice` line'}",
            file=sys.stderr,
        )
        return 1
    print("declared")
    return 0


def run_ci(args, parser):
    ok, why = ci_of(args.root, args.rev)
    if not ok:
        print(f"selector_check.py ci: not declared: {why}", file=sys.stderr)
        return 1
    print("declared")
    return 0


def run_command(args, parser):
    if args.slice and ci_of(args.root, args.rev)[0]:
        print(
            "selector_check.py command: CI is declared to run the seam on PRs "
            "into spec-<p>: a slice runs no local suite",
            file=sys.stderr,
        )
        return 0
    command = why = None
    if args.slice:
        command, why = slice_scope(args.root, args.rev, args.base)
    if not command and not why:
        command, why = per_change(args.root, args.rev, args.base)
    if why:
        print(f"{UNDECLARED}{why}", file=sys.stderr)
        return 1
    print(command)
    if unnarrowable(command, args.base):
        print(
            f"selector_check.py command: --base {args.base} had no effect: no `--changed <ref>` in "
            f"`{command}`, so this run does not diff against it",
            file=sys.stderr,
        )
    return 0


def run_list(args, parser):
    return 0 if record_listing(args.root, args.state, args.rev, args.base) else 3


def run_comment(args, parser):
    if read_listing(args.root, args.rev, args.base) is None:
        return 0  # no narrowed line: no comment is owed, and none is the answer
    line = comment_body(args.root, args.state)
    print(line)
    if args.pr:
        if not args.repo:
            parser.error("--pr needs --repo")
        why = post(args.pr, args.repo, line)
        if why:
            print(f"selector comment not posted: {why}")
    return 0


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    runs = {
        "extra-ran": run_extra_ran,
        "seam-section": run_seam_section,
        "deploy": lambda args, parser: run_deploy(args.root, args.before),
        "slice": run_slice,
        "ci": run_ci,
        "command": run_command,
        "list": run_list,
        "comment": run_comment,
    }
    return runs[args.cmd](args, parser)


if __name__ == "__main__":
    sys.exit(main())

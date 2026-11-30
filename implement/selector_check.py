#!/usr/bin/env python3
"""`selector_check.py command|list|comment|seam-section|extra-ran`:
the repo's per-change command, and the evidence a merge leaves on its PR.

`command --root <dir>` prints the command every per-change run uses: the
`**Narrowed**` command of `<dir>/AGENTS.md` § End-to-end seam when one is
declared, otherwise its `**Seam**` command. It exits 1, printing nothing on
stdout and the gap on stderr, when there is no `AGENTS.md` or no such section,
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

`seam-section --root <dir> --base-rev <a> --head-rev <b>` (#1911) compares the
`## End-to-end seam` section's gate text (`gate_text`, #1975) at the two
revs: exit 0 printing `same`, 1 printing `differs`, 2 with the reason on
stderr when either rev cannot be read or has no section. The merge's seam-rerun skip reads it, so an edit
elsewhere in `AGENTS.md` no longer forces a rerun, and an unreadable side
keeps the rerun (class 1).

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
is never skipped (`never_skipped`): a repo that wants an unconditional rerun
says so there, and the skip honours it. Only a vouched run may be skipped at
the merge; every other answer keeps the rerun (class 1).

When that run is the narrowed command, the merge records what it selected
(#1593): `list` runs the narrowed command with `--list` before the run, and
`comment` posts one line, followed by the suites one per line in a fence:

    selector: listed <k> suites from `<command> --list`
    selector: not checked: <why>    no readable listing

The comment judges nothing: whether a suite that failed at night was selected
by any merge since the last green full run is the nightly backstop's question
(#1592), and this comment is what it reads. A run that is repeated for one PR
posts again, and the last `selector:` comment of a PR is the run it landed on.
Both subcommands exit 0 whatever they recorded, and a failed post is said on
stdout, so no caller has a status to read as a reason to hold or allow a merge.
`deploy_of` reads the optional `- **Deploy**: `<command>`` line and its
`- **Owed marker**:` line (#1726) for `drain`'s post-merge step; neither is gate
text, so editing them never forces a seam rerun.

A repo with no `Narrowed` line runs its `Seam` and gets no listing run (`list`
exits 3 and writes no state) and no comment.

`list --root <dir> --state <file>` runs the declared command with `--list`
appended in `<dir>` and records its exit status and output in `<file>`, after
removing whatever an earlier run left there. `comment --root <dir> --state
<file> [--pr <n> --repo <owner/name>]` prints the record and, given a PR, posts
it.

An absent listing is `not checked`, never an empty selection (class 1): a
listing that exited non-zero, printed nothing, was never run or whose state
file is gone. A suite is a whole line: the runner labels a suite with its
command (`node examples/z.test.mjs`), so the listing is read one suite per
line.
"""

import argparse
import collections
import fnmatch
import json
import os
import re
import subprocess
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
# The seam section's reader, imported as `closing_ticket.py` imports its own
# fence reader: a second copy of the grammar is a second place for its bugs.
sys.path.insert(0, os.path.join(_HERE, os.pardir, "implement-spec"))
from closing_ticket import SEAM_HEADING, declaration
from frontier import HEADING, key_line, unfenced

sys.path.insert(0, os.path.join(_HERE, os.pardir, "common"))
import shellcmd
import tracker as issue_tracker

LISTING_SECONDS = 600
_FAIL = re.compile(r"^FAIL (\S.*?)\s*$")
# How `command` starts its refusal on stderr; `drain/drain.py` reads the reason
# after it.
UNDECLARED = "selector_check.py command: "


# `command` is the declared command, or `None` with `error` saying why a
# present line names none.
Narrowed = collections.namedtuple("Narrowed", "command error", defaults=(None,))


def command_of(value):
    """The command a declared line names: its first backtick span, or the whole
    value with none. `None` when that is empty or only emphasis markers."""
    span = re.search(r"`([^`]+)`", value)
    command = (span.group(1) if span else value).strip()
    return command if command.strip("*_ ") else None


# `--changed <ref>` or `--changed=<ref>`; a following flag (`--changed --cov`)
# is no ref.
_CHANGED_REF = re.compile(r"(--changed(?:\s+|=))(?!-)\S+")


def against(command, base):
    """`command` with the ref after its `--changed` replaced by `base`; a
    command with no `--changed` (a `Seam` line, a repo's own runner) comes
    back as it was, and so does one when no `base` is given (#1895). The
    declared ref names the default branch, which on a spec's integration
    branch widens every later run by what earlier slices landed. Every
    `--changed <ref>` in a chained command is rewritten."""
    return _CHANGED_REF.sub(lambda m: m.group(1) + base, command) if base else command


def unnarrowable(command, base):
    """True when `base` was given and `command` has no `--changed <ref>` to
    point at it, so the run does not diff against `base` (#1895): a runner
    that takes its ref some other way, or a `Seam` command. Said on stderr,
    never silent."""
    return bool(base) and not _CHANGED_REF.search(command)


def narrowed_in(text, base=None):
    """`None` when `text` (an `AGENTS.md`) declares no `Narrowed` line (no
    comment is owed), else a `Narrowed`."""
    found = declaration(text)
    if not found or "narrowed" not in found:
        return None
    command = command_of(found["narrowed"])
    if not command:
        return Narrowed(None, "the `Narrowed` line names no command")
    return Narrowed(against(command, base))


def agents_text(root, rev=None):
    """`(text, None)`: `root/AGENTS.md`, as committed at `rev` when given; or
    `(None, why)`."""
    if rev is None:
        try:
            with open(os.path.join(root, "AGENTS.md")) as f:
                return f.read(), None
        except OSError as exc:
            return (
                None,
                f"no AGENTS.md could be read at {root} ({' '.join(str(exc).split())[:100]})",
            )
    try:
        return shellcmd.git(["-C", root, "show", f"{rev}:./AGENTS.md"]).stdout, None
    except shellcmd.CmdError as exc:
        return (
            None,
            f"no AGENTS.md could be read at {rev} ({' '.join(str(exc).split())[:150]})",
        )


def per_change(root, rev=None, base=None):
    """`(command, None)`: the repo's per-change command, the `Narrowed` one
    else the `Seam`; or `(None, why)` naming what the section lacks."""
    text, why = agents_text(root, rev)
    if why:
        return None, why
    found = declaration(text)
    if found is None:
        return None, "AGENTS.md has no `## End-to-end seam` section"
    for key, name in (("narrowed", "Narrowed"), ("seam", "Seam")):
        if key in found:
            command = command_of(found[key])
            return (
                (against(command, base), None)
                if command
                else (None, f"the `{name}` line names no command")
            )
    return (
        None,
        "AGENTS.md § End-to-end seam declares neither a `Narrowed` nor a `Seam` line",
    )


def read_narrowed(root, rev=None, base=None):
    """`narrowed_in` for `root/AGENTS.md` (at `rev`); no file declares
    nothing."""
    text, _ = agents_text(root, rev)
    return None if text is None else narrowed_in(text, base)


# What a deploy's output line starts with to be carried into drain's report
# when the repo declares no `Owed marker` of its own; a declared one adds to it.
DEFAULT_OWED = "owed:"

# `command` is the declared deploy command, `markers` the line starts that name
# what it leaves owed (the declared ones, then `DEFAULT_OWED`).
Deploy = collections.namedtuple("Deploy", "command markers")


def deploy_in(text):
    """`(Deploy, None)`, `(None, None)` when no `Deploy` line is declared, or
    `(None, why)` when the section or the line cannot be read, never "no
    deploy" (class 1). The grammar is `implement-spec/references/closing-ticket.md`'s."""
    found = declaration(text)
    if found is None:
        return None, "AGENTS.md has no `## End-to-end seam` section"
    if "deploy" not in found:
        return None, None
    command = command_of(found["deploy"])
    if not command:
        return None, "the `Deploy` line names no command"
    # the leading run of backticked spans only: later prose may quote other words
    lead = re.match(r"(?:\s*,?\s*`[^`]+`)+", found.get("owed marker", ""))
    declared = re.findall(r"`([^`]+)`", lead.group(0)) if lead else []
    return Deploy(
        command, (*(m.strip() for m in declared if m.strip()), DEFAULT_OWED)
    ), None


def deploy_of(root, rev=None):
    """`deploy_in` for `root/AGENTS.md` (at `rev`); an unreadable file is
    `(None, why)`, never "no deploy"."""
    text, why = agents_text(root, rev)
    return (None, why) if why else deploy_in(text)


# `command` is the declared screenshot command (its `{out}` the directory it writes
# the images to), `paths` the globs a changed file matches to make a PR visual.
Visual = collections.namedtuple("Visual", "command paths")
_LEADING_SPANS = re.compile(r"(?:\s*,?\s*`[^`]+`)+")


def visual_in(text):
    """`(Visual, None)`, `(None, None)` when no `Visual` line is declared, or
    `(None, why)` when the section or the declaration cannot be read, never "no
    visual check" (class 1, #2087). `- **Visual**: `<command>`` names the
    screenshot command, which must name `{out}`; `- **Visual paths**: `<glob>`,
    ...` (the leading backticked spans, prose after them ignored) names the files
    whose change makes a PR visual. A path line with no command line, or a
    command with no paths, is a refusal. Neither line is gate text."""
    found = declaration(text)
    if found is None:
        return None, "AGENTS.md has no `## End-to-end seam` section"
    if "visual" not in found:
        if "visual paths" in found:
            return None, "a `Visual paths` line with no `Visual` line"
        return None, None
    command = command_of(found["visual"])
    if not command:
        return None, "the `Visual` line names no command"
    if "{out}" not in command:
        return (
            None,
            "the `Visual` command does not name `{out}`, the directory it writes images to",
        )
    if "visual paths" not in found:
        return None, "the `Visual` line has no `Visual paths` line"
    lead = _LEADING_SPANS.match(found["visual paths"])
    paths = (
        tuple(g.strip() for g in re.findall(r"`([^`]+)`", lead.group(0)) if g.strip())
        if lead
        else ()
    )
    if not paths:
        return None, "the `Visual paths` line names no path"
    return Visual(command, paths), None


def visual_of(root, rev=None):
    """`visual_in` for `root/AGENTS.md` (at `rev`); an unreadable file is
    `(None, why)`, never "no visual check"."""
    text, why = agents_text(root, rev)
    return (None, why) if why else visual_in(text)


def visual_touched(visual, changed):
    """The files of `changed` a `visual.paths` glob matches (`fnmatch`, so `*`
    crosses `/`), in order."""
    return [f for f in changed if any(fnmatch.fnmatchcase(f, g) for g in visual.paths)]


def record_listing(root, state_path, rev=None, base=None):
    """Run the listing and write the state file. Returns False when the repo
    declares no narrowed line: nothing is written. Any state an earlier run
    left is removed first, so a run that dies before writing is read as
    "no listing record", never as the previous merge's listing."""
    if os.path.exists(state_path):
        os.remove(state_path)
    narrowed = read_narrowed(root, rev, base)
    if narrowed is None:
        return False
    state = {
        "command": narrowed.command,
        "status": None,
        "listing": [],
        "error": narrowed.error,
    }
    if narrowed.command:
        state["command"] += " --list"
        try:
            out = subprocess.run(
                ["sh", "-c", state["command"]],
                cwd=root,
                capture_output=True,
                text=True,
                timeout=LISTING_SECONDS,
            )
            state["status"] = out.returncode
            state["listing"] = [x.strip() for x in out.stdout.splitlines() if x.strip()]
        except (OSError, subprocess.TimeoutExpired) as exc:
            state["error"] = (
                f"the listing command could not run ({' '.join(str(exc).split())[:150]})"
            )
    with open(state_path, "w") as f:
        json.dump(state, f)
    return True


def seam_section(text):
    """The raw text of `text`'s `## End-to-end seam` section, heading to the
    next heading of the same or a higher level (its own subsections are part
    of it), or `None` when it has none. A heading inside a fence is an
    example and neither starts nor ends it. The whole section, prose included:
    a scope sentence there chooses the gate as much as a `Narrowed` line."""
    raw = text.splitlines()
    start = level = None
    for index, line in unfenced(raw):
        if start is None:
            if SEAM_HEADING.match(line):
                start, level = index, len(line.strip().split()[0])
        elif HEADING.match(line) and len(line.strip().split()[0]) <= level:
            return "\n".join(raw[start:index]).rstrip()
    return None if start is None else "\n".join(raw[start:]).rstrip()


# A scope or extra-run sentence says that something runs: "a puzzle update
# runs only ...", "a lib edit reruns ...". That wording is the grammar (#1975):
# a command named in backticks with no such word is prose to the comparison.
_RUN_WORD = re.compile(
    r"\b(?:re)?(?:run|runs|running)\b|\bexecut(?:e|es|ing)\b", re.IGNORECASE
)
# "never skips it", "is never skipped": a repo's rule that an extra run is
# rerun whatever the worker's report says (#2066). It is gate text although it
# says nothing "runs": editing it changes what the merge must do.
_NEVER_SKIP = re.compile(
    r"\b(?:never|not|no)\s+(?:be\s+)?skip(?:s|ped|ping)?\b", re.IGNORECASE
)
_ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s")


def gate_blocks(section):
    """The section's blocks as `(fenced, text)`: a paragraph, a list item
    (with its wrapped lines) or one fenced line, the text
    whitespace-normalised. A sentence that wraps is one block, so an
    edit on its second line is an edit to it."""
    raw = section.splitlines()
    reachable = {index for index, _ in unfenced(raw)}
    blocks, current = [], []

    def flush():
        if current:
            blocks.append((False, " ".join(current)))
            current.clear()

    for index, line in enumerate(raw):
        if index not in reachable:  # a fenced line is a command or an example
            flush()
            blocks.append((True, " ".join(line.split())))
        elif not line.strip() or HEADING.match(line):
            flush()
        else:
            if _ITEM.match(line):
                flush()
            current.append(line.strip())
    flush()
    return blocks


def gate_text(section):
    """What of a seam `section` the merge would run, as one normalised string
    (#1975): the `Seam` and `Narrowed` commands (trailing prose dropped),
    every fenced line, and every block that says something runs (`_RUN_WORD`),
    which is a scope or extra-run sentence (#1898). Anything else is prose
    about the gate; a `Blind to` item is prose however it is worded."""
    kept = []
    for fenced, block in gate_blocks(section):
        pair = None if fenced else key_line(block)
        if pair and pair[0] in ("seam", "narrowed"):
            kept.append(f"{pair[0]}: {command_of(pair[1])}")
        elif pair and pair[0] in (
            "blind to",
            "deploy",
            "owed marker",
            "visual",
            "visual paths",
        ):
            continue
        elif fenced or _RUN_WORD.search(block) or _NEVER_SKIP.search(block):
            kept.append(block)
    return "\n".join(kept)


def never_skipped(section, command):
    """Whether a block of the seam `section` names `command` in backticks and
    says it is never skipped."""
    return any(
        not fenced and f"`{command}`" in block and _NEVER_SKIP.search(block)
        for fenced, block in gate_blocks(section)
    )


def seam_section_same(root, base_rev, head_rev):
    """`(True|False, None)`: whether the seam section's gate text reads the
    same at both revs (`gate_text`, #1975); or `(None, why)` when either side
    cannot be read or has no section, which the merge reads as "rerun"
    (#1911), never as "unchanged". A section that exists, even one declaring
    no parseable `Seam`/`Narrowed` line, and gates the same on both sides is
    `same`, since nothing in it changed what gates the PR."""
    sections = []
    for rev in (base_rev, head_rev):
        text, why = agents_text(root, rev)
        if why:
            return None, why
        section = seam_section(text)
        if section is None:
            return None, f"AGENTS.md has no `## End-to-end seam` section at {rev}"
        sections.append(gate_text(section))
    return sections[0] == sections[1], None


# The worker's report line for an extra run (#2066): sha, command, counts.
_EXTRA_RUN = re.compile(r"^Extra run at: (\S+) \| (.+) \| (.+?)\s*$", re.MULTILINE)
_COUNTS = re.compile(r"^(\d+) pass, (\d+) fail$")


def extra_run_vouched(text, head, command):
    """`(counts, None)` when `text` vouches for `command` at `head`, else
    `(None, why)`. Every line for that command at that sha must be green: one
    red line among green ones is a failure, never a pass."""
    named = [
        (sha, counts)
        for sha, cmd, counts in _EXTRA_RUN.findall(text or "")
        if cmd == command
    ]
    if not named:
        return None, f"no `Extra run at:` line names `{command}`"
    if not all(re.fullmatch(r"[0-9a-f]{40}", sha) for sha, _ in named):
        return (
            None,
            f"`{command}` is named with a sha that is not a full 40-character one",
        )
    here = [counts for sha, counts in named if sha == head]
    if not here:
        return None, f"`{command}` is named, but not at {head}"
    for counts in here:
        match = _COUNTS.match(counts)
        if not match:
            return None, f"`{command}` has no pass count: {counts!r}"
        if int(match.group(2)):
            return None, f"`{command}` reports a failure: {counts}"
        if not int(match.group(1)):
            return None, f"`{command}` reports no pass: {counts}"
    return here[0], None


def failing_suites(log_path):
    """`(suites, None)` in first-seen order, or `([], why)`: the suites a seam
    log names as failed, which the nightly backstop reads (`backstop/`). A
    `FAIL <suite>` is read only at the start of a line, since a passing suite
    that reprints a child's failure indents it, and names the rest of the
    line, since a suite is labelled with its whole command."""
    try:
        with open(log_path, errors="replace") as f:
            found = [m.group(1) for m in (_FAIL.match(x) for x in f) if m]
    except OSError as exc:
        return (
            [],
            f"the seam's log could not be read ({' '.join(str(exc).split())[:100]})",
        )
    if not found:
        return [], "the seam's log has no `FAIL <suite>` line"
    return list(dict.fromkeys(found)), None


def record(state_path):
    """The comment for one merge: the listing the narrowed run selected."""

    def unchecked(why):
        return f"selector: not checked: {why}"

    try:
        with open(state_path) as f:
            state = json.load(f)
    except FileNotFoundError:
        return unchecked("no listing record (the narrowed listing step did not run)")
    except (OSError, ValueError) as exc:
        return unchecked(
            f"the listing record could not be read ({' '.join(str(exc).split())[:100]})"
        )
    try:
        listing = list(state["listing"])
    except (KeyError, TypeError):
        return unchecked("the listing record has no listing")
    if state.get("error"):
        return unchecked(state["error"])
    if state.get("status") != 0:
        return unchecked(f"`{state.get('command')}` exited {state.get('status')}")
    if not listing:
        return unchecked(f"`{state.get('command')}` printed nothing")
    noun = "suite" if len(listing) == 1 else "suites"
    return (
        f"selector: listed {len(listing)} {noun} from `{state['command']}`\n\n```\n"
        + "\n".join(listing)
        + "\n```"
    )


def post(pr, repo, body, tracker=None):
    """`None` when posted, else why not: said, never raised. `tracker` is the issue module's
    adapter for `repo`, the `gh` one unless a test passes the in-memory one."""
    try:
        (tracker or issue_tracker.GhTracker(repo)).comment(pr, body)
    except issue_tracker.TrackerError as exc:
        # The error reads `<command>: <why>` and the command carries the whole body: the tail is the reason.
        return " ".join(str(exc).split())[-150:]
    return None


def main(argv=None):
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
    for p in (lst, cmt):
        p.add_argument("--state", required=True)
    cmt.add_argument("--pr")
    cmt.add_argument("--repo")
    args = parser.parse_args(argv)
    if args.cmd == "extra-ran":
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
    if args.cmd == "seam-section":
        same, why = seam_section_same(args.root, args.base_rev, args.head_rev)
        if why:
            print(f"selector_check.py seam-section: {why}", file=sys.stderr)
            return 2
        print("same" if same else "differs")
        return 0 if same else 1
    if args.cmd == "command":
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
    if args.cmd == "list":
        return 0 if record_listing(args.root, args.state, args.rev, args.base) else 3
    if read_narrowed(args.root, args.rev, args.base) is None:
        return 0  # no narrowed line: no comment is owed, and none is the answer
    line = record(args.state)
    print(line)
    if args.pr:
        if not args.repo:
            parser.error("--pr needs --repo")
        why = post(args.pr, args.repo, line)
        if why:
            print(f"selector comment not posted: {why}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

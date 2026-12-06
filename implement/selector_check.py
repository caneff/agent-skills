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

`ci --root <dir> [--rev <rev>]` (#2277) exits 0 printing `declared` when the
seam section carries the line `- **CI**: runs the seam on PRs into spec-<p>`,
and 1 with the reason on stderr for anything else (`ci_in`). `command --slice`
is a slice's run: for a declared repo it prints no command, says so on stderr
and exits 0; for any other it prints the command as always.

`deploy --root <dir> --before <sha>` (#2296) runs the repo's `Deploy` line for a
merge `drain` did not make (`run_deploy`).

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
(#1593): `list` runs the listing command before the run, and
`comment` posts one line, followed by the suites one per line in a fence:

    selector: listed <k> suites from `<listing command>`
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

The listing command is the section's `Listing` line, else the narrowed command
with `--list` appended when that is one plain command, else there is none and
nothing runs (#2240; which is which:
`implement-spec/references/closing-ticket.md`). A listing past
`LISTING_SECONDS` has its whole process group killed, and so does one whose
caller dies.

`list --root <dir> --state <file>` runs the listing command in `<dir>` and
records its exit status and output in `<file>`, after removing whatever an
earlier run left there. `comment --root <dir> --state <file> [--pr <n>
--repo <owner/name>]` prints the record and, given a PR, posts it.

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
from pathlib import Path

_HERE = Path(__file__).resolve().parent
# The seam section's reader, imported as `closing_ticket.py` imports its own
# fence reader: a second copy of the grammar is a second place for its bugs.
sys.path.insert(0, str(_HERE.parent / "implement-spec"))
from closing_ticket import SEAM_HEADING, declaration
from frontier import HEADING, key_line, unfenced

sys.path.insert(0, str(_HERE.parent / "common"))
import scratch_run
import shellcmd
import tracker as issue_tracker

LISTING_SECONDS = 600
_FAIL = re.compile(r"^FAIL (\S.*?)\s*$")
# How `command` starts its refusal on stderr; `drain/drain.py` reads the reason
# after it.
UNDECLARED = "selector_check.py command: "


# `command` is the command that lists, or `None` with `error` saying why there
# is none.
Listing = collections.namedtuple("Listing", "command error", defaults=(None,))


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


# What makes a command more than one plain command, quoted or not: appended to
# such a line, `--list` reaches at most its last part and the rest runs for
# real (#2240). Read this widely on purpose, since a false match only costs a
# listing.
_NOT_PLAIN = re.compile(r"[;&|<>()#]")


def listing_in(text, base=None):
    """`None` when `text` (an `AGENTS.md`) declares no `Narrowed` line (no
    comment is owed), else a `Listing`: the `Listing` line's command as
    declared, or the `Narrowed` command with `--list` appended when that is one
    plain command. Anything else names no listing command, and says why."""
    found = declaration(text)
    if not found or "narrowed" not in found:
        return None
    key = "listing" if "listing" in found else "narrowed"
    command = command_of(found[key])
    if not command:
        return Listing(None, f"the `{key.title()}` line names no command")
    command = against(command, base)
    if key == "listing":
        return Listing(command)
    found_in = _NOT_PLAIN.search(command)
    if found_in:
        return Listing(
            None,
            f"`{command}` is not one plain command (it holds `{found_in.group()}`), "
            "so `--list` is not appended to it; declare a `Listing` line",
        )
    return Listing(f"{command} --list")


def agents_text(root, rev=None):
    """`(text, None)`: `root/AGENTS.md`, as committed at `rev` when given; or
    `(None, why)`."""
    if rev is None:
        try:
            return (Path(root) / "AGENTS.md").read_text(), None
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


# The one value a `- **CI**:` line may carry (#2277), compared lowercased with
# whitespace runs folded and a trailing period dropped. `<p>` is literal.
CI_DECLARATION = "runs the seam on PRs into spec-<p>"


def ci_in(text):
    """`(True, None)` when `text` (an `AGENTS.md`) declares that its CI runs the
    seam on PRs into a spec's integration branch, else `(False, why)`. The
    grammar, and what "not declared" costs the repo, is
    `implement-spec/references/closing-ticket.md`'s."""
    found = declaration(text)
    if found is None:
        return False, "AGENTS.md has no `## End-to-end seam` section"
    if "ci" not in found:
        return False, "the seam section has no `CI` line"
    value = " ".join(found["ci"].split()).rstrip(".").lower()
    if value != CI_DECLARATION.lower():
        return False, (
            f"the `CI` line reads `{found['ci']}`, not the declaration "
            f"`{CI_DECLARATION}`"
        )
    return True, None


def ci_of(root, rev=None):
    """`ci_in` for `root/AGENTS.md` (at `rev`); an unreadable file is
    `(False, why)`."""
    text, why = agents_text(root, rev)
    return (False, why) if why else ci_in(text)


def read_listing(root, rev=None, base=None):
    """`listing_in` for `root/AGENTS.md` (at `rev`); no file declares
    nothing."""
    text, _ = agents_text(root, rev)
    return None if text is None else listing_in(text, base)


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
    return Deploy(
        command, (*leading_spans(found.get("owed marker", "")), DEFAULT_OWED)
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


def leading_spans(value):
    """The backticked spans a value starts with, in order (prose after them is
    ignored); `()` when it starts with none."""
    lead = _LEADING_SPANS.match(value)
    return (
        tuple(x.strip() for x in re.findall(r"`([^`]+)`", lead.group(0)) if x.strip())
        if lead
        else ()
    )


def visual_in(text):
    """`(Visual, None)`, `(None, None)` when no `Visual` line is declared, or
    `(None, why)` when the section or the declaration cannot be read, never "no
    visual check" (class 1, #2087). The grammar is
    `implement-spec/references/closing-ticket.md`'s."""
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
        return None, "the `Visual` command does not name `{out}`"
    if "visual paths" not in found:
        return None, "the `Visual` line has no `Visual paths` line"
    paths = leading_spans(found["visual paths"])
    if not paths:
        return None, "the `Visual paths` line names no path"
    return Visual(command, paths), None


def visual_of(root, rev=None):
    """`visual_in` for `root/AGENTS.md` (at `rev`); an unreadable file is
    `(None, why)`, never "no visual check"."""
    text, why = agents_text(root, rev)
    return (None, why) if why else visual_in(text)


def visual_touches(visual, changed):
    """Whether a file of `changed` matches a `visual.paths` glob (`fnmatch`, so
    `*` crosses `/`)."""
    return any(fnmatch.fnmatchcase(f, g) for f in changed for g in visual.paths)


def record_listing(root, state_path, rev=None, base=None):
    """Run the listing and write the state file. Returns False when the repo
    declares no narrowed line: nothing is written. Any state an earlier run
    left is removed first, so a run that dies before writing is read as
    "no listing record", never as the previous merge's listing."""
    if Path(state_path).is_file():
        Path(state_path).unlink()
    lister = read_listing(root, rev, base)
    if lister is None:
        return False
    state = {
        "command": lister.command,
        "status": None,
        "listing": [],
        "error": lister.error,
    }
    if lister.command:
        try:
            status, out = scratch_run.run_group(
                ["sh", "-c", lister.command],
                root,
                LISTING_SECONDS,
                stderr=subprocess.DEVNULL,
                lifeline=True,
            )
            state["status"] = status
            state["listing"] = [x.strip() for x in out.splitlines() if x.strip()]
        except (OSError, scratch_run.ScratchError) as exc:
            state["error"] = (
                f"the listing command could not run ({' '.join(str(exc).split())[:150]})"
            )
    with Path(state_path).open("w") as f:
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
        elif pair and pair[0] == "ci":
            kept.append(
                f"ci: {pair[1]}"
            )  # whatever it says: it picks the slice's gate (#2277)
        elif pair and pair[0] in (
            "blind to",
            "listing",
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


def reported_extra_runs(text):
    """The commands `text`'s `Extra run at:` lines name, at any sha, in
    first-seen order."""
    return list(dict.fromkeys(cmd for _, cmd, _ in _EXTRA_RUN.findall(text or "")))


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
        with Path(log_path).open(errors="replace") as f:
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
        with Path(state_path).open() as f:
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


# How long a merge's deploy may run before its process group is killed and it
# is reported failed; `drain` reads the same bound.
DEPLOY_SECONDS = float(os.environ.get("DRAIN_DEPLOY_SECONDS", 1800))


def owed_lines(deploy, lines):
    """Every output line starting with one of `deploy`'s owed markers, case
    ignored, stripped: what the deploy still owes by eye. `drain` reads the
    same."""
    markers = tuple(m.lower() for m in deploy.markers)
    return [x.strip() for x in lines if x.strip().lower().startswith(markers)]


def deploy_refusal(root, before):
    """Why a deploy at `root` with `{before}` set to `before` must not run, or
    None: `before` is not a commit there (empty, or a placeholder never
    filled), or the checkout is not on its default branch, which is the tree
    the deploy would ship. `drain` refuses both (class 1)."""
    found = shellcmd.git(
        ["-C", root, "rev-parse", "--verify", "--quiet", f"{before}^{{commit}}"],
        ok=(0, 1),
    )
    if not before.strip() or found.returncode:
        return (
            f"`--before` {before!r} is not a commit here, so `{{before}}` has no value"
        )
    head = shellcmd.git(
        ["-C", root, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD"],
        ok=(0, 1),
    ).stdout.strip()
    if not head:
        return "the default branch cannot be read (no refs/remotes/origin/HEAD)"
    local = head.split("/", 1)[-1]
    current = shellcmd.git(["-C", root, "branch", "--show-current"]).stdout.strip()
    if current != local:
        return f"the checkout is on {current or 'a detached HEAD'}, not {local}"
    return None


def run_deploy(root, before):
    """`deploy --root <dir> --before <sha>` (#2296): the merge routes other than
    `drain` (`/implement`, a `--chris-merges` hand-over) run the repo's `Deploy`
    line the way `drain` does. It runs the command from `<dir>` with `{before}`
    filled, prints its output, then each line starting with an `Owed marker` as
    `deploy: <line>`. Exit 0 when the deploy exited 0, or printing `no deploy
    declared` when the repo declares none; 1 printing `deploy failed: <why>` for
    a refused `--before` or checkout (`deploy_refusal`), a non-zero exit, a
    timeout (its process group killed) or a command that would not start; 2
    with the reason on stderr when the declaration cannot be read, never "no
    deploy" (class 1)."""
    deploy, why = deploy_of(root)
    if why:
        print(f"selector_check.py deploy: {why}", file=sys.stderr)
        return 2
    if deploy is None:
        print("no deploy declared")
        return 0
    try:
        refused = deploy_refusal(root, before)
    except shellcmd.CmdError as exc:
        refused = f"git could not read the checkout: {exc}"
    if refused:
        print(f"deploy failed: {refused}: `{deploy.command}`")
        return 1
    command = deploy.command.replace("{before}", before)
    try:
        status, text = scratch_run.run_group(
            ["sh", "-c", command], root, DEPLOY_SECONDS
        )
    except scratch_run.ScratchError:
        print(
            f"deploy failed: timed out after {DEPLOY_SECONDS:g} s "
            f"(its process group was killed): `{command}`"
        )
        return 1
    except OSError as exc:
        print(f"deploy failed: could not start: {exc}: `{command}`")
        return 1
    print(f"deploy: ran `{command}`")
    lines = text.splitlines()
    for line in lines:
        print(line)
    for line in owed_lines(deploy, lines):
        print(f"deploy: {line}")
    if status:
        print(f"deploy failed: exited {status}")
        return 1
    return 0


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
        help="a slice's run: print no command when the repo declares its CI runs the seam",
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
    if args.cmd == "deploy":
        return run_deploy(args.root, args.before)
    if args.cmd == "ci":
        ok, why = ci_of(args.root, args.rev)
        if not ok:
            print(f"selector_check.py ci: not declared: {why}", file=sys.stderr)
            return 1
        print("declared")
        return 0
    if args.cmd == "command" and args.slice and ci_of(args.root, args.rev)[0]:
        print(
            "selector_check.py command: CI is declared to run the seam on PRs "
            "into spec-<p>: a slice runs no local suite",
            file=sys.stderr,
        )
        return 0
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
    if read_listing(args.root, args.rev, args.base) is None:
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

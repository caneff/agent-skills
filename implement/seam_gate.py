"""What of the seam section gates a merge, and whether a worker's report vouches for
an extra run. The CLI over it is `selector_check.py`.
"""

import re
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE.parent / "implement-spec"))
from closing_ticket import SEAM_HEADING
from frontier import HEADING, key_line, unfenced
from seam_declaration import agents_text, command_of

sys.path.insert(0, str(_HERE.parent / "common"))
import shellcmd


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
    (#1975): the `Seam`, `Narrowed` and `Slice` commands (prose after
    them dropped),
    every fenced line, and every block that says something runs (`_RUN_WORD`),
    which is a scope or extra-run sentence (#1898). Anything else is prose
    about the gate; a `Blind to` item is prose however it is worded."""
    kept = []
    for fenced, block in gate_blocks(section):
        pair = None if fenced else key_line(block)
        if pair and pair[0] in ("seam", "narrowed", "slice"):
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
            "advisory checks",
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
    """`(True|False, None)`: whether the PR at `head_rev` leaves the seam
    section's gate text (`gate_text`, #1975) as it is where the PR left
    `base_rev` (their merge base), so an edit that landed on the base since is
    not the PR's (#3134); or `(None, why)` when there is no merge base or
    either side cannot be read or has no section, which the merge reads as "run
    it" (#1911), never as "unchanged". A section that exists, even one
    declaring no parseable `Seam`/`Narrowed` line, and gates the same on both
    sides is `same`, since nothing in it changed what gates the PR."""
    try:
        fork = shellcmd.git(["merge-base", base_rev, head_rev], cwd=root)
    except shellcmd.CmdError as exc:
        return None, f"no merge base of {base_rev} and {head_rev}: {exc}"
    sections = []
    for rev in (fork.stdout.strip(), head_rev):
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

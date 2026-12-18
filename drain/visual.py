"""The pure parts of drain's visual check before a merge (#2087): which
images pair up, what the judge is asked, and how its answer is read.
`drain` runs the screenshots and the judge and owns every side effect;
this file reads and writes only what its callers hand it.

A **pair** is one surface rendered on current main (`base`) and on the PR
merged into it (`head`), the same file name in each side's output
directory. The judge answers one line per pair, `verdict <name>: <word>`
(`judge_prompt` states the words). Only `pass` lets the PR merge: a pair the
judge left unanswered or answered unreadably is `unsure`, one answered
twice takes the worse answer, and a surface only one side rendered is
`unsure` without asking the judge (class 1: never a benign default).
"""

import collections
import os
import re
from pathlib import Path

PASS, REGRESSION, UNSURE = "pass", "regression", "unsure"
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp", ".gif")
# Characters of the PR's "What changed" the judge's prompt carries.
WHAT_CHANGED_CHARS = 1500
# The longest reason kept from a judge's verdict line.
WHY_CHARS = 200
# `verdict <name>: <word>...`: the name is everything up to the first colon.
VERDICT_LINE = re.compile(
    r"^[ \t]*verdict[ \t]+(\S+?):[ \t]*(.*?)[ \t]*$", re.MULTILINE
)
_SECTION_START = re.compile(r"^\s*(?:#{1,6}\s|\*\*)")
_WHAT_CHANGED = re.compile(r"^\s*(?:#{1,6}\s*|\*\*)what changed\b", re.IGNORECASE)

# `base` / `head` are a path, or `None` when that side rendered no such image.
Pair = collections.namedtuple("Pair", "name base head")
# `kind` is `PASS`, `REGRESSION` or `UNSURE`; `why` is empty for a pass.
Verdict = collections.namedtuple("Verdict", "kind why")


def images_in(directory):
    """The image files under `directory`, as paths relative to it, sorted."""
    return sorted(
        os.path.relpath(Path(root, name), directory)
        for root, _, files in os.walk(directory)
        for name in files
        if name.lower().endswith(IMAGE_SUFFIXES)
    )


def pair_up(base_dir, head_dir):
    """A `Pair` per image name either side holds, in name order."""
    base, head = set(images_in(base_dir)), set(images_in(head_dir))
    return [
        Pair(
            name,
            str(Path(base_dir, name)) if name in base else None,
            str(Path(head_dir, name)) if name in head else None,
        )
        for name in sorted(base | head)
    ]


def what_changed(body):
    """The PR body's "What changed" section, else its start, cut to `WHAT_CHANGED_CHARS`;
    `(no PR body)` when it has none."""
    lines = (body or "").splitlines()
    for i, line in enumerate(lines):
        if _WHAT_CHANGED.match(line):
            rest = [
                re.sub(r"^\s*(?:#{1,6}\s*|\*\*)what changed\W*", "", line, flags=re.I)
            ]
            for nxt in lines[i + 1 :]:
                if _SECTION_START.match(nxt):
                    break
                rest.append(nxt)
            text = " ".join(" ".join(rest).split())
            if text:
                return text[:WHAT_CHANGED_CHARS]
    return " ".join((body or "").split())[:WHAT_CHANGED_CHARS] or "(no PR body)"


def judge_prompt(pairs, ticket_text, changed):
    """The visual judge's prompt for the two-sided `pairs`."""
    listing = "\n".join(f"- {p.name}: base {p.base} head {p.head}" for p in pairs)
    return (
        "You are the visual judge for an unattended drain, before it merges a PR that changes what a "
        "user sees. Below, each surface is shown on current main (base) and on the PR merged into "
        "main (head). Open every image with the Read or read_file tool and compare each pair. A difference the "
        "ticket asks for is a pass. A regression is anything else a user would call broken: a blank "
        "or solid shape where an icon was, a label that cannot be read against its background, a "
        "misplaced or missing control, a control unlike its siblings, text cut off or overlapping. "
        "Change nothing.\n\n"
        f"Ticket text:\n{ticket_text}\n\nThe PR's What changed:\n{changed}\n\nPairs:\n{listing}\n\n"
        "Answer with one line per pair and nothing after them, exactly "
        f"`verdict <name>: {PASS}`, `verdict <name>: {REGRESSION}: <what>` or "
        f"`verdict <name>: {UNSURE}: <why>`."
    )


def read_verdict(text):
    """The `Verdict` one `verdict` line's text after the colon says."""
    word = text.strip()
    lowered = word.lower()
    if lowered == PASS:
        return Verdict(PASS, "")
    for kind in (REGRESSION, UNSURE):
        if lowered == kind or lowered.startswith(kind + ":"):
            why = word[len(kind) :].lstrip(": ") or "no reason given"
            return Verdict(kind, why[:WHY_CHARS])
    return Verdict(UNSURE, f"the verdict was unreadable: {word[:80] or '(empty)'}")


_WORST = {PASS: 0, UNSURE: 1, REGRESSION: 2}


def verdicts(pairs, answer):
    """`{name: Verdict}` for every pair of `pairs`, read from the judge's `answer`. A pair with
    no line is `unsure`; one answered twice takes the worse answer; a line naming no pair is
    ignored."""
    said = {}
    for name, text in VERDICT_LINE.findall(answer or ""):
        got = read_verdict(text)
        if name not in said or _WORST[got.kind] > _WORST[said[name].kind]:
            said[name] = got
    return {
        p.name: said.get(p.name, Verdict(UNSURE, "the judge gave no verdict"))
        for p in pairs
    }


def one_sided(pair):
    """The `Verdict` of a pair only one side rendered, else `None`."""
    if pair.base and pair.head:
        return None
    side = "head" if pair.head else "base"
    return Verdict(UNSURE, f"rendered only on the {side}")


def line(name, verdict):
    """`name: pass` or `name: regression: <what>`."""
    return f"{name}: {verdict.kind}" + (f": {verdict.why}" if verdict.why else "")

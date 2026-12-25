#!/usr/bin/env python3
"""The spec's closing check: the end-to-end seam it names, and what that
seam is blind to, and the spec-level review. The text is a section for the
spec's integration PR, or for the slice of a one-slice spec, never a
ticket of its own.

On an earlier spec run the closing ticket said "write one end-to-end
test over the whole spec's acceptance criteria" and named no seam, so
the closing worker stopped and asked. The seam that existed — a headless
solver bundle — had already diverged from the live editor **inside that
same spec**: a no-ring header verified green headless and broke 4x4 and
6x6 in the real app. Naming the seam is necessary and not sufficient;
the worker needs its blind spot too, and one open of the real thing
wherever the spec put a user-visible surface the seam cannot reach.

The declaration grammar and the evidence: `references/closing-ticket.md`.
"""

import argparse
import re
import sys
from pathlib import Path

# The fence reader, imported rather than reimplemented: a fenced region is
# an example, never a declaration, and a second copy of that rule is a second
# place for the bug it fixed. `references/closing-ticket.md` shows this very
# grammar inside a fence, so a repo that pastes the doc must declare nothing
# by showing it. `visible()` rather than the bare `unfenced()`: an
# indented quotation is quoted material too, and this reader has no filter
# of its own to drop it. The import is the same coupling this skill already
# has — the readers it imports live beside it in `implement-spec`.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from frontier import HEADING, key_line, unfenced, visible
from holds import LoopError
from seat_box import origin_default

# A list item's marker: a bare `**Key**:` line also matches `key_line`, by
# its first `*`, but is no list item.
_LIST_ITEM = re.compile(r"^[ \t]*[-*+][ \t]+")
SEAM_HEADING = re.compile(
    r"^ {0,3}#{1,6}[ \t]+end-to-end seam[ \t]*:?[ \t]*$", re.IGNORECASE
)


class SeamError(Exception):
    """No seam to name. Fatal: a closing check that names none is the one
    this check exists to stop being written again."""


def _indent(line):
    return len(line) - len(line.lstrip(" \t"))


def _continuation(raw, start, reachable):
    """The lines wrapping the list item at `raw[start]`, one stripped string
    per line, and the index after the last: each line indented deeper than
    the item, up to a heading, a key line, or a line `reachable` (the indices
    outside a fence) does not hold. Under a list item, blank lines are
    skipped when the next line still continues it, so a loose item's
    indented second paragraph is part of it, as in Markdown. Under a key
    line that is no list item a blank line ends the value: what follows
    indented is a code block, not a paragraph of it. A key line always ends
    the item, deeper or not, so a declaration nested under a parent bullet
    still reads as before. Read from the raw lines, not from `visible()`,
    because a four-space continuation is what `visible()` drops as quoted
    material, and dropping it is the truncation."""
    depth = _indent(raw[start])
    loose = bool(_LIST_ITEM.match(raw[start]))
    wrapped = []
    end = start + 1
    for index in range(start + 1, len(raw)):
        line = raw[index]
        if not line.strip():
            if loose:
                continue
            break
        if (
            index not in reachable
            or _indent(line) <= depth
            or HEADING.match(line)
            or key_line(line)
        ):
            break
        wrapped.append(line.strip())
        end = index + 1
    return wrapped, end


def declaration(text):
    """`{seam, blind to}` from a document's `## End-to-end seam` section, or
    `None` when it has no such section — silence, which is not a
    declaration. A value wrapped onto continuation lines is read whole
    whole: a partial blind spot stated as the whole one is worse than
    none."""
    raw = (text or "").splitlines()
    lines = visible(raw)
    reachable = {index for index, _ in unfenced(raw)}
    for pos, (_, line) in enumerate(lines):
        if not SEAM_HEADING.match(line):
            continue
        found = {}
        skip_to = 0
        for index, rest in lines[pos + 1 :]:
            if HEADING.match(rest):
                break
            if index < skip_to:
                continue
            pair = key_line(rest)
            if pair:
                key, value = pair
                wrapped, skip_to = _continuation(raw, index, reachable)
                found[key] = " ".join([value, *wrapped]).strip()
        return found
    return None


def seam_of(root, seam=None, blind_to=None):
    """The repo's declared seam and blind spot.

    **The declaration wins.** `seam` and `blind_to` (`--seam`, `--blind-to`)
    fill only what the declaration omits, and where both are present and
    differ, this refuses and names them both, so an inferred value never
    silently replaces the repo's own. Refuses when
    either half is missing from both sources, and when either settled value
    is only emphasis markers (`- **Seam**:**` reads as the value `**`),
    which names nothing.
    """
    if not root or not Path(root).is_dir():
        # Distinct from a repo that declares nothing: a typo'd root reported
        # as a policy gap sends the reader to edit an `AGENTS.md` that was
        # never the problem.
        raise SeamError(f"{root} is not a directory")
    try:
        # Leniently decoded rather than crashed on: this generates a ticket
        # inside an unattended run, and a traceback out of `<frozen codecs>`
        # reads as a broken tool rather than as a repo with an odd byte.
        with (Path(root) / "AGENTS.md").open(errors="replace") as fh:
            found = declaration(fh.read()) or {}
    except OSError:
        found = {}
    seam = _settled("**Seam**", root, found.get("seam"), seam)
    blind_to = _settled("**Blind to**", root, found.get("blind to"), blind_to)
    if not seam:
        raise SeamError(
            f"{root} declares no `## End-to-end seam` section and no "
            "`--seam` was given: the closing check has nothing to name"
        )
    if not blind_to:
        raise SeamError(
            f"{root}: the seam is named but `**Blind to**` is not. The seam "
            "that existed on #781 had diverged from the live editor inside "
            "that same spec; a seam with no stated blind spot sends the "
            "worker at it anyway"
        )
    return seam, blind_to


def _settled(key, root, declared, given):
    """One half of the seam: the declaration where there is one, and the
    flag's value only where there is not. An emphasis-only value is refused."""
    declared = (declared or "").strip()
    given = (given or "").strip()
    if declared and given and declared != given:
        raise SeamError(
            f"{key}: {Path(root) / 'AGENTS.md'} declares "
            f"{declared!r} and the flag says {given!r}. The declaration is "
            "authoritative: a wrong one is fixed in the repo's own file"
        )
    value = declared or given
    # `key_line` reads `- **Seam**:**` as the value `**`; a value of
    # nothing but emphasis markers names nothing.
    if value and not re.sub(r"[\s*_]", "", value):
        raise SeamError(
            f"{root}: {key} reads {value!r}, which is only "
            "emphasis markers and names nothing"
        )
    return value


def seam_command(seam):
    """The command the acceptance line quotes: the one `selector_check.py`'s
    `command_of` reads off the same value (#2049), so the ticket and the
    backstop name one command. The `**Seam**` bullet is the command plus every
    paragraph after it, and quoting all of it left a line nobody could copy.

    Imported inside the function: `selector_check` imports this module at its
    top, so a module-level import here would be circular.
    """
    implement_dir = str(Path(__file__).resolve().parent.parent / "implement")
    if implement_dir not in sys.path:
        sys.path.insert(0, implement_dir)
    from seam_declaration import command_of

    command = command_of(seam)
    if command is None:
        raise SeamError(f"**Seam** reads {seam!r}, whose command is empty")
    return command


def ci_declared(root):
    """Whether the repo's `AGENTS.md` declares that its CI runs the seam on PRs
    into a spec's integration branch (`- **CI**: runs the seam on PRs into
    spec-<p>`): then the integration PR's green CI is the spec's full run and
    the closing check runs no full seam locally (#3282). Imported inside the
    function for the reason `seam_command` is."""
    implement_dir = str(Path(__file__).resolve().parent.parent / "implement")
    if implement_dir not in sys.path:
        sys.path.insert(0, implement_dir)
    from seam_declaration import ci_of

    return ci_of(root)[0]


def _after_it_passes(spec, one_slice):
    """What becomes of the end-to-end test once the closing check has passed.

    Without this step the file stays and runs in every later gate: three
    repos held 14, 17 and 24 spec-numbered test files, many asserting
    one-time facts or the wording of `AGENTS.md` (#1957). The rule covers
    the file this spec's closing check added; other specs' leftovers have
    their own cleanup tickets.
    """
    if one_slice:
        where = (
            "this slice's PR, before it goes up, so its review wave reads the result"
        )
    else:
        where = (
            f"`spec-{spec}`, before the spec-level review below, so "
            "that review reads the moved tests and the integration PR "
            "carries the result"
        )
    return [
        "### After it passes",
        "",
        "The end-to-end test runs once for this closing check; the file "
        "this spec added for it does not stay as a spec-numbered file. "
        "In order:",
        "",
        f"1. Run it green, then post the command and its result line as a "
        f'comment on spec #{spec}, with the "Blind to" line above. That '
        "comment is the evidence; do it before the file is removed or "
        "converted.",
        "2. Sort each check in it, and each step inside a file that mixes "
        "both kinds, with one question: **Can ordinary later work make it "
        "false?**",
        "   - No: it proves only that the spec landed (a file was moved or "
        "removed, a doc carries a sentence, a name was changed). It is "
        "removed.",
        "   - Yes: it protects behaviour. It is moved into the ordinary "
        "suite for the code it covers, under a name that says what it "
        "protects, with no spec number in the name. Run that suite and see "
        "the moved check listed and green: a file the runner does not pick "
        "up silently stops checking.",
        "3. A removed check that covered behaviour names the stronger test "
        "that already covers it, in the commit message.",
        f"4. Do all of this in {where}.",
        f"5. Confirm none is left: `git ls-files | grep -E "
        f"'spec[-_]?{spec}([^0-9]|$)'` prints no test file of this spec.",
        "",
    ]


def body(
    root,
    spec,
    surfaces=None,
    seam=None,
    blind_to=None,
    *,
    default,
    one_slice=False,
    keep_spec_open=False,
):
    """The closing check for one spec: the seam it drives, what that seam
    cannot see, and the spec-level review.

    A spec with more than one slice lands on `<default>` in one integration PR
    from `spec-<spec>`, and this is that PR's section. The review reads
    `origin/<default>...spec-<spec>`: the integration branch holds this spec's
    slices and merges of `<default>`, nothing else, so the range is the
    review's own. The merge-sha list and its cherry-pick procedure, which a
    spec landing slice by slice on a shared `main` needed (one earlier
    spec's range held ~17 unrelated commits), are gone.

    A one-slice spec has no integration branch: its slice lands on
    `<default>` with its own review wave, so `one_slice` makes a section
    for that slice's body with no spec-level review.

    `keep_spec_open`: the spec stays open once it lands, so the section
    forbids `Closes #<spec>` where it would demand one and still demands the
    slices' own lines. The run file records no such ruling; the controller
    passes the flag (`implement-spec/references/finish.md` § The closing check).
    """
    if surfaces is None:
        # Not defaulted to none: the failure this check exists to stop
        # was a user-visible surface nobody asked about. An empty list says
        # the seam reaches everything.
        raise SeamError(
            "the closing check must answer whether the spec has a "
            "user-visible surface the seam cannot reach — pass the surfaces, "
            "or an empty list to say there are none"
        )
    seam, blind_to = seam_of(root, seam, blind_to)
    in_ci = ci_declared(root)
    surfaces = [s.strip() for s in surfaces if s and s.strip()]
    branch = f"spec-{spec}"
    # The slices merged into origin/spec-<n> on GitHub; the spec run's own
    # spec-<n> takes them in first, or the review reads none of them.
    merge_in = (
        f"git fetch origin && git merge --ff-only origin/{branch} "
        f"&& git merge --no-edit origin/{default} && git push origin "
        f"{branch}"
    )

    keep_open = (
        f"The spec stays open after it lands, so there is no "
        f"`Closes #{spec}` line in the PR body or any commit."
    )
    if one_slice:
        closing = (
            keep_open + " The slice's own `Closes` line stays."
            if keep_spec_open
            else f"Add a bare `Closes #{spec}` line to the PR body and to "
            "the last commit: the spec closes when this slice merges."
        )
        lines = [
            "## Closing check",
            "",
            f"This is the only slice of spec #{spec}: its PR also carries "
            "one end-to-end test at this repo's seam, and its own review "
            f"wave is the spec's review. {closing}",
            "",
        ]
    else:
        closing = (
            f"{keep_open}"
            if keep_spec_open
            else f"It also carries a bare `Closes #{spec}`."
        )
        lines = [
            "## Closing check",
            "",
            f"The closing check of spec #{spec}, run on its integration "
            f"PR: base `{default}`, head `{branch}`, opened once every "
            f"slice has landed on `{branch}`. Its body carries a bare "
            f"`Closes #<slice>` line for every slice of the spec. "
            f"{closing}",
            "",
        ]
    lines += [
        "### The seam",
        "",
        f"- **Seam**: {seam}",
        f"- **Blind to**: {blind_to}",
        "",
    ]
    if surfaces:
        lines += ["The spec touches a user-visible surface this seam cannot reach:", ""]
        lines += [f"- {s}" for s in surfaces]
        lines.append("")
    lines += _after_it_passes(spec, one_slice)
    if not one_slice:
        lines += [
            (
                f"The end-to-end check is the new end-to-end test run on "
                f"`{branch}` merged with current `origin/{default}`; this "
                "repo's CI runs the full seam on the integration PR, so the "
                "full seam is not run locally."
                if in_ci
                else f"The end-to-end check is that seam run on `{branch}` "
                f"merged with current `origin/{default}`."
            ),
            "",
            "### The spec-level review",
            "",
            f"In the workspace on `{branch}`, take in the slices landed on "
            f"`origin/{branch}`, then merge `origin/{default}` in, and do "
            "both again before the integration PR goes up — a merge, never a "
            "rebase, which would rewrite the shas the dispositions name:",
            "",
            "```",
            merge_in,
            "```",
            "",
            f"Then one wave over `origin/{default}...{branch}` from a "
            f"workspace on `{branch}`: `/multi-axis-code-review "
            f"origin/{default}`'s three axes. The ticket text they judge against is "
            f"spec #{spec} and every slice, bodies and comments. The findings "
            f"sidecars, `dispositions-{spec}.jsonl` and the review-ledger "
            f"rows are keyed on #{spec}. One fix worker disposes of every "
            "finding (steps 2–3 of `implement/references/review.md` § Review) and runs "
            "what `python3 ~/.agents/skills/implement/selector_check.py "
            f"command --root .` prints on `{branch}` with `origin/{default}` "
            "merged in again, the repo's per-change command; "
            + (
                "the integration PR's green CI is the spec's full seam run, "
                "so no full seam runs locally. "
                if in_ci
                else "the closing check's end-to-end run is the one full run "
                "besides the nightly backstop. "
            )
            +
            f"`fix-check.sh {spec} origin/{branch}` then exits 0.",
            "",
        ]
    lines += [
        "### Acceptance criteria",
        "",
        "- [ ] One end-to-end test drives the whole spec's acceptance "
        "criteria at the seam above, and "
        + (
            "it runs green on its own, with the per-change command, before "
            "the file goes; the full seam is CI's on the integration PR"
            if in_ci
            else f"`{seam_command(seam)}` runs it green before the file goes"
        ),
        "- [ ] What the seam is blind to is stated in the test's own "
        "comment and repeated in the evidence comment on the spec, so "
        "the next reader knows what a green run does not cover",
    ]
    if not one_slice:
        lines.append(
            f"- [ ] The spec-level review run over "
            f"`origin/{default}...{branch}`, every finding disposed "
            f"of, and `fix-check.sh {spec} origin/{branch}` exits 0"
        )
    lines.append(
        "- [ ] The passing run is recorded on the spec, and this "
        "spec's closing test is not left as a spec-numbered test "
        "file"
    )
    for surface in surfaces:
        lines.append(
            f"- [ ] One open of the real thing: {surface} — checked "
            "in the shipping surface, not in the seam"
        )
    return "\n".join(lines) + "\n"


def default_branch(root):
    """`<default>` off the repo's `origin/HEAD` by
    `seat_box.origin_default`, the run's own reader, or None when git cannot
    say."""
    try:
        ref = origin_default(root)
    except LoopError:
        return None
    return ref[len("origin/") :] if ref.startswith("origin/") else None


def main(argv):
    parser = argparse.ArgumentParser(
        prog="closing_ticket.py",
        description="The closing check section of a spec's integration PR, "
        "or of the slice of a one-slice spec.",
    )
    parser.add_argument(
        "root", help="the repo root whose AGENTS.md declares the end-to-end seam"
    )
    parser.add_argument("spec", type=int, help="the spec's issue number")
    parser.add_argument(
        "--one-slice",
        action="store_true",
        help="the spec has one slice and no integration "
        "branch: a section for that slice's body",
    )
    parser.add_argument(
        "--default",
        help="the default branch; read off the root's origin/HEAD when omitted",
    )
    surfaces = parser.add_mutually_exclusive_group(required=True)
    surfaces.add_argument(
        "--surface",
        action="append",
        default=[],
        help="a user-visible surface the seam cannot reach; repeatable",
    )
    surfaces.add_argument(
        "--no-surface",
        action="store_true",
        help="the seam reaches every surface this spec touches",
    )
    parser.add_argument(
        "--keep-spec-open",
        action="store_true",
        help="the spec stays open after it lands: forbid "
        "`Closes #<spec>` instead of demanding it",
    )
    parser.add_argument("--seam", help="the seam, where the repo declares none")
    parser.add_argument("--blind-to", help="what that seam cannot see")
    args = parser.parse_args(argv[1:])

    default = args.default or default_branch(args.root)
    try:
        # A one-slice section names no range, so it needs no default branch.
        if not default and not args.one_slice:
            # Never assumed to be `main`: a section naming the wrong range
            # sends the review at the wrong diff.
            raise SeamError(
                f"{args.root} has no readable origin/HEAD: pass --default <branch>"
            )
        print(
            body(
                args.root,
                args.spec,
                args.surface,
                args.seam,
                args.blind_to,
                default=default,
                one_slice=args.one_slice,
                keep_spec_open=args.keep_spec_open,
            ),
            end="",
        )
    except SeamError as exc:
        print(f"closing_ticket.py: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

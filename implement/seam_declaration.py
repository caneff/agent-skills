"""What a repo's `## End-to-end seam` section declares: the per-change command, the
CI line, the advisory checks and the visual check. The CLI over it is `selector_check.py`.
"""

import collections
import fnmatch
import re
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
# The seam section's reader, imported as `closing_ticket.py` imports its own
# fence reader: a second copy of the grammar is a second place for its bugs.
sys.path.insert(0, str(_HERE.parent / "implement-spec"))
from closing_ticket import declaration

sys.path.insert(0, str(_HERE.parent / "common"))
import shellcmd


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


def section_keys(root, rev=None):
    """`(keys, None)`: the seam section's declared keys; or `(None, why)`."""
    text, why = agents_text(root, rev)
    if why:
        return None, why
    found = declaration(text)
    if found is None:
        return None, "AGENTS.md has no `## End-to-end seam` section"
    return found, None


def per_change(root, rev=None, base=None):
    """`(command, None)`: the repo's per-change command, the `Narrowed` one
    else the `Seam`; or `(None, why)` naming what the section lacks."""
    found, why = section_keys(root, rev)
    if why:
        return None, why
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


def slice_scope(root, rev=None, base=None):
    """`(command, None)`: the `Slice` command the seam section declares
    (#2601), with `base` put after its `--changed`; `(None, None)` when it
    declares none; `(None, why)` when the section cannot be read or the line
    names no command, never "no slice scope" (class 1)."""
    found, why = section_keys(root, rev)
    if why or "slice" not in found:
        return None, why
    if len(re.findall(r"`[^`]+`", found["slice"])) > 1:
        return None, (
            "the `Slice` line holds several backtick spans: join the scope "
            "into one command (`a && b`), since only one would run"
        )
    command = command_of(found["slice"])
    if not command:
        return None, "the `Slice` line names no command"
    return against(command, base), None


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


def advisory_in(text):
    """`(names, None)`: the check names the seam section's `Advisory checks` line
    declares (#2888), `()` with no such line or no section; or `((), why)` for a
    line that names none."""
    found = declaration(text) or {}
    if "advisory checks" not in found:
        return (), None
    names = leading_spans(found["advisory checks"])
    if not names:
        return (), "the `Advisory checks` line names no check in backticks"
    return names, None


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

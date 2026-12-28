import collections
import fnmatch
import re
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE.parent / "implement-spec"))
# `visible()`, not bare `unfenced()`: an indented quotation is quoted material
# too, and this reader has no filter of its own.
from frontier import HEADING, key_line, unfenced, visible

sys.path.insert(0, str(_HERE.parent / "common"))
import shellcmd

# A list item's marker: a bare `**Key**:` line also matches `key_line`, by
# its first `*`, but is no list item.
_LIST_ITEM = re.compile(r"^[ \t]*[-*+][ \t]+")
SEAM_HEADING = re.compile(
    r"^ {0,3}#{1,6}[ \t]+end-to-end seam[ \t]*:?[ \t]*$", re.IGNORECASE
)


def _indent(line):
    return len(line) - len(line.lstrip(" \t"))


def _continuation(raw, start, reachable):
    """The stripped lines wrapping the list item at `raw[start]`, and the index after
    the last. A blank line under a list item is skipped when the next line continues
    it; under a bare key line it ends the value. A key line always ends the item,
    deeper or not. Reads raw lines: `visible()` drops
    a four-space continuation as quoted material, truncating the value."""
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
    """`{seam, blind to}` from a document's `## End-to-end seam` section, or `None`
    when it has none. A wrapped value is read whole: a partial blind spot
    stated as the whole one is worse than none."""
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
    """`command` with the ref after each `--changed` replaced by `base`; unchanged
    when it has no `--changed` or no `base` is given. The declared ref names the
    default branch, which on a spec's integration branch widens every later run
    by what earlier slices landed."""
    return _CHANGED_REF.sub(lambda m: m.group(1) + base, command) if base else command


def unnarrowable(command, base):
    """True when `base` was given and `command` has no `--changed <ref>` to
    point at it, so the run does not diff against `base`: a runner that takes
    its ref some other way, or a `Seam` command."""
    return bool(base) and not _CHANGED_REF.search(command)


def agents_text(root, rev=None):
    """`(text, None)`: `root/AGENTS.md`, as committed at `rev` when given; or
    `(None, why)`."""
    if rev is None:
        try:
            return (Path(root) / "AGENTS.md").read_text(), None
        except (OSError, UnicodeDecodeError) as exc:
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
    """`(command, None)`: the declared `Slice` command, with `base` put after its
    `--changed`; `(None, None)` when none is declared; `(None, why)` when the
    section cannot be read or the line names no command, never "no slice scope"
    (class 1)."""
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


# The one value a `- **CI**:` line may carry. `<p>` is literal.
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
    declares, `()` with no such line or no section; or `((), why)` for a line
    that names none."""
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
    visual check" (class 1). The grammar is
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

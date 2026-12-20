"""Every `git ls-remote` lookup names a full ref (#2963).

# all.sh: repo-wide (reads every tracked code file and command block)

`ls-remote` matches the end of a ref name, so `fix` also matches `caneff/fix`
(#2894). A pattern after the remote starts `refs/` (or is `HEAD`), written out
or assigned that way earlier in the file.

Read: tracked `*.sh`, `*.py`, `*.rs`, `*.mjs`, `*.js`, extensionless files with a
shebang, and the fenced blocks of Markdown outside `docs/`. Comment lines are
skipped, as is this file, whose cases are the bare names.
"""

import os
import re
from pathlib import Path

import pytest
from tracked_scan import seed_repo, tracked

ROOT = str(Path(__file__).resolve().parent.parent)
SELF = "tests/ls_remote_ref_test.py"
CODE = (".sh", ".py", ".rs", ".mjs", ".js")
TOKEN = re.compile(r""""(?:\\.|[^"\\])*"|'[^']*'|[^\s"']+""")
STOP = re.compile(r"^(\||&|;|\]|\)|#|\d*>|<(?![\w-]+>))")


def code_text(path, source):
    """`source` with everything that is not code blanked, line for line."""
    out, fenced = [], not path.endswith(".md")
    for line in source.split("\n"):
        fence = path.endswith(".md") and line.lstrip().startswith("```")
        if fence:
            fenced = not fenced
        comment = line.lstrip().startswith(("#", "//"))
        out.append(line if fenced and not fence and not comment else "")
    return "\n".join(out)


def elements(text):
    """The items of the list or argument list `text` continues, up to its close."""
    items, depth, current, quote = [], 0, "", ""
    for char in text:
        if quote:
            quote = "" if char == quote else quote
        elif char in "\"'":
            quote = char
        elif char in "([{":
            depth += 1
        elif char in ")]}":
            if not depth:
                break
            depth -= 1
        elif char == "," and not depth:
            items.append(current)
            current = ""
            continue
        current += char
    return [item.strip() for item in [*items, current] if item.strip()]


def command_words(rest):
    """The words of the shell command line `rest` continues."""
    found = []
    for word in TOKEN.findall(rest):
        if STOP.match(word):
            break
        if word[0] not in "\"'" and (cut := re.search(r"[;)|`]", word)):
            found.append(word[: cut.start()])
            break
        found.append(word)
    return [w for w in found if w]


def chained(rest):
    """The arguments of the `.arg(...)` and `.args([...])` calls `rest` continues."""
    args = []
    while call := re.match(r"\s*\.args?\(\s*\[?", rest):
        items = elements(rest[call.end() :])
        args += items
        inside = 1 + call.group().count("[")
        rest = rest[call.end() :]
        while inside and rest:
            inside += (rest[0] in "([{") - (rest[0] in ")]}")
            rest = rest[1:]
    return args


def is_full(pattern, before):
    """Whether `pattern` is a full ref, as written or as `before` assigned it."""
    value = re.sub(r"""^&?\s*(format!\(\s*|[rf](?=["']))?["']?""", "", pattern)
    if value.startswith(("refs/", "HEAD")):
        return True
    name = re.fullmatch(r"""&?["']?\$?\{?(\w+)\}?["']?""", pattern)
    if not name:
        return False
    assigned = re.findall(rf"\b{name[1]}\s*=(?!=)\s*(.*)", before)
    return bool(assigned) and "refs/" in assigned[-1]


def bare_lookups(path, source):
    """The line of each lookup in `source` given a pattern that is not a full ref."""
    text, found = code_text(path, source), []
    for match in re.finditer("ls-remote", text):
        start, end = match.span()
        listed = re.match(r"""["']\s*,""", text[end:])
        built = re.match(r"""["']\s*\)""", text[end:])
        if listed and text[start - 1] in "\"'":
            args = elements(text[end + listed.end() :])
        elif built and re.search(r"""\.arg\(\s*["']$""", text[:start]):
            args = chained(text[end + built.end() :])
        else:
            line_start = text.rfind("\n", 0, start) + 1
            if not re.search(r"\bgit\b", text[line_start:start], re.I):
                continue
            args = command_words(text[end:].split("\n", 1)[0])
        positional = [a for a in args if not a.strip("\"'").startswith("-")]
        before = text[:start]
        if path.endswith((".rs", ".py")):
            # A name is assigned in the function that uses it, or is its parameter.
            scopes = [m.start() for m in re.finditer(r"\b(fn|def) ", before)]
            before = before[scopes[-1] if scopes else 0 :]
        if any(not is_full(p, before) for p in positional[1:]):
            found.append(text.count("\n", 0, start) + 1)
    return found


def is_read(path, source):
    if path == SELF:
        return False
    if path.endswith(".md"):
        return not path.startswith("docs/")
    name = path.rsplit("/", 1)[-1]
    return path.endswith(CODE) or ("." not in name and source.startswith("#!"))


def offenders(root):
    """`path:line` for each bare lookup in the tracked files under `root`."""
    found = []
    for raw in tracked(root):
        path = os.fsdecode(raw)
        full = Path(root, path)
        if not full.is_file() or full.is_symlink():
            continue
        source = full.read_bytes().decode(errors="replace")
        if is_read(path, source):
            found += [f"{path}:{line}" for line in bare_lookups(path, source)]
    return found


def test_no_lookup_is_given_a_bare_branch_name():
    assert offenders(ROOT) == [], "write each as `refs/heads/<name>`"


@pytest.mark.parametrize(
    "path, source",
    [
        ("a.sh", "git ls-remote origin fix\n"),
        ("a.sh", 'out=$(git -C "$d" ls-remote --exit-code --heads origin "$b")\n'),
        ("a.rs", 'let args = ["ls-remote", "--heads", "origin", b];\n'),
        ("a.rs", 'git(&["ls-remote", "origin", &format!("implement-{n}")]);\n'),
        ("a.py", 'run(["git", "ls-remote", "origin",\n     branch])\n'),
        ("a.py", 'full = "fix"\nrun(["git", "ls-remote", "origin", full])\n'),
        ("s/SKILL.md", "```\ngit ls-remote origin <branch>   # pushed?\n```\n"),
        ("a.rs", 'c.arg("ls-remote")\n    .arg("origin")\n    .arg(b);\n'),
        ("a.rs", 'c.arg("ls-remote").args(["origin", b]);\n'),
        ("a.sh", '"$GIT" ls-remote origin fix\n'),
        (
            "a.py",
            'def a():\n    b = "refs/x"\ndef c(b):\n    git(["ls-remote", "o", b])\n',
        ),
    ],
)
def test_a_bare_name_is_reported(path, source):
    assert len(bare_lookups(path, source)) == 1


@pytest.mark.parametrize(
    "path, source",
    [
        ("a.sh", 'git ls-remote origin "refs/heads/$b" | cut -f1\n'),
        ("a.sh", 'url=$(git -C "$d" ls-remote --get-url "$word" 2>/dev/null) || :\n'),
        ("a.sh", "git ls-remote origin HEAD; echo fix\n"),
        ("a.sh", 'ref=refs/heads/$b\ngit ls-remote origin "$ref"\n'),
        ("a.sh", '# git ls-remote origin fix\n[ "$a" = ls-remote ] && exit 1\n'),
        (
            "a.rs",
            'let full = format!("refs/heads/{b}");\nlet a = ["ls-remote", "origin", &full];\n',
        ),
        ("a.rs", 'git(&["ls-remote", "origin", &format!("refs/heads/{b}")]);\n'),
        ("a.rs", 'for (sub, env) in [("ls-remote", "A_TIMEOUT")] {}\n'),
        ("s/SKILL.md", "`git ls-remote origin fix` also matches.\n"),
        ("a.rs", 'c.arg("ls-remote").arg("origin").arg("refs/heads/x");\n'),
    ],
)
def test_a_full_ref_or_no_pattern_passes(path, source):
    assert bare_lookups(path, source) == []


def test_which_files_are_read(tmp_path):
    bare = "git ls-remote origin fix\n"
    block = f"```\n{bare}```\n"
    root = seed_repo(
        tmp_path,
        {
            "a/run.sh": bare,
            "bin/tool": "#!/bin/sh\n" + bare,
            "s/SKILL.md": block,
            "docs/research/r.md": block,
            "notes.txt": bare,
        },
    )
    assert offenders(root) == ["a/run.sh:1", "bin/tool:2", "s/SKILL.md:2"]

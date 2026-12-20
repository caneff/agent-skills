#!/usr/bin/env python3
"""Shared plumbing for the audit family's Python parsers.

Owns the excluded-directory set, a repo-relative source-file walk that prunes
before descending, the CLI entry (parse a captured tool output), and the
six-key findings-schema row. Each audit's `audit.py` keeps only its own parse
function and imports this module via a short path hook (see
`dead-code/audit.py` for the pattern).
"""

import contextlib
import json
import os
import re
import signal
import subprocess
import sys
from pathlib import Path

_HERE = Path(__file__).absolute().parent
sys.path.insert(0, str(_HERE / ".." / ".." / "common"))
sys.path.insert(0, str(_HERE / ".."))
import shellcmd

# The one definition of the excluded-directory set. `write_json_mirror`
# below regenerates the JSON copy `test-audit/audit.mjs` reads.
EXCLUDED_DIRS = frozenset(
    {
        "node_modules",
        "dist",
        "build",
        ".venv",
        "venv",
        "vendor",
        "worktrees",
        "mutants",
        ".git",
    }
)


JS_SUFFIXES = (".mjs", ".js")

# A file beside an audit's report naming a part of it that did not run. The
# sweep copies it into the manifest and the index line, so the audit never
# reads as clean (#2987).
GAP_FILE = "gap.txt"


def read_gap(report_dir):
    """The stated gap of the report in `report_dir`, or None when it has none.
    An empty file is still a gap, never a clean report."""
    path = Path(report_dir, GAP_FILE)
    if not path.is_file():
        return None
    return (
        path.read_text(encoding="utf-8").strip()
        or f"a part did not run ({GAP_FILE} is empty)"
    )


# The dot-dirs an untracked-folder walk keeps: the ones known to hold executed
# code (CI scripts and workflows, agent and git hooks). Every other dot-dir
# (`.cache`, `.idea`, ...) is treated as tool state and pruned (#2162). Add a
# name here when a repo keeps source under another one.
KEPT_DOT_DIRS = frozenset({".github", ".claude", ".husky", ".circleci", ".gitlab"})


def walk_source(root, suffix=".py", skip=None):
    """Sorted repo-relative `suffix` paths (a string or a tuple of them)
    under `root`, pruning `EXCLUDED_DIRS` and dot-dirs other than
    `KEPT_DOT_DIRS` before descending into them. Only paths that resolve
    to a regular file: a dangling symlink is dropped, a live link to a file
    is kept.

    `skip`, when given, is a callable taking a `/`-joined relative path and
    returning True to drop it from the result — an additional per-file
    filter on top of the directory pruning above (e.g. `is_test_or_fixture`
    below, for a caller that wants only "real" source modules)."""
    paths = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [
            d
            for d in dirnames
            if d not in EXCLUDED_DIRS and (d in KEPT_DOT_DIRS or not d.startswith("."))
        ]
        for filename in filenames:
            path = Path(dirpath, filename)
            if filename.endswith(suffix) and path.is_file():
                rel = os.path.relpath(path, root).replace(os.sep, "/")
                if skip is None or not skip(rel):
                    paths.append(rel)
    return sorted(paths)


# Source suffixes per language: what an audit's `languages` list (audits_data)
# names, and what `not_applicable` reports when a repo has none of them.
LANGUAGES = {
    "Python": (".py",),
    "JavaScript": (".js", ".mjs", ".cjs", ".jsx"),
    "TypeScript": (".ts", ".tsx", ".mts", ".cts"),
    "Rust": (".rs",),
    "Go": (".go",),
    "Java": (".java",),
    "Ruby": (".rb",),
    "Shell": (".sh", ".bash", ".bats"),
}

# A shell shebang (`#!/bin/sh`, `#!/usr/bin/env bash`, dash, ksh): an
# extensionless script is shell by its first line.
SHELL_SHEBANG = re.compile(
    rb"#!\s*(?:/\S*/env\s+(?:-S\s+)?|/\S*/)(?:ba|da|k)?sh(?:\s|$)"
)


def is_shell_script(path):
    """True when `path` is a regular file whose first line is a shell shebang.
    Anything else that is not a readable regular file (a submodule's
    directory, a tracked file missing from the tree, a broken link) is False;
    a regular file that cannot be read raises `OSError`."""
    try:
        is_file = Path(path).is_file()
    except OSError:  # os.path.isfile answered False on EACCES; Path raises
        return False
    if not is_file:
        return False
    with Path(path).open("rb") as f:
        return bool(SHELL_SHEBANG.match(f.readline(200)))


# The skills repo root, where the lockfiles pin the tools the audits run:
# `package-lock.json` the JavaScript ones (`npm ci` there installs them) and
# `uv.lock` the Python ones (`uv sync` there). Each tool is installed once and
# run from there; an audit never fetches one (#2214).
SKILLS_ROOT = os.path.normpath(_HERE / ".." / "..")

# Where each lockfile installs its tools, and the command that installs them.
_NODE_BIN = ("node_modules", ".bin")
_PYTHON_BIN = (".venv", "bin")
_INSTALL = {_NODE_BIN: "npm ci", _PYTHON_BIN: "uv sync"}


def _tool(folder, name, env_var):
    return os.environ.get(env_var) or str(Path(SKILLS_ROOT, *folder, name))


def node_tool(name, env_var):
    """The path of the pinned JavaScript tool `name`: `$env_var` when set,
    else the one the skills repo's lockfile installs under `node_modules/.bin`."""
    return _tool(_NODE_BIN, name, env_var)


def python_tool(name, env_var):
    """The path of the pinned Python tool `name`: `$env_var` when set, else
    the one the skills repo's lockfile installs under `.venv/bin`."""
    return _tool(_PYTHON_BIN, name, env_var)


def kill_tree(pid):
    """SIGKILL `pid` and every descendant of it. A group kill is not enough:
    cosmic-ray starts each test run in its own session."""
    try:
        os.kill(pid, signal.SIGSTOP)  # so it starts nothing while we walk
    except ProcessLookupError:
        return
    for listing in Path(f"/proc/{pid}/task").glob("*/children"):
        try:
            children = listing.read_text().split()
        except OSError:  # the thread ended
            continue
        for child in children:
            kill_tree(int(child))
    with contextlib.suppress(ProcessLookupError):
        os.kill(pid, signal.SIGKILL)


def tool_failure(path, cause):
    """Why the tool at `path` did not start, `cause` being the OS error: a
    lockfile's own tool that is absent is "not installed" with the command that
    installs it; any other path (an override, a broken binary) is named with
    the OS error, since installing would not fix it."""
    name = Path(path).name
    for folder, install in _INSTALL.items():
        if path == str(Path(SKILLS_ROOT, *folder, name)) and not Path(path).exists():
            return (
                f"{name} is not installed at {path}; run `{install}` in {SKILLS_ROOT}"
            )
    return f"{name} at {path} could not start: {cause}"


def run_tool(path, args, cwd, error, stdin=None):
    """Run the pinned tool at `path` with `args` in `cwd`, `stdin` as its
    input when given, and return the completed process. A tool that cannot
    start raises `error` with `tool_failure`'s cause. Nothing is downloaded
    here."""
    try:
        return subprocess.run(
            [path, *args],
            cwd=cwd,
            input=stdin,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        raise error(tool_failure(path, exc)) from None


def require_report(name, done, error):
    """The stdout of `done`, a linter's run: exit 0 (clean) or 1 (findings)
    carries a report, any other exit raises `error` naming it."""
    if done.returncode not in (0, 1):
        raise error(
            f"{name} exited {done.returncode}: {(done.stderr or done.stdout).strip()[:500]}"
        )
    return done.stdout


def js_comment_start(line):
    """The index where `line`'s `//` or `/*` comment starts, outside any
    string or template literal, else None."""
    quote = None
    i = 0
    while i < len(line):
        c = line[i]
        if quote:
            if c == "\\":
                i += 1
            elif c == quote:
                quote = None
        elif c in "'\"`":
            quote = c
        elif line.startswith(("//", "/*"), i):
            return i
        i += 1
    return None


def _kept(rel):
    """True when no directory of `rel` is in `EXCLUDED_DIRS`. A dot-dir is not
    pruned: git tracking it is the evidence it holds source (#2162)."""
    return not any(d in EXCLUDED_DIRS for d in rel.split("/")[:-1])


def tracked_source(root):
    """Sorted `root`-relative paths of the files git tracks under `root`,
    minus excluded dirs. An untracked file is no evidence of what a
    repo is written in: a stray `.py`, or the `.js` assets of an `--out`
    folder inside the repo, must not change the answer (#1751).

    `root` outside any git work tree has no tracked files to go by, so it is
    walked as a folder (`walk_source`). Any other git failure raises,
    naming git's own message."""
    try:
        out = shellcmd.git(["-C", root, "ls-files", "-z"]).stdout
    except shellcmd.CmdError as exc:
        if "not a git repository" in str(exc):
            return walk_source(root, ("",))
        raise RuntimeError(f"git ls-files in {root} failed: {exc}") from None
    return sorted(rel for rel in out.split("\0") if rel and _kept(rel))


def not_applicable(root, languages=("Python",)):
    """The language an audit names when `root` holds no source in any of
    `languages` but does hold another recognised language's, else None.
    Decided from `tracked_source`: each file's suffix, and for a file with
    no known suffix a shell shebang (`is_shell_script`).

    An audit that reads only `languages` finds nothing on such a repo, and
    "nothing found" reads as a clean pass (defect class 1). None also covers
    a repo with no recognised source at all: with no language to name, the
    audit runs as before rather than being waved off. An empty `languages`
    is an audit that reads any language: never not applicable."""
    if not languages:
        return None
    files = tracked_source(root)
    known = tuple(s for suffixes in LANGUAGES.values() for s in suffixes)
    scripts = [
        f for f in files if not f.endswith(known) and is_shell_script(Path(root, f))
    ]
    counts = {
        lang: sum(f.endswith(suffixes) for f in files)
        for lang, suffixes in LANGUAGES.items()
    }
    counts["Shell"] += len(scripts)
    if any(counts[lang] for lang in languages):
        return None
    language, count = max(
        ((l, c) for l, c in counts.items() if l not in languages),
        key=lambda kv: kv[1],
        default=(None, 0),
    )
    return language if count else None


def repo_not_applicable(repo, allowed):
    """Why an audit planned only for the repos named in `allowed` does not apply
    to `repo`, else None. The name is the `name` of the origin's `owner/name`;
    a repo with no github.com origin has no name to match, so it is not
    applicable either, never planned on a guess (#2082). A git that cannot read
    the origin at all (no origin, not a checkout) says so, never "no github
    origin", which names a cause nobody checked."""
    try:
        slug = shellcmd.origin_slug(repo)
    except shellcmd.CmdError as e:
        return f"git could not read {repo}'s origin ({e}); planned on {', '.join(allowed)} only"
    name = slug.split("/")[-1] if slug else None
    if name in allowed:
        return None
    return f"repo {name or '(no github origin)'} is not one of {', '.join(allowed)}"


def repo_applicable_cli(audit, repo):
    """The `auditlib.py --repo-applicable <audit> <repo>` answer, step 1 of an
    audit that lists `repos` in `audits_data.py`: print `applicable` and return
    0, or print `not applicable: <why>` and return 3. An audit with no `repos`
    list is an error (return 1), never `applicable`. `audits_data` is imported
    here, not at module level: audit fixtures copy this file alone, and only
    this command needs the audit set."""
    from audits_data import AUDIT_REPOS

    if audit not in AUDIT_REPOS:
        print(f"{audit} lists no repos in audits_data.py", file=sys.stderr)
        return 1
    why = repo_not_applicable(repo, AUDIT_REPOS[audit])
    print(f"not applicable: {why}" if why else "applicable")
    return 3 if why else 0


def applicable_cli(root, languages=("Python",)):
    """The `auditlib.py --applicable <repo> [--languages A,B]` answer, the one
    step 0 of every language-limited audit (all-audits/SKILL.md § Not
    applicable): print `applicable` and return 0, or print
    `not applicable: <language>` and return 3. `languages` defaults to Python."""
    language = not_applicable(root, languages)
    print(f"not applicable: {language}" if language else "applicable")
    return 3 if language else 0


def is_test_or_fixture(path):
    """True when `path` (a `/`-joined relative path) is not a worthy,
    testable source module: a test file itself (`test_*.py`, `*_test.py`,
    `*.test.mjs`/`*.test.js`), `conftest*`, `__init__.py`, not a `.py`,
    `.mjs` or `.js` file, or under an excluded or `fixtures/` directory.

    The one home for the skip rule mutation-audit's `sibling_tests` used to
    carry by hand — pass it as `walk_source`'s `skip=` to get only "real"
    source modules, or call it directly the way `sibling_tests` does."""
    parts = path.split("/")
    dirs, name = parts[:-1], parts[-1]
    if EXCLUDED_DIRS & set(dirs):
        return True
    if "fixtures" in dirs or "conftest" in name:
        return True
    if (
        name == "__init__.py"
        or name.startswith("test_")
        or name.endswith("_test.py")
        or ".test." in name
    ):
        return True
    return not name.endswith((".py", *JS_SUFFIXES))


def finding(bucket, file, line, category, summary, failure="", **extra):
    """The six required findings-schema keys, plus an optional `extra` blob.

    `failure` defaults to "" — pass-one parsers name what the tool found, not
    the concrete failure a reader would hit; that's the judgment pass's job.
    """
    row = {
        "bucket": bucket,
        "file": file,
        "line": line,
        "category": category,
        "summary": summary,
        "failure": failure,
    }
    if extra:
        row["extra"] = extra
    return row


def run_cli(argv, parse, nargs=1, usage=None):
    """The CLI entry every parser's `main()` delegates to.

    Reads `nargs` file arguments (or stdin when `nargs == 1` and none is
    given), calls `parse(*contents)`, and prints one JSON line per row.
    """
    if nargs == 1:
        text = (
            sys.stdin.read()
            if len(argv) < 2
            else Path(argv[1]).read_text(encoding="utf-8")
        )
        args = (text,)
    else:
        if len(argv) < 1 + nargs:
            print(usage or f"usage: audit.py <{nargs} args>", file=sys.stderr)
            sys.exit(1)
        args = tuple(Path(a).read_text(encoding="utf-8") for a in argv[1 : 1 + nargs])
    for row in parse(*args):
        print(json.dumps(row))


def write_json_mirror(path):
    """Write `EXCLUDED_DIRS` as a sorted JSON array — the mirror the
    `test-audit/audit.mjs` JS twin reads instead of keeping its own copy."""
    with Path(path).open("w", encoding="utf-8") as f:
        json.dump(sorted(EXCLUDED_DIRS), f, indent=2)
        f.write("\n")


def main(argv):
    if argv[1:2] == ["--write-json-mirror"]:
        write_json_mirror(argv[2])
        return
    if argv[1:2] == ["--applicable"] and len(argv) == 3:
        sys.exit(applicable_cli(argv[2]))
    if argv[1:2] == ["--applicable"] and len(argv) == 5 and argv[3] == "--languages":
        sys.exit(applicable_cli(argv[2], tuple(argv[4].split(","))))
    if argv[1:2] == ["--repo-applicable"] and len(argv) == 4:
        sys.exit(repo_applicable_cli(argv[2], argv[3]))
    print(
        "usage: auditlib.py --write-json-mirror <path> | --applicable <repo> [--languages A,B]"
        " | --repo-applicable <audit> <repo>",
        file=sys.stderr,
    )
    sys.exit(1)


if __name__ == "__main__":
    main(sys.argv)

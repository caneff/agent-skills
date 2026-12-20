"""What the pinned-tool seam gates share (`tests/check-ruff.py`,
`tests/check-shellcheck.py`): the files a run checks, narrowed to a diff, and
the tool binary the project's lockfile pins. `error-handling/shell_audit.py`
also reads the pinned shellcheck through `pinned`, and turns its exit into
its own failed-audit error. `tests/check-errexit-tail.py` and
`tests/check-poll-fallthrough.py` share the shfmt tree helpers, as do the
`*_test.py` checks that read shell commands.

Every refusal exits through `sys.exit` with the gate's own prefix and the
cause it found. A check that did not run is never a pass (defect class 1)."""

import json
import re
import subprocess
import sys
from pathlib import Path

SHEBANG_E = re.compile(r"#!.*\s-[a-zA-Z]*e")
SHEBANG = re.compile(rb"#!\s*(?:/\S*/env\s+(?:-S\s+)?|/\S*/)(?:ba|da|k)?sh(?:\s|$)")


def is_shell(prefix, path):
    """A `*.sh`, or a file whose first line is a `sh`, `bash`, `dash` or `ksh`
    shebang. A file that cannot be opened to read it exits, named."""
    if path.endswith(".sh"):
        return True
    try:
        with Path(path).open("rb") as f:
            first = f.readline(200)
    except OSError as e:
        sys.exit(f"{prefix}: cannot read {path} to tell whether it is shell: {e}")
    return bool(SHEBANG.match(first))


def changed_paths(prefix, base):
    """The paths the diff `<base>...HEAD` touches."""
    r = subprocess.run(
        ["git", "diff", "--name-only", "-z", "--no-renames", f"{base}...HEAD"],
        capture_output=True,
        text=True,
    )
    if r.returncode != 0:
        sys.exit(f"{prefix}: cannot diff {base}...HEAD: {r.stderr.strip()}")
    return [p for p in r.stdout.split("\0") if p]


def scope(prefix, tracked, base, widening, kind, keep):
    """The files to check: those of `tracked` that `keep` accepts. With `base`
    set, only those the diff touches, unless it touches a path in `widening`.
    An empty list means a narrowed run had nothing to check, and says so; git
    tracking no such file at all exits."""
    files = list(tracked)
    if base:
        changed = changed_paths(prefix, base)
        widened = sorted(set(changed) & set(widening))
        if widened:
            print(f"{prefix}: {', '.join(widened)} changed: checking the whole repo")
        else:
            touched = set(changed)
            files = [p for p in files if p in touched]
            files = [p for p in files if keep(p)]
            if not files:
                print(
                    f"{prefix}: no tracked {kind} file changed since {base}: "
                    "nothing to check"
                )
            return files
    files = [p for p in files if keep(p)]
    if not files:
        sys.exit(f"{prefix}: git tracks no {kind} file here, so nothing was checked")
    return files


def pinned(prefix, tool, project):
    """The `tool` binary the project's lockfile installs: in the scripts
    directory of the project's own locked environment, never one on PATH
    (`uv run <tool>` falls back to PATH when the project has none)."""
    try:
        r = subprocess.run(
            [
                "uv",
                "run",
                "--locked",
                "--project",
                project,
                "python",
                "-c",
                "import sysconfig; print(sysconfig.get_path('scripts'))",
            ],
            capture_output=True,
            text=True,
        )
    except FileNotFoundError:
        sys.exit(f"{prefix}: uv is not on PATH, so {tool} did not run")
    if r.returncode != 0:
        sys.exit(
            f"{prefix}: {tool} did not run: {project}'s locked environment "
            f"failed:\n{(r.stdout + r.stderr).strip()}"
        )
    binary = Path(r.stdout.strip()) / tool
    if not binary.is_file():
        sys.exit(
            f"{prefix}: {tool} did not run: {project}'s locked environment "
            f"has no {tool}"
        )
    return str(binary)


def nodes(node):
    """Every dict in shfmt's JSON tree."""
    if isinstance(node, dict):
        yield node
        for child in node.values():
            yield from nodes(child)
    elif isinstance(node, list):
        for child in node:
            yield from nodes(child)


def words(call):
    """A command's words that are plain literals, others as ""."""
    return [
        parts[0].get("Value", "") if len(parts) == 1 else ""
        for parts in (arg.get("Parts", []) for arg in call.get("Args", []))
    ]


def parse(prefix, shfmt, path):
    """(tree, text) of the shell file `path`; one shfmt cannot parse exits."""
    data = Path(path).read_bytes()
    r = subprocess.run(
        [shfmt, "-ln", "bash", "--to-json"], input=data, capture_output=True
    )
    if r.returncode != 0:
        sys.exit(
            f"{prefix}: shfmt cannot parse {path}, so it was not checked: "
            f"{r.stderr.decode(errors='replace').strip()}"
        )
    return json.loads(r.stdout), data.decode(errors="replace")


def sets_errexit(tree, text):
    if SHEBANG_E.match(text.partition("\n")[0]):
        return True
    for node in nodes(tree):
        if node.get("Type") != "CallExpr":
            continue
        argv = words(node)
        if argv[:1] != ["set"]:
            continue
        for i, arg in enumerate(argv[1:], 1):
            if not arg.startswith("-") or arg.startswith("--"):
                continue
            if "e" in arg or (arg.endswith("o") and argv[i + 1 : i + 2] == ["errexit"]):
                return True
    return False


def parse_source(prefix, project, folder, source):
    """(tree, text) of the shell `source`, written under `folder`."""
    path = Path(folder, "a.sh")
    path.write_text(source)
    return parse(prefix, pinned(prefix, "shfmt", str(project)), path)

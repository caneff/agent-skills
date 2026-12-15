#!/usr/bin/env python3
"""Pass one of test-audit: mechanical grep for the syntactically detectable smells.

Scans pytest-style test files and emits `file:line: <smell>` candidates for the
judgment pass (SKILL.md) to sort into Cut/Rewrite/Keep. This script never
classifies — it only surfaces candidates.

Ten detectors, nine small AST checks and one shell-source check:
  1. assertion-free   — no assert / pytest.raises / self.assert*, or only a
                         trivial `assert True` / `assert x is not None`.
  2. tautology         — `assert x == x` (same expression both sides).
  3. mock-the-world     — many Mock/MagicMock/patch constructs, few real calls.
  4. interaction-only   — the only checks are `assert_called*` / `.called`.
  5. empty/skipped      — `pass`-body test, or `@skip` with no reason.
  6. prose-assertion    — a test whose only assertions are that a prose file
                         (Markdown, a SKILL.md) contains or lacks a string.
                         Python tests are judged per function, `*.test.sh`
                         per file. A test that runs any code is never flagged
                         here: what it reads is the judgment pass's business.
  7. dead assertion   — a statement after the first call inside a
                         `with pytest.raises(...)` block: it never runs.
  8. lost test         — a second `def test_x` at one module or class scope
                         replaces the first; a `Test*` class that defines
                         `__init__` is never collected.
  9. broad exception   — `pytest.raises(Exception)` / `BaseException` with no
                         `match=`: it passes on the wrong error.
 10. non-strict xfail  — `@pytest.mark.xfail` without `strict=True`, when the
                         nearest pytest config does not set `xfail_strict`.

Wherever a detector keys off the `assert` name prefix, leading underscores are
stripped first: `_assert_*` is the private-helper spelling of a delegated
assertion (#678).

ponytail: pytest-only. Framework detection is filename convention
(`test_*.py`/`*_test.py`) plus excluding unittest.TestCase methods (a
different framework: different assertion API, different discovery) — not a
general classifier. jest, go test, and other non-Python runners are
out-of-scope follow-ups per the parent spec (#275).
"""

import ast
import configparser
import os
import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / ".." / "all-audits" / "harness"))
import auditlib
from audit_prose import (
    is_prose_assertion,
    is_shell_prose_test,
    prose_helpers,
    prose_names,
)
from audit_smells import (
    DETECTORS,
    LOST_DUPLICATE,
    PRIVATE_SMELL,
    is_nonstrict_xfail,
    is_unittest_testcase,
    lost_tests,
    private_imports,
    walk_test_functions,
)

# pytest 9 renamed `xfail_strict` to `strict_xfail` and keeps the old name as an
# alias; the umbrella `strict` option turns the strict family on together.
XFAIL_STRICT_KEYS = ("strict_xfail", "xfail_strict")
_TRUE_WORDS = frozenset({"1", "true", "yes", "on"})


def _truthy(value):
    return value is True or (
        isinstance(value, str) and value.strip().lower() in _TRUE_WORDS
    )


def _strictness(options):
    for key in XFAIL_STRICT_KEYS:
        if key in options:
            return _truthy(options[key])
    return _truthy(options.get("strict", False))


def _read_ini(path, section):
    parser = configparser.RawConfigParser()
    # read_file, not read: `read` skips a file it cannot open without a word,
    # which would let a parent directory's config decide in its place.
    with Path(path).open(encoding="utf-8") as f:
        parser.read_file(f)
    return dict(parser[section]) if parser.has_section(section) else None


def _pytest_options(directory):
    """The pytest options of the config file that configures pytest in
    `directory`, in pytest's own precedence order, or None when no file there
    does. A file that matches but cannot be read yields `{}`: unreadable is not
    strict, so its xfail markers are flagged rather than waved through."""
    for name in (
        "pytest.toml",
        ".pytest.toml",
        "pytest.ini",
        ".pytest.ini",
        "pyproject.toml",
        "tox.ini",
        "setup.cfg",
    ):
        path = directory / name
        if not path.is_file():
            continue
        try:
            if name.endswith(".toml"):
                with path.open("rb") as f:
                    data = tomllib.load(f)
                if name == "pyproject.toml":
                    table = data.get("tool", {}).get("pytest")
                    if table is None:
                        continue
                    options = {**table, **table.get("ini_options", {})}
                else:
                    options = data.get("pytest", {})
            elif name in ("pytest.ini", ".pytest.ini"):
                options = _read_ini(path, "pytest") or {}
            else:
                options = _read_ini(
                    path, "pytest" if name == "tox.ini" else "tool:pytest"
                )
                if options is None:
                    continue
        except (OSError, ValueError, TypeError, AttributeError, configparser.Error):
            # ValueError covers a TOML syntax error and a bad encoding; the
            # others a config that parses to the wrong shape.
            return {}
        return options
    return None


def xfail_strict_for(path):
    """Does the pytest config nearest `path` make xfail strict? Walks up from
    the file to the first config that configures pytest, stopping at a repo
    boundary (a directory holding `.git`), as pytest's rootdir search would
    settle on the project's own file. No config is not strict."""
    directory = Path(path).absolute().parent
    strict = False
    while True:
        options = _pytest_options(directory)
        if options is not None:
            strict = _strictness(options)
            break
        parent = directory.parent
        if (directory / ".git").exists() or parent == directory:
            break
        directory = parent
    return strict


PROSE_SMELL = "prose-assertion"


def _is_pytest_file(path, tree):
    base = Path(path).name
    if not (base.startswith("test_") or base.endswith("_test.py")):
        return False
    return any(True for _ in walk_test_functions(tree))


def scan_file(path):
    try:
        with Path(path).open(encoding="utf-8", errors="replace") as f:
            source = f.read()
    except OSError:
        # A file we cannot read is skipped, mirroring audit.mjs's scanFile.
        # Without this an unreadable file raised through `main` and the process
        # exited 1, which under the gate's contract means "hollow tests found".
        return []
    try:
        tree = ast.parse(source, filename=path)
    except SyntaxError:
        return []
    if not _is_pytest_file(path, tree):
        return []
    findings = []
    names = prose_names(tree)
    helpers = prose_helpers(tree, names)
    xfail_strict = xfail_strict_for(path)
    for func in walk_test_functions(tree):
        for smell, detector in DETECTORS:
            if detector(func):
                findings.append((path, func.lineno, smell))
        if is_prose_assertion(func, names, helpers):
            findings.append((path, func.lineno, PROSE_SMELL))
        if is_nonstrict_xfail(func, xfail_strict):
            findings.append((path, func.lineno, "non-strict xfail"))
    findings.extend(
        (path, cls.lineno, "non-strict xfail")
        for cls in ast.walk(tree)
        if isinstance(cls, ast.ClassDef)
        and not is_unittest_testcase(cls)
        and is_nonstrict_xfail(cls, xfail_strict)
    )
    findings.extend((path, lineno, smell) for lineno, smell in lost_tests(tree))
    findings.extend((path, lineno, PRIVATE_SMELL) for lineno in private_imports(tree))
    return findings


def scan_shell_file(path):
    try:
        with Path(path).open(encoding="utf-8", errors="replace") as f:
            source = f.read()
    except OSError:
        return []
    return [(path, 1, PROSE_SMELL)] if is_shell_prose_test(source) else []


def _join(root, rel):
    """`root/rel` as a string, spelled as `os.path.join` did: `Path` would drop
    a leading `./` from `root`, and the findings print the path verbatim."""
    return rel if not root else root + ("" if root.endswith("/") else "/") + rel


def scan_path(root):
    if Path(root).is_file():
        paths = [root]
    else:
        paths = [_join(root, rel) for rel in auditlib.walk_source(root)]
        paths += [
            _join(root, rel) for rel in auditlib.walk_source(root, suffix=".test.sh")
        ]
    findings = []
    for path in paths:
        findings.extend(
            scan_shell_file(path) if path.endswith(".test.sh") else scan_file(path)
        )
    return findings


# Gated smells, each with the label its fixtures-suppression
# count is reported under. references/gates.md "Gate mode" says why only
# these two.
GATE_SMELLS = {
    "assertion-free test": "assertion-free",
    LOST_DUPLICATE: "duplicate-name",
}

# Exit status contract: 0 clean, 1 hollow tests found, 2 unable to check. Only
# gate mode ever returns 1 -- a report never fails a build -- but 0 and 2 mean
# the same in both. A root that does not exist gets 2 and never 0 --
# a gate that reports success while it scanned nothing is a lie, and it fails
# silently and permanently once wired into a repo's build.
EXIT_UNABLE = 2


def _under_fixtures(path):
    """True when `path` lies under a `fixtures/` directory.

    A fixture is a deliberate specimen of the smell -- this skill's own
    `fixtures/test_pytest_smells.py` exists to be flagged -- so the gate
    never counts one. The report pass still sees them; only the gate skips."""
    return "fixtures" in path.replace(os.sep, "/").split("/")


def gate(root):
    """`(findings, suppressed)` -- the `GATE_SMELLS` findings that fail a build,
    and how many the fixtures exemption dropped, per `GATE_SMELLS` label.

    The count is returned, and reported by `main`, because `_under_fixtures`
    matches a `fixtures` segment at any depth: without it a repo could park
    hollow tests under any directory it named `fixtures` and never see that
    the gate had stopped looking at them."""
    gated = [f for f in scan_path(root) if f[2] in GATE_SMELLS]
    findings = [f for f in gated if not _under_fixtures(f[0])]
    suppressed = {}
    for path, _, smell in gated:
        if _under_fixtures(path):
            suppressed[GATE_SMELLS[smell]] = suppressed.get(GATE_SMELLS[smell], 0) + 1
    return findings, suppressed


# `--prose-gate` (#1959): Chris ruled out tests whose only assertions check that
# a document contains a sentence (#1414, "wording is shit tests"), and the
# ruling slid twice, so the seam enforces it. The baseline is empty (#1963);
# an entry whose test is gone or no longer flagged fails the gate as stale,
# and none is added -- write a test that runs the code the rule governs, or no
# test when the rule is prose only.
PROSE_BASELINE = set()

PROSE_GATE_ADVICE = (
    "test-audit: a test whose only assertions check that a prose file contains a string proves\n"
    "nothing about behavior (Chris's ruling, #1414). Write a test that runs the code the rule\n"
    "governs, or no test when the rule is prose only. Delete the test named above."
)


def prose_tests(path):
    """`(scanned, [(lineno, test name)])` for one test file: whether it was
    read and parsed as a test file at all, and its prose-assertion tests."""
    with Path(path).open(
        encoding="utf-8", errors="replace"
    ) as f:  # unreadable raises: the gate fails, never skips
        source = f.read()
    if path.endswith(".test.sh"):
        return True, ([(1, Path(path).name)] if is_shell_prose_test(source) else [])
    tree = ast.parse(
        source, filename=path
    )  # a file that cannot parse raises: the gate fails, never passes
    if not _is_pytest_file(path, tree):
        return False, []
    names = prose_names(tree)
    helpers = prose_helpers(tree, names)
    return True, [
        (f.lineno, f.name)
        for f in walk_test_functions(tree)
        if is_prose_assertion(f, names, helpers)
    ]


def prose_gate(root):
    """`(findings, scanned)`: `(path, lineno, name)` per prose-assertion test
    outside `fixtures/` and `PROSE_BASELINE`, and how many test files were
    read. Zero files read is the caller's failure, not a clean tree."""
    paths = [_join(root, rel) for rel in auditlib.walk_source(root)]
    paths += [_join(root, rel) for rel in auditlib.walk_source(root, suffix=".test.sh")]
    findings, scanned, flagged = [], 0, set()
    for path in paths:
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        if _under_fixtures(rel):  # specimens of the smell, some unparsable on purpose
            continue
        read, found = prose_tests(path)
        scanned += read
        flagged.update((rel, name) for _, name in found)
        findings.extend(
            (rel, lineno, name)
            for lineno, name in found
            if (rel, name) not in PROSE_BASELINE
        )
    # A baseline entry whose test is gone or is no longer a prose assertion is
    # stale, and left in it would excuse a future test of the same name.
    findings.extend(
        (rel, 1, f"{name} (stale PROSE_BASELINE entry: delete it)")
        for rel, name in sorted(PROSE_BASELINE - flagged)
    )
    return findings, scanned


def run_prose_gate(root):
    try:
        findings, scanned = prose_gate(root)
    except Exception as exc:  # a detector that crashed has not found the tree clean
        print(
            f"test-audit: the prose-assertion gate crashed ({type(exc).__name__}: {exc}); nothing was checked.",
            file=sys.stderr,
        )
        return EXIT_UNABLE
    if scanned == 0:
        print(
            f"test-audit: the prose-assertion gate read no test file under {root}; nothing was checked.",
            file=sys.stderr,
        )
        return EXIT_UNABLE
    for rel, lineno, name in findings:
        print(f"{rel}:{lineno}: {name}: prose-assertion")
    if findings:
        print(PROSE_GATE_ADVICE, file=sys.stderr)
        return 1
    print(
        f"test-audit: prose-assertion gate read {scanned} test files, none flagged.",
        file=sys.stderr,
    )
    return 0


def main(argv):
    gate_mode = argv[1:2] == ["--gate"]
    prose_mode = argv[1:2] == ["--prose-gate"]
    rest = argv[2:] if gate_mode or prose_mode else argv[1:]
    root = rest[0] if rest else "."
    # Refuse a root that does not exist before scanning it. Walking a missing
    # directory finds nothing, and "nothing" is indistinguishable from a clean
    # tree -- so a typo in a repo's wiring would make its gate permanently
    # green.
    if not root or not Path(root).exists():
        print(
            f"test-audit: no such path: {root} -- nothing was scanned.", file=sys.stderr
        )
        return EXIT_UNABLE
    # The same lie by a different errno: a root that exists but cannot be read
    # walks to zero files, which is indistinguishable from a clean tree. Only
    # the root is checked here -- an unreadable directory deeper in the tree is
    # still swallowed by `os.walk`. A directory needs X_OK as well: R_OK
    # alone lists it, but opening the files inside it still fails, so the
    # walk yields nothing.
    needed = os.R_OK | os.X_OK if Path(root).is_dir() else os.R_OK
    if not os.access(root, needed):
        print(
            f"test-audit: cannot read {root} -- nothing was scanned.", file=sys.stderr
        )
        return EXIT_UNABLE
    if prose_mode:
        return run_prose_gate(root)
    if gate_mode:
        findings, suppressed = gate(root)
        for path, lineno, smell in findings:
            print(f"{path}:{lineno}: {smell}")
        for label, count in suppressed.items():
            print(
                f"test-audit: {count} {label} finding(s) suppressed under fixtures/.",
                file=sys.stderr,
            )
        if findings:
            print(
                f"test-audit: {len(findings)} test(s) that cannot fail -- a test that cannot fail proves nothing.",
                file=sys.stderr,
            )
            return 1
        return 0
    findings = scan_path(root)
    for path, lineno, smell in findings:
        print(f"{path}:{lineno}: {smell}")
    if not findings:
        print("no mechanical smells found", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

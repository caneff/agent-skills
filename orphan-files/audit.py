#!/usr/bin/env python3
"""Pass one of orphan-files: tracked files in, findings rows out.

Builds a reference index over the files git tracks. For each script, fixture,
golden or data file, and doc, it asks who names it: by import, by path string,
by bare file name. A candidate nothing names becomes an `unreferenced-file`
row. It also finds environment variables the code reads that nothing in the
repo sets (`env-read-never-set`), and variables a config file sets that
nothing else mentions (`config-set-never-read`).

Every row is `bucket: unsure`. Whether an unnamed file is truly orphaned or is
reached by a mechanism the index cannot see (a slash command, a hook
registered in settings, a glob, a deployment's environment) is the judgment
pass's (SKILL.md). Function-level dead code is `dead-code`'s.

An index that cannot be built raises `IndexFailed`, never an empty list: a
repo whose files were not read says nothing about what is unused (defect
class 1).
"""

import json
import os
import re
import sys

sys.path.insert(
    0, os.path.join(os.path.dirname(__file__), "..", "all-audits", "harness")
)
import auditlib

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "common"))
import shellcmd


class IndexFailed(RuntimeError):
    """The reference index could not be built."""


# Directory names whose contents are fixtures, golden files or data.
FIXTURE_DIRS = frozenset(
    {
        "fixtures",
        "fixture",
        "golden",
        "goldens",
        "testdata",
        "snapshots",
        "__snapshots__",
    }
)
CODE_SUFFIXES = (".py", ".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx")
SHELL_SUFFIXES = (".sh", ".bash")
DOC_SUFFIXES = (".md", ".rst")
# Files a tool or a reader finds by name, so nothing needs to name them.
CONVENTION_STEMS = frozenset(
    {
        "readme",
        "license",
        "licence",
        "changelog",
        "contributing",
        "agents",
        "claude",
        "glossary",
        "skill",
        "codeowners",
        "notice",
    }
)
ENTRY_CODE_NAMES = frozenset({"__init__.py", "__main__.py", "conftest.py", "setup.py"})
# Variables the platform sets: reading them says nothing about this repo.
AMBIENT = frozenset(
    {
        "PATH",
        "HOME",
        "USER",
        "LOGNAME",
        "SHELL",
        "PWD",
        "OLDPWD",
        "TERM",
        "TMPDIR",
        "TMP",
        "TEMP",
        "LANG",
        "CI",
        "HOSTNAME",
        "EDITOR",
        "PAGER",
        "DISPLAY",
        "TZ",
        "VIRTUAL_ENV",
        "PYTHONPATH",
        "PYTHONIOENCODING",
        "NO_COLOR",
        "FORCE_COLOR",
        "COLUMNS",
        "LINES",
        "APPDATA",
        "LOCALAPPDATA",
        "USERPROFILE",
        "NODE_ENV",
        "PYTEST_CURRENT_TEST",
        "COMSPEC",
        "SYSTEMROOT",
    }
)
AMBIENT_PREFIXES = ("XDG_", "GITHUB_", "RUNNER_", "LC_", "CLAUDE_", "GH_")
CONFIG_SUFFIXES = (".yml", ".yaml", ".json", ".toml", ".ini", ".cfg")
LOCKFILES = ("package-lock.json", "yarn.lock", "pnpm-lock.yaml", "uv.lock")
# Structured config whose ordinary (non-UPPER) keys are checked for readers.
KEYED_SUFFIXES = (".yml", ".yaml", ".json", ".toml")
# Manifests whose keys a package manager or toolchain reads by schema.
SCHEMA_FILES = frozenset(
    {"package.json", "pyproject.toml", "cargo.toml", "composer.json", "deno.json"}
)
MAX_BYTES = 1_000_000


def read_tracked(root):
    """`{relative path: text}` for every text file git tracks under `root`.
    A binary or oversized file is skipped (it names nothing); a tracked path
    that cannot be read, or git failing, raises `IndexFailed`."""
    try:
        out = shellcmd.git(["-C", root, "ls-files", "-s", "-z"]).stdout
    except shellcmd.CmdError as exc:
        raise IndexFailed(f"git ls-files in {root} failed: {exc}") from None
    paths = []
    for entry in out.split("\0"):
        meta, _, p = entry.partition("\t")
        if not p or _excluded(p):
            continue
        # A submodule (mode 160000) or a symlink to a directory holds no text
        # of this repo's to read; skipping it must not fail the index.
        if meta.startswith("160000") or os.path.isdir(os.path.join(root, p)):
            continue
        paths.append(p)
    paths.sort()
    if not paths:
        raise IndexFailed(f"no tracked files in {root}")
    files = {}
    for rel in paths:
        full = os.path.join(root, rel)
        try:
            if os.path.getsize(full) > MAX_BYTES:
                continue
            with open(full, encoding="utf-8") as f:
                files[rel] = f.read()
        except UnicodeDecodeError:
            continue
        except OSError as exc:
            raise IndexFailed(f"tracked file {rel} could not be read: {exc}") from None
    return files


def _excluded(rel):
    return any(d in auditlib.EXCLUDED_DIRS for d in rel.split("/")[:-1])


def _is_test(path):
    parts = path.split("/")
    name = parts[-1]
    return (
        name.startswith("test_")
        or name.endswith(("_test.py", "_test.js", "_test.mjs"))
        or ".test." in name
        or ".spec." in name
        or "conftest" in name
        or any(d in ("tests", "test", "__tests__") for d in parts[:-1])
    )


def classify(path):
    """`fixture`, `script` or `doc` for a file the index asks about, else None
    (a test, an entry by convention, a config or dotfile)."""
    parts = path.split("/")
    name = parts[-1]
    if any(p.startswith(".") for p in parts) or name in ENTRY_CODE_NAMES:
        return None
    if name.endswith(LOCKFILES) or name in ("package.json", "pyproject.toml"):
        return None
    stem = name.split(".")[0].lower()
    if stem in CONVENTION_STEMS:
        return None
    if FIXTURE_DIRS & set(parts[:-1]):
        return "fixture"
    if _is_test(path):
        return None
    if name.endswith(CODE_SUFFIXES + SHELL_SUFFIXES):
        return "script"
    if name.endswith(DOC_SUFFIXES):
        return "doc"
    return None


def _stem(name):
    return name.rsplit(".", 1)[0] if "." in name else name


def _import_pattern(stem):
    s = re.escape(stem)
    py = (
        rf"^\s*(?:from\s+(?:[\w.]*\.)?{s}\s+import\b"
        rf"|import\s+(?:[\w.]+\s*,\s*)*(?:[\w.]*\.)?{s}\b"
        rf"|from\s+[\w.]+\s+import\s+[^#\n]*\b{s}\b)"
    )
    js = rf"""(?:require\(|from\s+|import\()\s*['"][^'"]*\b{s}(?:\.[cm]?[jt]sx?)?['"]"""
    return re.compile(f"(?:{py})|(?:{js})", re.MULTILINE)


def _referrer_kind(path, via_import):
    name = path.rsplit("/", 1)[-1]
    if path.startswith(".github/workflows/"):
        return "workflow"
    if name == "SKILL.md":
        return "skill"
    if _is_test(path):
        return "test"
    if name.endswith(DOC_SUFFIXES):
        return "doc"
    return "import" if via_import else "path"


def _references(path, files):
    """Who names `path`: a list of `{file, kind}`, other files only."""
    name = path.rsplit("/", 1)[-1]
    named = re.compile(rf"(?<![\w.\-]){re.escape(name)}(?!\w)")
    imported = _import_pattern(_stem(name)) if name.endswith(CODE_SUFFIXES) else None
    out = []
    for other, text in files.items():
        if other == path:
            continue
        via_import = bool(imported and imported.search(text))
        if via_import or path in text or (name in text and named.search(text)):
            out.append({"file": other, "kind": _referrer_kind(other, via_import)})
    return out


def _row(file, line, category, summary, subject, **extra):
    return auditlib.finding(
        "unsure", file, line, category, summary, subject=subject, **extra
    )


def orphan_rows(files):
    """One `unreferenced-file` row per script, fixture or doc nothing names."""
    rows = []
    for path in sorted(files):
        file_class = classify(path)
        if file_class and not _references(path, files):
            rows.append(
                _row(
                    path,
                    1,
                    "unreferenced-file",
                    f"{file_class} '{path}' is named by nothing in the repo",
                    path,
                    file_class=file_class,
                )
            )
    return rows


_NAME = r"[A-Z][A-Z0-9_]*"
_QUOTED = rf"""['"]({_NAME})['"]"""
_READS = [
    (re.compile(rf"\benviron\[\s*{_QUOTED}\s*\](?!\s*=(?!=))"), False),
    (re.compile(rf"\b(?:environ\.get|getenv)\(\s*{_QUOTED}\s*(,)?"), None),
    (re.compile(rf"\bprocess\.env\.({_NAME})\b(?!\s*=(?!=))"), False),
    (re.compile(rf"\bprocess\.env\[\s*{_QUOTED}\s*\](?!\s*=(?!=))"), False),
]
_CODE_SETS = [
    re.compile(rf"\benviron\[\s*{_QUOTED}\s*\]\s*=(?!=)"),
    re.compile(rf"\b(?:environ\.setdefault|setenv|putenv)\(\s*{_QUOTED}"),
    re.compile(rf"\bprocess\.env\.({_NAME})\s*=(?!=)"),
    re.compile(rf"\bprocess\.env\[\s*{_QUOTED}\s*\]\s*=(?!=)"),
]
_ENV_DICT_KEY = re.compile(rf"{_QUOTED}\s*:")
_SHELL_SET = re.compile(rf"(?:^|[\s;&|(])(?:export\s+|declare\s+-x\s+)?({_NAME})=")
_KEY = r"[A-Za-z_][\w-]{3,}"
_KEYED_SET = {
    ".json": re.compile(rf'"({_KEY})"\s*:'),
    ".toml": re.compile(rf"^\s*({_KEY})\s*="),
    ".yaml": re.compile(rf"^\s*(?:-\s+)?({_KEY})\s*:(?:\s|$)"),
}
_KEYED_SET[".yml"] = _KEYED_SET[".yaml"]
_CONFIG_SET = re.compile(
    rf"(?:^|[{{,])\s*(?:export\s+)?['\"]?({_NAME[:-1]}{{2,}})['\"]?\s*[:=]"
)


def _line(text, pos):
    return text.count("\n", 0, pos) + 1


def _is_ambient(name):
    return name in AMBIENT or name.startswith(AMBIENT_PREFIXES)


def _is_config(path):
    name = path.rsplit("/", 1)[-1]
    if name.endswith(LOCKFILES):
        return False
    return name.startswith(".env") or name.endswith(CONFIG_SUFFIXES)


def _keyed_config(path):
    """True for a YAML/JSON/TOML file whose ordinary keys are checked: not a
    lockfile, a toolchain manifest, a dot-directory file (CI and tool config
    read by schema), a test or a fixture."""
    parts = path.split("/")
    name = parts[-1]
    return (
        name.endswith(KEYED_SUFFIXES)
        and not name.endswith(LOCKFILES)
        and name.lower() not in SCHEMA_FILES
        and not name.startswith("tsconfig")
        and not any(p.startswith(".") for p in parts)
        and not (FIXTURE_DIRS & set(parts[:-1]))
        and not _is_test(path)
    )


def _scan(files):
    """`(reads, sets, config_sets)`. reads: name -> [(file, line, has_default)];
    sets: every name set anywhere; config_sets: name -> [(file, line)] for the
    keys a config file sets."""
    reads, sets, config_sets = {}, set(), {}
    for path, text in files.items():
        name = path.rsplit("/", 1)[-1]
        if name.endswith(CODE_SUFFIXES):
            for pattern, default in _READS:
                for m in pattern.finditer(text):
                    has_default = (
                        bool(m.lastindex and m.lastindex > 1)
                        if default is None
                        else default
                    )
                    reads.setdefault(m.group(1), []).append(
                        (path, _line(text, m.start()), has_default)
                    )
            for pattern in _CODE_SETS:
                sets.update(m.group(1) for m in pattern.finditer(text))
            for line in text.splitlines():
                if "env" in line.lower():
                    sets.update(m.group(1) for m in _ENV_DICT_KEY.finditer(line))
        if name.endswith(SHELL_SUFFIXES) or name in ("Makefile", "justfile"):
            sets.update(
                m.group(1)
                for line in text.splitlines()
                for m in _SHELL_SET.finditer(line)
            )
        if _is_config(path):
            for lineno, line in enumerate(text.splitlines(), 1):
                for m in _CONFIG_SET.finditer(line):
                    sets.add(m.group(1))
                    config_sets.setdefault(m.group(1), []).append((path, lineno))
        if _keyed_config(path):
            pattern = _KEYED_SET[os.path.splitext(name)[1]]
            for lineno, line in enumerate(text.splitlines(), 1):
                for m in pattern.finditer(line):
                    key = m.group(1)
                    if not re.fullmatch(_NAME, key):  # UPPER keys: handled above
                        config_sets.setdefault(key, []).append((path, lineno))
    return reads, sets, config_sets


def env_rows(files):
    """`env-read-never-set` and `config-set-never-read` rows."""
    reads, sets, config_sets = _scan(files)
    rows = []
    for name in sorted(reads):
        if name in sets or _is_ambient(name):
            continue
        path, line, _ = reads[name][0]
        rows.append(
            _row(
                path,
                line,
                "env-read-never-set",
                f"environment variable '{name}' is read and set nowhere in the repo",
                name,
                has_default=all(d for _, _, d in reads[name]),
                reads=len(reads[name]),
            )
        )
    if config_sets:
        token = re.compile(
            r"(?<![\w-])(" + "|".join(map(re.escape, config_sets)) + r")(?![\w-])"
        )
        mentions = dict.fromkeys(config_sets, 0)
        for path, text in files.items():
            if not path.rsplit("/", 1)[-1].endswith(LOCKFILES):
                for m in token.finditer(text):
                    mentions[m.group(1)] += 1
        for name, where in sorted(config_sets.items()):
            if mentions[name] <= len(where) and not _is_ambient(name):
                path, line = where[0]
                rows.append(
                    _row(
                        path,
                        line,
                        "config-set-never-read",
                        f"config key '{name}' is set and read nowhere in the repo",
                        name,
                        set_in=[p for p, _ in where],
                    )
                )
    return rows


def run_audit(root):
    files = read_tracked(root)
    return orphan_rows(files) + env_rows(files)


def main(argv):
    if not (argv[1:2] == ["--run"] and len(argv) == 3):
        print("usage: audit.py --run <repo>", file=sys.stderr)
        sys.exit(1)
    try:
        rows = run_audit(os.path.realpath(argv[2]))
    except IndexFailed as exc:
        print(f"orphan-files: {exc}", file=sys.stderr)
        sys.exit(2)
    for row in rows:
        print(json.dumps(row))


if __name__ == "__main__":
    main(sys.argv)

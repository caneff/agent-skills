#!/usr/bin/env python3
"""Find a CI step that downloads a tool on every run with no cache guard.

    audit.py <path>...      one `file:line: <reason>` per finding
    audit.py --run <repo>   findings-log rows (JSONL) for ci-downloads/SKILL.md

A path is a workflow or action YAML file, or a folder whose
`.github/workflows/` and `.github/actions/` are read. Exit 0 clean, 1 on
findings, 2 on input that cannot be read (a folder with no such YAML
included, so "nothing read" is never "clean"). `--run` exits 0 with its rows,
2 on unreadable input with no rows, 3 on a repo with no `.github/`.

What is a finding, and what passes, is ci-downloads/SKILL.md's to state.
"""

import itertools
import json
import re
import sys
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parent / ".." / "all-audits" / "harness")
)
import auditlib

PREFIX = "ci-download-ok"
MARKER = re.compile(rf"#\s*{re.escape(PREFIX)}(?![\w-])(?P<rest>.*)$")
CACHE_ACTION = re.compile(r"actions/cache(/restore)?@", re.IGNORECASE)
PLAYWRIGHT_CACHE = "ms-playwright"
SHELLS = {"sh", "bash", "zsh", "dash"}
# Commands that run what a substitution handed them (`bash -c "$(curl …)"`).
EVALUATORS = SHELLS | {"eval", "source"}
# Put in the word that holds a `$(…)` or `<(…)` which runs curl.
CURL_INSIDE = "\0curl"
# Bins a listed package provides, for a checkout with no lock file or
# node_modules that names them (a pnpm or yarn repo, a fresh clone).
KNOWN_BINS = {
    "typescript": ("tsc", "tsserver"),
    "@playwright/test": ("playwright",),
    "@biomejs/biome": ("biome",),
    "@angular/cli": ("ng",),
}
KEYWORDS = {
    "if", "then", "else", "elif", "do", "while", "until", "!", "{",
    "time", "exec", "command", "nohup", "builtin",
}  # fmt: skip
RUNNERS = {"uv", "poetry", "pdm", "pipenv", "pnpm", "yarn"}
VALUE_FLAGS = {
    "-u", "-g", "--with", "--python", "-p", "--project", "--group",
    "--extra", "--directory",
}  # fmt: skip
TIMEOUT_FLAGS = {"-s", "-k", "--signal", "--kill-after"}
NPM_VALUE_FLAGS = {
    "--prefix", "-C", "--workspace", "-w", "--cache", "--loglevel",
    "--registry", "--omit", "--include",
}  # fmt: skip
DEPENDENCY_KEYS = (
    "dependencies",
    "devDependencies",
    "optionalDependencies",
    "peerDependencies",
)


class Unreadable(Exception):
    """Input that could not be read or parsed; str() is `<path>: <why>`."""


# --- the shell script of one `run:` -----------------------------------------


def pipelines(script):
    """The commands of a shell script, grouped by pipeline:
    `[[(words, line offset), ...], ...]`. Quoted text stays one word, so a
    command named inside a string is not a command; comments, arithmetic and
    heredoc bodies are dropped; a `$(...)` or `<(...)` is read, quoted or not,
    since it runs."""
    found = []
    _scan(script, 0, 0, False, found)
    return found


class _Level:
    """The command being read at one nesting level of a script."""

    def __init__(self, found, line):
        self.found, self.start = found, line
        self.pipeline, self.words, self.word = [], [], None

    def add(self, text, line):
        if self.word is None:
            if not self.words:
                self.start = line
            self.word = ""
        self.word += text

    def end_word(self):
        if self.word is not None:
            self.words.append(self.word)
            self.word = None

    def end_command(self):
        self.end_word()
        if self.words:
            self.pipeline.append((self.words, self.start))
            self.words = []

    def end_pipeline(self):
        self.end_command()
        if self.pipeline:
            self.found.append(self.pipeline)
            self.pipeline = []


def _arithmetic_end(s, i):
    """The index after the `))` closing the `((` or `$((` at `s[i]`, or None
    when it is not arithmetic."""
    start = s.index("((", i)
    depth = 0
    for k in range(start, len(s)):
        depth += (s[k] == "(") - (s[k] == ")")
        if depth == 0:
            return k + 1 if s[k - 1] == ")" else None
    return None


def _expansion(s, i, line, level):
    """Read the arithmetic or substitution starting at `s[i]` into the current
    word; `(i, line)` after it, or None when neither starts there."""
    if s.startswith("$((", i):
        end = _arithmetic_end(s, i)
        if end:
            level.add("0", line)
            return end, line + s.count("\n", i, end)
    if not s.startswith(("$(", "<("), i):
        return None
    level.add("", line)
    first = len(level.found)
    i, line = _scan(s, i + 2, line, True, level.found)
    if any(command(w)[0] == "curl" for p in level.found[first:] for w, _ in p):
        level.add(CURL_INSIDE, line)
    return i, line


def _double_quoted(s, i, line, level):
    """Read the string whose opening quote is before `s[i]`."""
    level.add("", line)
    while i < len(s) and s[i] != '"':
        expanded = s.startswith("$(", i) and _expansion(s, i, line, level)
        if expanded:
            i, line = expanded
            continue
        if s[i] == "\\":
            i += 1
        line += s[i : i + 1] == "\n"
        level.add(s[i : i + 1], line)
        i += 1
    return i + 1, line


def _heredoc_bodies(s, i, line, heredocs):
    """Skip the bodies that start at `s[i]`, one per pending terminator."""
    while heredocs and i < len(s):
        end = s.find("\n", i)
        end = len(s) if end < 0 else end
        if s[i:end].strip() == heredocs[0]:
            heredocs.pop(0)
        line += 1
        i = end + 1
    return i, line


def _operator(s, i, level):
    """Read the control operator at `s[i]`; the index after it, or None."""
    if s.startswith(("||", "&&"), i):
        level.end_pipeline()
        return i + 2
    if s[i] == "|":
        level.end_command()
        return i + (2 if s.startswith("|&", i) else 1)
    redirect = s[i] == "&" and (s[i - 1 : i] == ">" or s[i + 1 : i + 2] == ">")
    if s[i] in ";&`" and not redirect:
        level.end_pipeline()
        return i + 1
    return None


def _scan(s, i, line, in_substitution, found):
    """Scan from `s[i]` on line offset `line`; return `(i, line)` after the
    closing paren of a substitution, or at the end."""
    level = _Level(found, line)
    heredocs = []
    depth = 0
    heredoc = re.compile(r"<<-?[ \t]*\\?(['\"]?)([\w.-]+)\1")
    while i < len(s):
        c = s[i]
        if level.word is None and s.startswith("((", i) and _arithmetic_end(s, i):
            end = _arithmetic_end(s, i)
            line += s.count("\n", i, end)
            i = end
        elif expanded := _expansion(s, i, line, level):
            i, line = expanded
        elif c == "\\":
            if s[i + 1 : i + 2] == "\n":
                line += 1
            else:
                level.add(s[i + 1 : i + 2], line)
            i += 2
        elif c == "'":
            end = s.find("'", i + 1)
            end = len(s) if end < 0 else end
            level.add(s[i + 1 : end], line)
            line += s.count("\n", i, end)
            i = end + 1
        elif c == '"':
            i, line = _double_quoted(s, i + 1, line, level)
        elif c == "#" and level.word is None:
            end = s.find("\n", i)
            i = len(s) if end < 0 else end
        elif s.startswith("<<<", i):
            level.add("<<<", line)
            i += 3
        elif m := heredoc.match(s, i):
            level.end_word()
            heredocs.append(m.group(2))
            i = m.end()
        elif c == "\n":
            empty = not level.words and level.word is None
            if not (empty and s[:i].rstrip().endswith("|")):
                level.end_pipeline()
            i, line = _heredoc_bodies(s, i + 1, line + 1, heredocs)
        elif c in " \t\r":
            level.end_word()
            i += 1
        elif (after := _operator(s, i, level)) is not None:
            i = after
        elif c in "()":
            level.end_pipeline()
            i += 1
            if c == ")" and in_substitution and depth == 0:
                return i, line
            depth += 1 if c == "(" else -1
        else:
            level.add(c, line)
            i += 1
    level.end_pipeline()
    return i, line


def _skip_flags(words, valued):
    while words and words[0].startswith("-"):
        flag = words.pop(0)
        if flag in valued and words:
            words.pop(0)


def command(words):
    """`(name, args)` of the program a command runs, with assignments, shell
    keywords and runners (`sudo`, `uv run`, `python -m`) taken off. `bunx`
    and `npm exec` are named `npx`; `pnpm dlx` and `yarn dlx` are `dlx`."""
    words = list(words)
    while words:
        head = Path(words[0]).name
        if re.match(r"[A-Za-z_]\w*\+?=", words[0]) or words[0] in KEYWORDS:
            words.pop(0)
        elif head in ("sudo", "env"):
            words.pop(0)
            _skip_flags(words, VALUE_FLAGS)
        elif head == "timeout":
            words.pop(0)
            _skip_flags(words, TIMEOUT_FLAGS)
            del words[:1]  # the duration
        elif head in RUNNERS and words[1:2] in (["run"], ["exec"]):
            del words[:2]
            _skip_flags(words, VALUE_FLAGS)
        elif (head == "uv" and words[1:2] == ["pip"]) or (
            head in ("pnpm", "yarn") and words[1:2] == ["playwright"]
        ):
            words.pop(0)
        elif re.fullmatch(r"python[\d.]*", head) and words[1:2] == ["-m"]:
            del words[:2]
        elif head == "bunx":
            return "npx", words[1:]
        elif head == "npm" and words[1:2] in (["exec"], ["x"]):
            return "npx", words[2:]
        elif head in ("pnpm", "yarn") and words[1:2] == ["dlx"]:
            return "dlx", words[2:]
        else:
            return head, words[1:]
    return "", []


def _subcommand(args):
    return next((a for a in args if not a.startswith(("-", "+"))), None)


def _operands(args, valued):
    """`args` without flags, the values of `valued` flags, and redirections."""
    args, kept = list(args), []
    while args:
        arg = args.pop(0)
        if arg.endswith((">", "<")) or arg in valued:
            del args[:1]
        elif not (arg.startswith("-") or ">" in arg or "<" in arg):
            kept.append(arg)
    return kept


def _package(spec):
    """`spec` without its version: `@a/b@1` is `@a/b`."""
    at = spec.find("@", 1)
    return spec if at < 0 else spec[:at]


def _npx(args, listed):
    """The finding for an `npx` call, or None. `listed()` is the names the
    repo's dependencies provide."""
    args = list(args)
    packages, offline = [], False
    while args and args[0].startswith("-"):
        flag = args.pop(0)
        if flag == "--":
            break
        if flag in ("--no-install", "--no", "--offline"):
            offline = True
        elif flag in ("-p", "--package") and args:
            packages.append(args.pop(0))
        elif flag.startswith("--package="):
            packages.append(flag.split("=", 1)[1])
    if not args and not packages:
        return None
    if args and _package(args[0]) == "playwright":
        found = _download("playwright", args[1:], listed)
        if found:
            return found
    if offline:
        return None
    wanted = packages or args[:1]
    missing = [
        p
        for p in map(_package, wanted)
        if not p.startswith((".", "/")) and p not in listed()
    ]
    if not missing:
        return None
    return (
        "npx-fetch",
        f"`npx {missing[0]}`: no package.json dependency here has that name or"
        " bin, so it is fetched on every run",
    )


def _npm_install(args):
    """The finding for `npm install` of a named package, or None: with no
    package it installs what the lock file pins."""
    operands = _operands(args, NPM_VALUE_FLAGS)
    if operands[:1] not in (["install"], ["i"], ["add"]):
        return None
    remote = [p for p in operands[1:] if not p.startswith((".", "/", "~", "file:"))]
    if not remote:
        return None
    return "npm-install", f"`npm install {remote[0]}` downloads on every run"


def _download(name, args, listed):
    """`(category, reason)` when this command downloads a tool, else None."""
    sub = _subcommand(args)
    if _package(name) == "playwright" and sub in ("install", "install-deps"):
        return f"playwright-{sub}", f"`playwright {sub}` downloads on every run"
    if name == "npx":
        return _npx(args, listed)
    if name == "npm":
        return _npm_install(args)
    if name == "dlx" and sub:
        return "npx-fetch", f"`dlx {sub}` downloads on every run"
    if name == "wget":
        return "wget", "`wget` downloads on every run"
    if re.fullmatch(r"pip[\d.]*", name) and sub == "install":
        return "pip-install", "`pip install` downloads on every run"
    if name in ("go", "cargo") and sub == "install":
        return f"{name}-install", f"`{name} install` downloads on every run"
    return None


def downloads(script, listed):
    """`(line offset, category, reason)` for each download in a script."""
    piped = "curl-pipe-shell", "`curl | sh` downloads and runs on every run"
    for pipeline in pipelines(script):
        fetch = None
        for words, line in pipeline:
            name, args = command(words)
            if name == "curl":
                fetch = line
            elif name in SHELLS and fetch is not None:
                yield fetch, *piped
                fetch = None
            if name in EVALUATORS and any(CURL_INSIDE in a for a in args):
                yield line, *piped
            found = _download(name, args, listed)
            if found:
                yield line, *found


# --- the YAML ----------------------------------------------------------------


def _get(node, *keys):
    """The value node at `keys` under a mapping node, or None."""
    import yaml

    for key in keys:
        if not isinstance(node, yaml.MappingNode):
            return None
        node = next((v for k, v in node.value if k.value == key), None)
    return node


def _text(node, *keys):
    node = _get(node, *keys)
    value = getattr(node, "value", None)
    return value if isinstance(value, str) else ""


def _items(node):
    value = getattr(node, "value", None)
    return value if isinstance(value, list) else []


def _step_lists(root):
    """`(steps, default working directory)` for each job and composite action."""
    top = _text(root, "defaults", "run", "working-directory")
    jobs = _get(root, "jobs")
    for _, job in _items(jobs):
        yield (
            _items(_get(job, "steps")),
            _text(job, "defaults", "run", "working-directory") or top,
        )
    yield _items(_get(root, "runs", "steps")), ""


def _read(path):
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise Unreadable(f"{path}: {e}") from None


def _json(path):
    try:
        data = json.loads(_read(path))
    except ValueError as e:
        raise Unreadable(f"{path}: not JSON: {e}") from None
    if not isinstance(data, dict):
        raise Unreadable(f"{path}: not a JSON object")
    return data


def _mapping(value, path, what):
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise Unreadable(f"{path}: {what} is not a JSON object")
    return value


def _provided(folder):
    """The names `npx` finds without fetching in `folder`: its package.json
    dependencies, and the bins the lock file or node_modules gives them."""
    manifest = folder / "package.json"
    if not manifest.is_file():
        return set()
    data = _json(manifest)
    names = {
        n for key in DEPENDENCY_KEYS for n in _mapping(data.get(key), manifest, key)
    }
    lock = folder / "package-lock.json"
    packages = _json(lock).get("packages") if lock.is_file() else None
    locked = _mapping(packages, lock, "`packages`")
    bins = set()
    for name in names:
        key = f"node_modules/{name}"
        if key in locked:
            entry = _mapping(locked[key], lock, f"`{key}`")
        else:
            installed = folder / key / "package.json"
            entry = _json(installed) if installed.is_file() else {}
        value = entry.get("bin")
        if isinstance(value, dict):
            bins.update(value)
        elif value:
            bins.add(name.split("/")[-1])
        bins.update(KNOWN_BINS.get(name, ()))
    return names | bins


def _repo_root(path):
    resolved = path.resolve()
    for parent in resolved.parents:
        if parent.name == ".github":
            return parent.parent
    return resolved.parent


def _markers(lines):
    """`{line number: (has a reason, the line is only a comment)}`."""
    found = {}
    for number, text in enumerate(lines, 1):
        m = MARKER.search(text)
        if m:
            rest = m.group("rest").strip()
            found[number] = (
                rest.startswith(":") and bool(rest[1:].strip()),
                text.lstrip().startswith("#"),
            )
    return found


def _allowed(markers, *lines):
    """True when a reasoned marker sits on one of `lines`, or alone on the
    line above one."""
    for line in lines:
        if markers.get(line, (False, False))[0]:
            return True
        if markers.get(line - 1) == (True, True):
            return True
    return False


def _parse(path):
    """`(root node, raw lines)` of a workflow or action file."""
    try:
        import yaml
    except ImportError as e:
        raise Unreadable(f"{path}: cannot parse without PyYAML: {e}") from None
    text = _read(path)
    try:
        root = yaml.compose(text, Loader=yaml.SafeLoader)
    except yaml.YAMLError as e:
        raise Unreadable(f"{path}: not YAML: {' '.join(str(e).split())}") from None
    if not isinstance(root, yaml.MappingNode):
        raise Unreadable(f"{path}: not a workflow or action: no top-level mapping")
    return root, text.split("\n")


def _on_cache_hit(step, caches):
    """True when the step's `if:` reads the `cache-hit` of a cache step."""
    condition = _text(step, "if")
    return any(
        i and re.search(rf"steps\.{re.escape(i)}\.outputs\.cache-hit\b", condition)
        for i in caches
    )


def _file_line(run, offset):
    """The 1-based file line of line `offset` of a `run:` value. Only a
    literal block keeps the script's lines; a folded one reports its first."""
    if run.style == "|":
        return run.start_mark.line + 2 + offset
    return run.start_mark.line + (2 if run.style == ">" else 1)


def _step_findings(step, caches, folders, markers):
    """The findings of one step's `run:`."""
    run = _get(step, "run")
    if run is None or not isinstance(run.value, str) or _on_cache_hit(step, caches):
        return
    run_key = next(k for k, _ in step.value if k.value == "run")
    cached_browser = any(PLAYWRIGHT_CACHE in p for p in caches.values())

    def listed():
        return set().union(*map(_provided, folders))

    for offset, category, reason in downloads(run.value, listed):
        # `install-deps` is apt packages, which no cache restores: it passes
        # beside a cached browser.
        if category == "playwright-install-deps" and cached_browser:
            continue
        line = _file_line(run, offset)
        starts = (step.start_mark.line + 1, run_key.start_mark.line + 1)
        if not _allowed(markers, line, *starts):
            yield line, category, reason


def check_file(path):
    """`[(line, category, reason), ...]` for one workflow or action file."""
    root, lines = _parse(path)
    markers = _markers(lines)
    bare = f"`# {PREFIX}` gives no reason: write `# {PREFIX}: <reason>`"
    findings = [
        (line, "bare-allow-marker", bare)
        for line, (reasoned, _) in markers.items()
        if not reasoned
    ]
    repo = _repo_root(path)
    for steps, default_dir in _step_lists(root):
        caches = {}  # id -> cached paths, for the cache steps seen so far
        for step in steps:
            if CACHE_ACTION.match(_text(step, "uses")):
                caches[_text(step, "id")] = _text(step, "with", "path")
            folder = _text(step, "working-directory") or default_dir
            folders = [repo] + ([repo / folder] if folder and "$" not in folder else [])
            findings.extend(_step_findings(step, caches, folders, markers))
    return sorted(findings)


def _runs_in_ci(path):
    """True for the YAML GitHub runs steps from: a workflow, or an action's
    own `action.yml`, outside any installed package."""
    parts = path.resolve().parts
    if "node_modules" in parts or path.suffix not in (".yml", ".yaml"):
        return False
    pairs = list(itertools.pairwise(parts))
    if (".github", "workflows") in pairs:
        return True
    return (".github", "actions") in pairs and path.stem == "action"


def targets(path):
    """The files `path` names: itself, or a folder's workflow and action YAML."""
    if path.is_file():
        return [path]
    if not path.is_dir():
        raise Unreadable(f"{path}: no such file or folder")
    github = path / ".github"
    if not github.is_dir():
        github = path  # `.github` itself, or a folder under it
    files = sorted(f for f in github.rglob("*") if f.is_file() and _runs_in_ci(f))
    if not files:
        raise Unreadable(f"{path}: no workflow or action YAML to read")
    return files


def run_audit(repo):
    """Exit status of `--run`: the rows go to stdout only when every file read."""
    if not repo.is_dir():
        print(f"ci-downloads: {repo}: no such folder", file=sys.stderr)
        return 2
    why = auditlib.dir_not_applicable(repo, ".github")
    if why:
        print(f"not applicable: {why}")
        return 3
    rows = []
    try:
        try:
            files = targets(repo)
        except Unreadable:
            files = []  # a .github/ holding no workflow or action has no steps
        for path in files:
            for line, category, reason in check_file(path):
                rows.append(
                    {
                        "bucket": "unguarded",
                        "file": path.relative_to(repo).as_posix(),
                        "line": line,
                        "category": category,
                        "summary": reason,
                        "failure": "a rate limit or an outage at the download's host fails the check",
                    }
                )
    except Unreadable as e:
        print(f"ci-downloads: {e}", file=sys.stderr)
        return 2
    for row in rows:
        print(json.dumps(row))
    return 0


def main(argv):
    args = argv[1:]
    if args[:1] == ["--run"] and len(args) == 2:
        return run_audit(Path(args[1]))
    if not args or args[0].startswith("-"):
        print("usage: audit.py <path>... | --run <repo>", file=sys.stderr)
        return 2
    status = 0
    for name in args:
        try:
            for path in targets(Path(name)):
                for line, _, reason in check_file(path):
                    print(f"{path}:{line}: {reason}")
                    status = max(status, 1)
        except Unreadable as e:
            print(f"ci-downloads: {e}", file=sys.stderr)
            status = 2
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv))

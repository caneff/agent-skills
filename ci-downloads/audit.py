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

import json
import re
import sys
from pathlib import Path

PREFIX = "ci-download-ok"
MARKER = re.compile(r"#\s*ci-download-ok(?![\w-])(?P<rest>.*)$")
CACHE_ACTION = re.compile(r"actions/cache(/restore)?@", re.IGNORECASE)
PLAYWRIGHT_CACHE = "ms-playwright"
SHELLS = {"sh", "bash", "zsh", "dash"}
KEYWORDS = {
    "if", "then", "else", "elif", "do", "while", "until", "!", "{",
    "time", "exec", "command", "nohup", "builtin",
}  # fmt: skip
RUNNERS = {"uv", "poetry", "pdm", "pipenv", "pnpm", "yarn"}
VALUE_FLAGS = {
    "-u", "-g", "--with", "--python", "-p", "--project", "--group",
    "--extra", "--directory",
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
    command named inside a string is not a command; comments and heredoc
    bodies are dropped; a `$(...)` inside double quotes is read, since it
    runs."""
    found = []
    _scan(script, 0, 0, False, found)
    return found


def _scan(s, i, line, in_substitution, found):
    """Scan from `s[i]` on line offset `line`; return `(i, line)` after the
    closing paren of a substitution, or at the end."""
    pipeline, words, word, start = [], [], None, line
    heredocs = []
    depth = 0

    def end_word():
        nonlocal word
        if word is not None:
            words.append(word)
            word = None

    def end_command():
        nonlocal words
        end_word()
        if words:
            pipeline.append((words, start))
            words = []

    def end_pipeline():
        nonlocal pipeline
        end_command()
        if pipeline:
            found.append(pipeline)
            pipeline = []

    def add(text):
        nonlocal word, start
        if word is None:
            if not words:
                start = line
            word = ""
        word += text

    while i < len(s):
        c = s[i]
        if c == "\\":
            if s[i + 1 : i + 2] == "\n":
                line += 1
            else:
                add(s[i + 1 : i + 2])
            i += 2
        elif c == "'":
            end = s.find("'", i + 1)
            end = len(s) if end < 0 else end
            add(s[i + 1 : end])
            line += s.count("\n", i, end)
            i = end + 1
        elif c == '"':
            add("")
            i += 1
            while i < len(s) and s[i] != '"':
                if s.startswith("$(", i):
                    i, line = _scan(s, i + 2, line, True, found)
                    continue
                if s[i] == "\\":
                    i += 1
                line += s[i : i + 1] == "\n"
                add(s[i : i + 1])
                i += 1
            i += 1
        elif c == "#" and word is None:
            end = s.find("\n", i)
            i = len(s) if end < 0 else end
        elif s.startswith("<<", i) and not s.startswith("<<<", i):
            m = re.compile(r"<<-?[ \t]*\\?(['\"]?)([\w.-]+)\1").match(s, i)
            if m:
                end_word()
                heredocs.append(m.group(2))
                i = m.end()
            else:
                add("<<")
                i += 2
        elif c == "\n":
            continues = not words and word is None and s[:i].rstrip().endswith("|")
            if not continues:
                end_pipeline()
            line += 1
            i += 1
            while heredocs and i < len(s):
                end = s.find("\n", i)
                end = len(s) if end < 0 else end
                if s[i:end].strip() == heredocs[0]:
                    heredocs.pop(0)
                line += 1
                i = end + 1
        elif c in " \t\r":
            end_word()
            i += 1
        elif s.startswith("||", i) or s.startswith("&&", i):
            end_pipeline()
            i += 2
        elif c == "|":
            end_command()
            i += 2 if s.startswith("|&", i) else 1
        elif c == "&" and (s[i - 1 : i] == ">" or s[i + 1 : i + 2] == ">"):
            add(c)
            i += 1
        elif c in ";&`":
            end_pipeline()
            i += 1
        elif c == "(":
            depth += 1
            end_pipeline()
            i += 1
        elif c == ")":
            end_pipeline()
            i += 1
            if in_substitution and depth == 0:
                return i, line
            depth -= 1
        else:
            add(c)
            i += 1
    end_pipeline()
    return i, line


def _skip_flags(words):
    while words and words[0].startswith("-"):
        flag = words.pop(0)
        if flag in VALUE_FLAGS and words:
            words.pop(0)


def command(words):
    """`(name, args)` of the program a command runs, with assignments, shell
    keywords and runners (`sudo`, `uv run`, `python -m`) taken off."""
    words = list(words)
    while words:
        head = Path(words[0]).name
        if re.match(r"[A-Za-z_]\w*\+?=", words[0]) or words[0] in KEYWORDS:
            words.pop(0)
        elif head in ("sudo", "env", "timeout"):
            words.pop(0)
            _skip_flags(words)
            if head == "timeout" and words:
                words.pop(0)
        elif head in RUNNERS and words[1:2] in (["run"], ["exec"]):
            del words[:2]
            _skip_flags(words)
        elif (head == "uv" and words[1:2] == ["pip"]) or (
            head in ("pnpm", "yarn") and words[1:2] == ["playwright"]
        ):
            words.pop(0)
        elif re.fullmatch(r"python[\d.]*", head) and words[1:2] == ["-m"]:
            del words[:2]
        else:
            return head, words[1:]
    return "", []


def _subcommand(args):
    return next((a for a in args if not a.startswith(("-", "+"))), None)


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
        f"`npx {missing[0]}` fetches a package no package.json dependency provides",
    )


def _download(name, args, listed):
    """`(category, reason)` when this command downloads a tool, else None."""
    sub = _subcommand(args)
    if _package(name) == "playwright" and sub in ("install", "install-deps"):
        return f"playwright-{sub}", f"`playwright {sub}` downloads on every run"
    if name == "npx":
        return _npx(args, listed)
    if name == "wget":
        return "wget", "`wget` downloads on every run"
    if re.fullmatch(r"pip[\d.]*", name) and sub == "install":
        return "pip-install", "`pip install` downloads on every run"
    if name in ("go", "cargo") and sub == "install":
        return f"{name}-install", f"`{name} install` downloads on every run"
    return None


def downloads(script, listed):
    """`(line offset, category, reason)` for each download in a script."""
    for pipeline in pipelines(script):
        fetch = None
        for words, line in pipeline:
            name, args = command(words)
            if name == "curl":
                fetch = line
            elif name in SHELLS and fetch is not None:
                yield (
                    fetch,
                    "curl-pipe-shell",
                    "`curl | sh` downloads and runs on every run",
                )
                fetch = None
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


def _provided(folder):
    """The names `npx` finds without fetching in `folder`: its package.json
    dependencies, and the bins the lock file or node_modules gives them."""
    manifest = folder / "package.json"
    if not manifest.is_file():
        return set()
    data = _json(manifest)
    names = {n for key in DEPENDENCY_KEYS for n in data.get(key) or {}}
    lock = folder / "package-lock.json"
    locked = _json(lock).get("packages", {}) if lock.is_file() else {}
    bins = set()
    for name in names:
        entry = locked.get(f"node_modules/{name}")
        if entry is None:
            installed = folder / "node_modules" / name / "package.json"
            entry = _json(installed) if installed.is_file() else {}
        value = entry.get("bin")
        if isinstance(value, dict):
            bins.update(value)
        elif value:
            bins.add(name.split("/")[-1])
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


def check_file(path):
    """`[(line, category, reason), ...]` for one workflow or action file."""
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
    markers = _markers(text.split("\n"))
    findings = [
        (
            line,
            "bare-allow-marker",
            f"`# {PREFIX}` gives no reason: write `# {PREFIX}: <reason>`",
        )
        for line, (reasoned, _) in markers.items()
        if not reasoned
    ]
    repo = _repo_root(path)
    for steps, default_dir in _step_lists(root):
        caches = {}  # id -> cached paths, for the cache steps seen so far
        for step in steps:
            if CACHE_ACTION.match(_text(step, "uses")):
                caches[_text(step, "id")] = _text(step, "with", "path")
            run = _get(step, "run")
            if run is None or not isinstance(run.value, str):
                continue
            condition = _text(step, "if")
            if any(
                i
                and re.search(
                    rf"steps\.{re.escape(i)}\.outputs\.cache-hit\b", condition
                )
                for i in caches
            ):
                continue
            folder = _text(step, "working-directory") or default_dir
            folders = [repo] + ([repo / folder] if folder and "$" not in folder else [])

            def listed(folders=folders):
                return set().union(*map(_provided, folders))

            run_key = next(k for k, _ in step.value if k.value == "run")
            for offset, category, reason in downloads(run.value, listed):
                # `install-deps` is apt packages, which no cache restores: it
                # passes beside a cached browser.
                if category == "playwright-install-deps" and any(
                    PLAYWRIGHT_CACHE in p for p in caches.values()
                ):
                    continue
                if run.style == "|":
                    line = run.start_mark.line + 2 + offset
                elif run.style == ">":
                    line = run.start_mark.line + 2
                else:
                    line = run.start_mark.line + 1
                if not _allowed(
                    markers,
                    line,
                    step.start_mark.line + 1,
                    run_key.start_mark.line + 1,
                ):
                    findings.append((line, category, reason))
    return sorted(findings)


def targets(path):
    """The files `path` names: itself, or a folder's workflow and action YAML."""
    if path.is_file():
        return [path]
    if not path.is_dir():
        raise Unreadable(f"{path}: no such file or folder")
    bases = [path / ".github" / "workflows", path / ".github" / "actions"]
    if ".github" in path.resolve().parts:
        bases.append(path)
    files = sorted(
        {f for base in bases for f in base.rglob("*") if f.suffix in (".yml", ".yaml")}
    )
    if not files:
        raise Unreadable(f"{path}: no workflow or action YAML to read")
    return files


def run_audit(repo):
    """Exit status of `--run`: the rows go to stdout only when every file read."""
    if not repo.is_dir():
        print(f"ci-downloads: {repo}: no such folder", file=sys.stderr)
        return 2
    if not (repo / ".github").is_dir():
        print("not applicable: no .github/")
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

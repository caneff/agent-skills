#!/usr/bin/env python3
"""What each hook, gate suite and audit cost over a date window.

    python3 flow/harness_cost.py --since 2026-12-01 [--until 2026-12-15]

Prints one table and the top refusal reasons per hook. It reads Claude Code
transcripts, this repo's git log and friction log, and the GitHub search API;
it writes nothing but stdout. Dates are UTC and both ends are included.

A column that does not apply to a component reads `-`. A GitHub search that
failed reads `?`, and one that returned less than it found reads `≥n`: neither
is ever shown as a full count. A window with no transcript record prints one
line and exits 1.
"""

import argparse
import datetime
import json
import re
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "common"), str(ROOT / "all-audits")]

from audits_data import AUDIT_NAMES
from owners import OwnersError, owned_owners

HOOK_DIR = "flow/claude/hooks"
UNNAMED = "(hook not named)"
EXTRA_AUDITS = ["mutation-audit", "skill-audit"]
TOP_REASONS = 5
COLUMNS = (
    "component",
    "kind",
    "blocks",
    "runs",
    "filed",
    "fixed",
    "wontfix",
    "open",
    "commits (fix)",
    "friction",
)
FIX = re.compile(r"\b(fix|fixes|fixed|bug|regression|revert|broken)\b", re.I)
REFUSAL = re.compile(r"PreToolUse:\w+ hook error: (?:\[([^\]]*)\]: )?(.*)", re.S)
COMMAND_NAME = re.compile(r"<command-name>/?([\w-]+)</command-name>")


class HarnessError(Exception):
    pass


def run(args, cwd):
    try:
        done = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
    except OSError as exc:
        raise HarnessError(f"{args[0]}: {exc}") from exc
    if done.returncode:
        raise HarnessError(done.stderr.strip() or f"{args[0]} exit {done.returncode}")
    return done.stdout


def word(name):
    """`name` as a whole word: `guard` is not found in `vanguard` or `guard-lib`."""
    return re.compile(rf"(?<![\w-]){re.escape(name)}(?![\w-])")


# --- transcripts ---


def records(lines, *needles):
    """The JSON records among the lines holding any of `needles`."""
    for line in lines:
        if any(n in line for n in needles):
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if isinstance(record, dict):
                yield record


def content_of(record):
    message = record.get("message")
    return message.get("content") if isinstance(message, dict) else None


def items(record, kind):
    content = content_of(record)
    for item in content if isinstance(content, list) else []:
        if isinstance(item, dict) and item.get("type") == kind:
            yield item


def text_of(content):
    if isinstance(content, list):
        return " ".join(c.get("text", "") for c in content if isinstance(c, dict))
    return str(content or "")


def read_transcripts(projects, since, until):
    """(any record in the window, {tool_use_id: (hook or None, reason,
    command)}, Counter of slash commands run)."""
    refusals, runs, seen, any_record = {}, Counter(), set(), False
    midnight = datetime.datetime.combine(since, datetime.time(), datetime.UTC)
    low, high = since.isoformat(), until.isoformat()

    def inside(record):
        return low <= str(record.get("timestamp", ""))[:10] <= high

    for path in sorted(Path(projects).rglob("*.jsonl")):
        # A file last written before the window holds no record inside it.
        if path.stat().st_mtime < midnight.timestamp():
            continue
        lines = path.read_text(encoding="utf-8", errors="replace").split("\n")
        any_record = any_record or any(inside(r) for r in records(lines, '"timestamp"'))
        found = {}
        for record in records(lines, "hook error: "):
            if not inside(record):
                continue
            for item in items(record, "tool_result"):
                match = REFUSAL.match(text_of(item.get("content")))
                if match and item.get("is_error") and item.get("tool_use_id"):
                    found[item["tool_use_id"]] = match.groups()
        commands = {}
        for record in records(lines, *found):
            for item in items(record, "tool_use"):
                commands[item.get("id")] = (item.get("input") or {}).get("command")
        for tool_id, (hook, reason) in found.items():
            earlier = refusals.get(tool_id, (None, None, None))[2]
            refusals[tool_id] = (hook, reason, commands.get(tool_id) or earlier)
        for record in records(lines, "<command-name>"):
            content = content_of(record)
            if record.get("type") != "user" or not isinstance(content, str):
                continue
            # A command the harness expanded, not text that quotes one.
            if not content.startswith(("<command-message>", "<command-name>")):
                continue
            match = COMMAND_NAME.search(content)
            key = record.get("uuid") or (record.get("timestamp"), content)
            if match and inside(record) and key not in seen:
                seen.add(key)
                runs[match.group(1)] += 1
    return any_record, refusals, runs


def normalize(reason, command):
    """The reason's first sentence with the refused command and other one-off
    values removed, so like refusals group."""
    reason = reason.removeprefix("BLOCKED: ")
    if reason.startswith("'"):
        # A guard echoes the command, or a cut of it, in quotes before its words.
        ends = [
            m.start()
            for m in re.finditer("' ", reason)
            if reason[1 : m.start()] in (command or "")
        ]
        if ends:
            reason = reason[max(ends) + 2 :]
        else:
            reason = re.sub(r"^'.*?' (?=[a-z])", "", reason, flags=re.S)
    # Pair the backticks first: only a span holding a space is a one-off value.
    reason = re.sub(r"`([^`]*)`", lambda m: "`…`" if " " in m[1] else m[0], reason)
    reason = re.sub(r"(?<![\w<])~?/[\w./~-]+", "<path>", reason)
    reason = " ".join(reason.split())
    return re.split(r"(?<=[^.])\.(?: |$)", reason)[0][:160]


# --- components ---


def registered_hooks(repo):
    """{script name: events it is registered for}, from settings.json."""
    settings = json.loads((repo / "flow/claude/settings.json").read_text())
    hooks = defaultdict(set)
    for event, groups in settings.get("hooks", {}).items():
        for group in groups:
            for hook in group.get("hooks", []):
                command = hook.get("command", "")
                for name in re.findall(rf"{HOOK_DIR}/([\w.-]+)", command):
                    hooks[name].add(event)
    if not hooks:
        raise HarnessError(f"settings.json registers no hook under {HOOK_DIR}")
    return dict(hooks)


def hook_files(repo, name, entry_points):
    """The script, the helpers it names (transitively, never another
    registered hook) and their tests."""
    folder = repo / HOOK_DIR
    present = {p.name for p in folder.glob("*") if p.is_file()}
    helpers = {p for p in present - set(entry_points) if ".test." not in p}
    files, todo = {name} & present, [name]
    while todo:
        path = folder / todo.pop()
        if not path.is_file():
            continue
        lines = path.read_text(errors="replace").splitlines()
        code = "\n".join(x for x in lines if not x.lstrip().startswith("#"))
        for other in helpers - files:
            stem, suffix = Path(other).stem, Path(other).suffix
            imported = suffix == ".py" and re.search(
                rf"\b(import|from) {re.escape(stem)}\b", code
            )
            if other in code or imported:
                files.add(other)
                todo.append(other)
    stem = Path(name).stem
    stems = {Path(f).stem.removesuffix("-lib") for f in files}
    for test in (p for p in present if p.endswith(".test.sh")):
        base = test.removesuffix(".test.sh")
        if base in stems or base.startswith(f"{stem}-"):
            files.add(test)
    return {f"{HOOK_DIR}/{f}" for f in files}


def gate_suites(repo):
    """{label: path} for every suite `tests/all.sh --list` names; a folder's
    path ends in `/`."""
    suites = {}
    for label in run(["bash", "tests/all.sh", "--list"], repo).split("\n"):
        path = label.removesuffix("Cargo.toml") or label
        if label and (repo / path).is_dir():
            suites[label] = path.rstrip("/") + "/"
        elif label and (repo / path).exists():
            suites[label] = path
    if not suites:
        raise HarnessError("tests/all.sh --list named no suite")
    return suites


# --- git, friction, GitHub ---


def commits(repo, since, until):
    """[(files, fix-like?)] for HEAD's commits inside the window."""
    log = ["git", "log", "--no-renames", "--name-only", "--format=%x01%ct%x09%s"]
    found = []
    for chunk in run(log, repo).split("\x01")[1:]:
        head, *files = [x for x in chunk.split("\n") if x]
        stamp, subject = head.split("\t", 1)
        day = datetime.datetime.fromtimestamp(int(stamp), datetime.UTC).date()
        if since <= day <= until:
            found.append((files, bool(FIX.search(subject))))
    return found


def touching(log, paths):
    """(commits, fix-like ones) touching any of `paths` (a `/` end is a folder)."""

    def hit(file):
        return any(file == p or (p[-1] == "/" and file.startswith(p)) for p in paths)

    fixes = [fix for files, fix in log if any(hit(f) for f in files)]
    return len(fixes), sum(fixes)


def friction_entries(repo, since, until):
    path = repo / "docs/agents/friction-log.md"
    entries, current = [], None
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.match(r"- (\d{4}-\d\d-\d\d),", line)
        if match:
            current = [match.group(1), line]
            entries.append(current)
        elif current and line.startswith((" ", "\t")):
            current[1] += " " + line.strip()
        else:
            current = None
    return [t for d, t in entries if since.isoformat() <= d <= until.isoformat()]


def naming(entries, name):
    return sum(1 for entry in entries if word(name).search(entry))


def search_issues(repo, since, until):
    """(issues with "Filed from" in the body created in the window, None or why
    that list is short). One batched search, 100 a page, never retried."""
    try:
        owners = " ".join(f"user:{o}" for o in sorted(owned_owners()))
    except OwnersError as exc:
        return None, str(exc)
    query = f'{owners} is:issue "Filed from" in:body created:{since}..{until}'
    found = []
    for page in range(1, 11):  # the search API serves 1000 results at most
        args = ["gh", "api", "-X", "GET", "search/issues", "-f", f"q={query}"]
        args += ["-f", "per_page=100", "-f", f"page={page}"]
        try:
            answer = json.loads(run(args, repo))
            batch, total = answer["items"], answer["total_count"]
        except (HarnessError, ValueError, KeyError) as exc:
            return (found or None), str(exc)
        found += batch
        if answer.get("incomplete_results"):
            return found, "GitHub returned incomplete results"
        if len(found) >= total or not batch:
            break
    if len(found) < total:
        return found, f"{len(found)} of {total} results fetched"
    return found, None


def outcomes(issues, short, name):
    """The filed / fixed / wontfix / open cells for one audit."""
    if issues is None:
        return ["?"] * 4
    counts = Counter()
    for issue in issues:
        lines = (issue.get("body") or "").splitlines()
        if not any("Filed from" in x and word(name).search(x) for x in lines):
            continue
        counts["filed"] += 1
        if issue["state"] == "open":
            counts["open"] += 1
        elif issue.get("state_reason") in ("not_planned", "duplicate"):
            counts["wontfix"] += 1
        else:
            counts["fixed"] += 1
    mark = "≥" if short else ""
    return [f"{mark}{counts[k]}" for k in ("filed", "fixed", "wontfix", "open")]


# --- report ---


def blocks_by_hook(repo, files, refusals):
    """{hook: Counter(reason)}. A JSON deny names no hook: it goes to the one
    hook whose files hold the reason's opening words."""
    sources = {
        name: "".join((repo / f).read_text(errors="replace") for f in paths)
        for name, paths in files.items()
    }
    reasons = defaultdict(Counter)
    for hook, reason, command in refusals.values():
        if hook:
            name = Path(hook.split()[-1]).name
        else:
            holders = [n for n, text in sources.items() if reason[:24] in text]
            name = holders[0] if len(holders) == 1 else UNNAMED
        reasons[name][normalize(reason, command)] += 1
    return reasons


def report(repo, projects, since, until):
    any_record, refusals, runs = read_transcripts(projects, since, until)
    if not any_record:
        print(
            f"harness-cost: no transcript records from {since} to {until}; "
            "nothing to report."
        )
        return 1
    hooks = registered_hooks(repo)
    files = {name: hook_files(repo, name, hooks) for name in hooks}
    reasons = blocks_by_hook(repo, files, refusals)
    log = commits(repo, since, until)
    entries = friction_entries(repo, since, until)
    issues, short = search_issues(repo, since, until)

    def spent(paths):
        total, fixes = touching(log, paths)
        return f"{total} ({fixes})"

    rows = []
    for name in sorted(set(hooks) | set(reasons)):
        refuses = "PreToolUse" in hooks.get(name, ()) or name in reasons
        blocks = sum(reasons.get(name, {}).values()) if refuses else "-"
        cost = spent(files[name]) if name in files else "-"
        friction = naming(entries, Path(name).stem)
        rows.append([name, "hook", blocks, *["-"] * 5, cost, friction])
    for name in dict.fromkeys([*AUDIT_NAMES, *EXTRA_AUDITS]):
        cells = outcomes(issues, short, name)
        cost, friction = spent([f"{name}/"]), naming(entries, name)
        rows.append([name, "audit", "-", runs[name], *cells, cost, friction])
    quiet = 0
    for label, path in gate_suites(repo).items():
        friction = naming(entries, Path(label).name)
        if touching(log, [path])[1] or friction:
            rows.append([label, "gate", *["-"] * 6, spent([path]), friction])
        else:
            quiet += 1

    print(f"# Harness cost, {since} to {until}\n")
    for row in [COLUMNS, ["---"] * len(COLUMNS), *rows]:
        print("| " + " | ".join(str(c) for c in row) + " |")
    print(f"\n{quiet} gate suites had no fix commit and no friction entry: not listed.")
    print(
        "Blocks are PreToolUse refusals; a Stop hook's holds are not counted. "
        'Tickets are issues created in the window whose "Filed from" line names '
        "the audit."
    )
    if issues is None:
        print(f"GitHub ticket counts unavailable: {short}")
    elif short:
        print(f"GitHub ticket counts are partial: {short}")
    print("\n## Top block reasons")
    for name in sorted(reasons, key=lambda n: -sum(reasons[n].values())):
        print(f"\n{name}")
        for reason, count in reasons[name].most_common(TOP_REASONS):
            print(f"- {count} × {reason}")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    day = datetime.date.fromisoformat
    today = datetime.datetime.now(datetime.UTC).date()
    parser.add_argument("--since", type=day, required=True)
    parser.add_argument("--until", type=day, default=today)
    parser.add_argument("--repo", type=Path, default=ROOT)
    projects = Path.home() / ".claude" / "projects"
    parser.add_argument("--projects", type=Path, default=projects)
    args = parser.parse_args(argv)
    try:
        return report(args.repo, args.projects, args.since, args.until)
    except (HarnessError, OSError, ValueError) as exc:
        print(f"harness-cost: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

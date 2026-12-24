#!/usr/bin/env python3
"""The mechanical half of the session-retro skill (#2444).

`render <session>` writes one session's whole transcript, the sub-agents'
included, as one readable file: every record a person or a model wrote into the
session, long tool inputs, results and injected text cut to their head with the
full length beside it. `<session>` is a session id or a `.jsonl` path. `L<n>` is
the record's line in its transcript, for reading a cut one whole. It prints the
session's cwd, the sub-agent and unreadable-line counts and the output's length.

`log` appends one tagged line to the skills repo's
`docs/agents/friction-log.md`, the one log the weekly retro reads, naming the
repo `--repo` audited, and writes nothing else (#2541).
"""

import argparse
import json
import os
import subprocess
import sys
from datetime import date
from pathlib import Path

PROJECTS = Path.home() / ".claude" / "projects"
OUT_DIR = Path.home() / ".cache" / "session-retro"
LOG = Path("docs") / "agents" / "friction-log.md"
CATEGORIES = (
    "navigation-pointers",
    "automated-checks",
    "coding-standards",
    "instruction-size",
    "tool-economy",
    "no-op-instructions",
    "information-access",
)
CUT = 600


class Refused(Exception):
    pass


def cut(value):
    text = value if isinstance(value, str) else json.dumps(value)
    return text if len(text) <= CUT else f"{text[:CUT]} … [{len(text)} chars]"


def blocks(record):
    """(label, text) per thing this record put into the session."""
    kind = record.get("type")
    if kind == "attachment":
        attachment = record.get("attachment") or {}
        yield f"ATTACHMENT {attachment.get('type')}", cut(attachment)
        return
    if kind == "system":
        yield f"SYSTEM {record.get('subtype')}", cut(record.get("content") or record)
        return
    if kind not in ("user", "assistant"):
        return  # bookkeeping, and api-request copies of turns already here
    content = (record.get("message") or {}).get("content")
    if isinstance(content, str):
        content = [{"type": "text", "text": content}]
    for block in content or []:
        match block.get("type"):
            case "text":
                text = block.get("text", "")
                yield kind.upper(), cut(text) if record.get("isMeta") else text
            case "thinking":
                if block.get("thinking"):
                    yield "THINKING", cut(block["thinking"])
            case "tool_use":
                yield f"TOOL {block.get('name')}", cut(block.get("input"))
            case "tool_result":
                flag = " ERROR" if block.get("is_error") else ""
                yield f"RESULT{flag}", cut(block.get("content"))
            case other:
                yield f"{kind.upper()} {other}", cut(block)


def read(path):
    """(rendered lines, turns, unreadable lines, first cwd) of one transcript."""
    lines, turns, bad, cwd = [], 0, 0, None
    for number, line in enumerate(path.read_text(errors="replace").splitlines(), 1):
        try:
            record = json.loads(line)
            found = list(blocks(record))
        except (ValueError, AttributeError):
            bad += 1
            continue
        cwd = cwd or record.get("cwd")
        turns += record.get("type") in ("user", "assistant")
        lines += [f"L{number} {label}: {text}" for label, text in found]
    return lines, turns, bad, cwd


def find(session, projects):
    if session.endswith(".jsonl"):
        found = [Path(session)] if Path(session).is_file() else []
    else:
        found = sorted(projects.glob(f"*/{session}.jsonl"))
    if len(found) != 1:
        names = "".join(f"\n  {path}" for path in found)
        raise Refused(
            f"no transcript for {session!r} under {projects}"
            if not found
            else f"{session!r} names several transcripts, pass one:{names}"
        )
    return found[0]


def agent_heading(path):
    try:
        meta = json.loads(path.with_suffix(".meta.json").read_text())
        return f"{meta.get('agentType')}: {meta.get('description')}"
    except (OSError, ValueError, AttributeError):
        return "unknown agent (no readable meta.json)"


def render(args):
    main_path = find(args.session, args.projects)
    lines, turns, bad, cwd = read(main_path)
    if not turns:
        raise Refused(f"no turns in {main_path}: nothing to review")
    out = [f"# Session {main_path}", *lines]
    agents = sorted((main_path.with_suffix("") / "subagents").rglob("agent-*.jsonl"))
    for path in agents:
        sub_lines, _, sub_bad, _ = read(path)
        bad += sub_bad
        out += [f"\n## Sub-agent {agent_heading(path)}\n{path}", *sub_lines]
    target = args.out or OUT_DIR / f"{main_path.stem}.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    text = "\n".join(out) + "\n"
    target.write_text(text)
    print(f"cwd: {cwd}")
    print(f"sub-agents: {len(agents)}")
    print(f"unreadable lines: {bad}")
    print(f"rendered: {target} ({len(text.splitlines())} lines)")


def git(repo, *args):
    # A leaked GIT_DIR (a hook's) would point `-C` at another repo; the
    # GIT_CONFIG_* variables choose config files, not the repo, and stay.
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("GIT_") or k.startswith("GIT_CONFIG_")
    }
    cmd = ["git", "-C", str(repo), *args]
    return subprocess.run(cmd, capture_output=True, text=True, env=env)


def primary_checkout(repo):
    # A worker's worktree is removed once it merges; its primary checkout stays.
    path = str(repo)
    if not repo.exists():
        path = path.partition("/.claude/worktrees/")[0]
    listed = git(path, "worktree", "list", "--porcelain")
    if listed.returncode != 0:
        raise Refused(f"{repo} is not a git repository: {listed.stderr.strip()}")
    return Path(listed.stdout.splitlines()[0].removeprefix("worktree "))


def repo_name(root):
    """The name `origin` gives the repo, which its folder need not share."""
    url = git(root, "remote", "get-url", "origin")
    name = url.stdout.strip().rstrip("/").removesuffix(".git")
    return name.replace(":", "/").rsplit("/", 1)[-1] or root.name


def skills_log():
    """The log every line goes to: the skills repo's, wherever `--repo` points.

    The skills repo is the one holding this script. `SESSION_RETRO_SKILLS`
    stands in for it so a test never touches the real log."""
    here = Path(os.environ.get("SESSION_RETRO_SKILLS") or Path(__file__).parent)
    return primary_checkout(here) / LOG


def log(args):
    what = " ".join(args.what.split()).rstrip(".")
    cost = " ".join(args.cost.split()).rstrip(".")
    if not what or not cost:
        raise Refused("--what and --cost must each say something")
    root = primary_checkout(args.repo)
    path = skills_log()
    text = path.read_text() if path.exists() else "# Friction log\n\n"
    if not text.endswith("\n"):
        text += "\n"
    line = (
        f"- {date.today()}, {repo_name(root)}: [{args.category}] {what}. Cost: {cost}."
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"{text}{line}\n")
    print(f"{path}: {line}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(required=True)
    p = commands.add_parser("render")
    p.add_argument("session")
    p.add_argument("--projects", type=Path, default=PROJECTS)
    p.add_argument("--out", type=Path)
    p.set_defaults(run=render)
    p = commands.add_parser("log")
    p.add_argument("--repo", type=Path, required=True)
    p.add_argument("--category", choices=CATEGORIES, required=True)
    p.add_argument("--what", required=True)
    p.add_argument("--cost", required=True)
    p.set_defaults(run=log)
    args = parser.parse_args(argv)
    try:
        args.run(args)
    except Refused as why:
        print(f"retro: {why}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

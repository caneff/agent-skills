#!/usr/bin/env python3
"""Audit ~/.agents/skills: which model-invocable skills cost context but go unused.

Cross-references each skill's frontmatter (model-invocable?) against the last time
it was used in a Claude Code or `agy` (Antigravity) transcript. Prints a table plus a numbered list of
stale model-invocable skills. Staleness is a signal, not a verdict — "unused" is
not "useless" (read-the-damn-docs fires only when you hit an unfamiliar API), so
the list is yours to pick from. Re-run with `--flip <nums> --skills-dir
<workspace>` to flip the ones you actually call by hand to
`disable-model-invocation: true` (keeps /slash, drops them from the context
window). The flip is written in that workspace only, and ships from there.
"""

import argparse
import json
import re
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "common"))
import agy_session
import agy_transcript

SKILLS_DIR = str(Path("~/.agents/skills").expanduser())
LOGS_DIR = Path("~/.claude/projects").expanduser()
LOGS_PATTERN = "**/*.jsonl"  # recurse: subagent logs nest deeper
AGY_LOGS_DIR = Path.home() / agy_session.BRAIN
# One per conversation, a subagent's included.
AGY_LOGS_PATTERN = "*/.system_generated/logs/transcript.jsonl"
AGY_SLASH_RE = re.compile(r"The path to the skill file is:\n(.+/SKILL\.md)")


def _visible_glob(base, pattern):
    """`glob.glob`'s rule on `Path.glob`: a dot-named file or directory is skipped."""
    for found in Path(base).glob(pattern):
        if not any(part.startswith(".") for part in found.relative_to(base).parts):
            yield found


@dataclass
class Skill:
    name: str
    path: str
    model_invocable: bool
    last_used: datetime | None
    age_days: int | None
    stale: bool

    @classmethod
    def make(cls, name, path, model_invocable, last_used, now, stale_days):
        age_days = (now - last_used).days if last_used else None
        stale = bool(model_invocable and (age_days is None or age_days > stale_days))
        return cls(name, path, model_invocable, last_used, age_days, stale)


def parse_frontmatter(text):
    # Leading ---...--- block, one `key: value` per line. Split on the FIRST
    # colon so a value keeps any later colons (a description often has one).
    fm, seen = {}, 0
    for line in text.splitlines():
        if line.strip() == "---":
            seen += 1
            if seen == 2:
                break
            continue
        if seen == 1 and ":" in line:
            k, v = line.split(":", 1)
            fm[k.strip()] = v.strip()
    return fm


def add_flag(text):
    """Add `disable-model-invocation: true` to the frontmatter. Idempotent.

    Returns (new_text, changed). Inserts right after the opening `---` fence.
    If the flag is already present in the frontmatter, returns the text
    unchanged.
    """
    lines = text.splitlines(keepends=True)
    # Locate the frontmatter block: the first two `---` fence lines.
    fences = [i for i, ln in enumerate(lines) if ln.strip() == "---"]
    if len(fences) < 2:
        raise ValueError("no frontmatter block")
    top, bot = fences[0], fences[1]
    for ln in lines[top + 1 : bot]:
        if ln.split(":", 1)[0].strip() == "disable-model-invocation":
            return text, False
    lines.insert(top + 1, "disable-model-invocation: true\n")
    return "".join(lines), True


def flip_skill(path):
    path = Path(path)
    new, changed = add_flag(path.read_text(encoding="utf-8"))
    if changed:
        path.write_text(new, encoding="utf-8")
    return changed


SKILL_RE = re.compile(r'"skill":"([^"]+)"')
TS_RE = re.compile(r'"timestamp":"([^"]+)"')


def parse_args(argv):
    """Return (stale_days, flip_nums, skills_dir); the last two are None when
    --flip is absent. --flip with no workspace to write in exits 2, as does one
    that names the live tree (`SKILLS_DIR`) or no folder."""
    parser = argparse.ArgumentParser()
    parser.add_argument("stale_days", nargs="?", type=int, default=45)
    parser.add_argument("--flip")
    parser.add_argument(
        "--skills-dir",
        help="the code-lane workspace of the skills repo --flip writes in",
    )
    args = parser.parse_args(argv)
    if not args.flip:
        return args.stale_days, None, None
    if not args.skills_dir:
        parser.error("--flip needs --skills-dir <workspace>")
    named = Path(args.skills_dir)
    if not named.is_dir():
        parser.error(f"--skills-dir {named}: no such folder")
    if named.resolve() == Path(SKILLS_DIR).resolve():
        parser.error(
            f"--skills-dir {named} is the live skills tree; name a workspace's own copy"
        )
    flip_nums = [int(x) for x in args.flip.split(",") if x.strip()]
    return args.stale_days, flip_nums, str(named)


def scan_skills(skills_dir):
    """Return (paths, model_invocable) dicts keyed by skill name."""
    paths, model_inv = {}, {}
    for sk in _visible_glob(skills_dir, "*/SKILL.md"):
        with sk.open(encoding="utf-8", errors="replace") as f:
            fm = parse_frontmatter(f.read())
        name = fm.get("name") or sk.parent.name
        model_inv[name] = fm.get("disable-model-invocation", "").lower() != "true"
        paths[name] = str(sk)
    return paths, model_inv


def parse_log_line(line, known):
    """Yield (skill name, timestamp) for each known skill a log line names."""
    if '"skill":"' not in line:
        return
    m = TS_RE.search(line)
    if not m:
        return
    try:
        ts = datetime.fromisoformat(m.group(1).replace("Z", "+00:00"))
    except ValueError:
        return
    for name in SKILL_RE.findall(line):
        if name in known:
            yield name, ts


def last_used_by_skill(logs_dir, known):
    """Return (last, read): each known skill name's newest timestamp across the
    logs, and how many logs were read."""
    last, read = {}, 0
    for log in _visible_glob(logs_dir, LOGS_PATTERN):
        read += 1
        with log.open(encoding="utf-8", errors="replace") as f:
            for line in f:
                for name, ts in parse_log_line(line, known):
                    if name not in last or ts > last[name]:
                        last[name] = ts
    return last, read


def parse_agy_log(text):
    """Yield (SKILL.md path, timestamp) for each skill use in one `agy` transcript:
    a slash command, which names the file in the user's message, or a `read_file`
    of it. A transcript of another shape raises rather than yield nothing."""
    steps = [json.loads(line) for line in text.splitlines() if line.strip()]
    agy_transcript.tool_calls(steps)  # refuses a transcript whose calls moved
    for step in steps:
        paths = []
        if (step.get("source"), step.get("type")) == ("USER_EXPLICIT", "USER_INPUT"):
            paths = AGY_SLASH_RE.findall(step.get("content", ""))
        for call in step.get("tool_calls") or []:
            if call.get("name") == "read_file":
                # agy stores each argument value as a JSON-encoded string
                args = call["args"]
                if not isinstance(args, dict):
                    raise AttributeError("a tool call's args are not an object")
                paths.append(json.loads(args["Path"]))
        for path in paths:
            if path.endswith("/SKILL.md"):
                stamp = str(step.get("created_at")).replace("Z", "+00:00")
                ts = datetime.fromisoformat(stamp)
                if ts.tzinfo is None:
                    raise ValueError(f"a timestamp with no UTC offset: {stamp}")
                yield path, ts


def last_used_in_agy(logs, skill_paths):
    """Return (last, unread): each skill's newest use across the `agy` transcripts
    `logs`, and (transcript, cause) for each that could not be read. A path counts only when it
    is the skill's own file, so a workspace's copy of one does not."""
    names = {Path(p).resolve(): n for n, p in skill_paths.items()}
    last, unread = {}, []
    for log in logs:
        try:
            uses = list(
                parse_agy_log(log.read_text(encoding="utf-8", errors="replace"))
            )
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            unread.append((log, f"{type(e).__name__}: {e}"))
            continue
        for path, ts in uses:
            name = names.get(Path(path).resolve())
            if name and (name not in last or ts > last[name]):
                last[name] = ts
    return last, unread


def build_rows(paths, model_inv, last, now, stale_days):
    """Skill rows: model-invocable first, then never-used, then oldest."""
    rows = [
        Skill.make(n, paths[n], mi, last.get(n), now, stale_days)
        for n, mi in model_inv.items()
    ]
    rows.sort(
        key=lambda r: (
            r.model_invocable is False,
            -(r.age_days if r.age_days is not None else 10**6),
        )
    )
    return rows


def workspace_file(skill_path, skills_dir):
    """The copy under `skills_dir` of the live tree's `skill_path`. Raises
    ValueError, so nothing is written, when the workspace lacks it or it
    resolves outside the workspace."""
    relative = Path(skill_path).relative_to(SKILLS_DIR)
    target = Path(skills_dir, relative)
    if not target.is_file():
        raise ValueError(f"no {relative} in {skills_dir}")
    if not target.resolve().is_relative_to(Path(skills_dir).resolve()):
        raise ValueError(f"{target} points outside {skills_dir}")
    return target


def flip_picked(targets, flip_nums, skills_dir):
    """Flip the numbered stale skills in `skills_dir` and print what happened
    to each. False when a pick is out of range or its skill could not be
    flipped there."""
    ok = True
    for n in flip_nums:
        if not 1 <= n <= len(targets):
            print(f"  {n}: out of range (1–{len(targets)}) — skipped")
            ok = False
            continue
        skill = targets[n - 1]
        try:
            did = flip_skill(workspace_file(skill.path, skills_dir))
        except ValueError as e:
            print(f"  {n}. {skill.name}: NOT flipped: {e}")
            ok = False
            continue
        print(
            f"  {n}. {skill.name}: {'flipped to slash-only' if did else 'already slash-only'}"
        )
    print(
        f"\nCommit and ship the flips in {skills_dir} through the code lane. "
        f"This report reads {SKILLS_DIR}, so it lists them until they merge."
    )
    return ok


def _when(r):
    return r.last_used.strftime("%Y-%m-%d") if r.last_used else "NEVER"


def print_table(rows, stale_days):
    model_ct = sum(1 for r in rows if r.model_invocable)
    print(
        f"\nSkills in {SKILLS_DIR}: {len(rows)}  |  model-invocable (cost context): {model_ct}"
    )
    print(f"Stale threshold: >{stale_days} days\n")
    print(f"  {'SKILL':<34} {'INVOKE':<11} {'LAST USED':<11} {'AGE':<9}")
    print("  " + "-" * 62)
    for r in rows:
        inv = "model" if r.model_invocable else "slash-only"
        ago = f"{r.age_days}d ago" if r.age_days is not None else "—"
        print(f"  {r.name:<34} {inv:<11} {_when(r):<11} {ago:<9}")


def print_stale_list(targets, stale_days):
    print(
        f"\n{len(targets)} model-invocable skill(s) unused >{stale_days}d. "
        "Unused ≠ useless — pick the ones you call by hand, leave the rest:"
    )
    for idx, r in enumerate(targets, 1):
        print(f"  {idx:>2}. {r.name:<34} last used {_when(r)}")
    days_arg = "" if stale_days == 45 else f"{stale_days} "
    print(
        f"\nTo flip: uv run --no-project python {Path(__file__).resolve()} {days_arg}--flip <nums> --skills-dir <workspace>   e.g. --flip 1,3"
    )


def main(argv=None):
    stale_days, flip_nums, skills_dir = parse_args(
        sys.argv[1:] if argv is None else argv
    )
    paths, model_inv = scan_skills(SKILLS_DIR)
    last, claude_count = last_used_by_skill(LOGS_DIR, model_inv)
    agy_logs = sorted(AGY_LOGS_DIR.glob(AGY_LOGS_PATTERN))
    agy_last, unread = last_used_in_agy(agy_logs, paths)
    for name, ts in agy_last.items():
        last[name] = max(ts, last.get(name, ts))
    rows = build_rows(paths, model_inv, last, datetime.now(UTC), stale_days)
    # Stale candidates, in the stable sorted order the numbered list references.
    targets = [r for r in rows if r.stale]
    if flip_nums is not None:
        return 0 if flip_picked(targets, flip_nums, skills_dir) else 1
    print(
        f"\nTranscripts read: {claude_count} Claude Code, {len(agy_logs) - len(unread)} agy"
    )
    for log, cause in unread:
        print(f"  UNREAD (their skill use is not counted): {log}: {cause}")
    print_table(rows, stale_days)
    print_stale_list(targets, stale_days)
    return 0


if __name__ == "__main__":
    sys.exit(main())

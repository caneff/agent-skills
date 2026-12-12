#!/usr/bin/env python3
"""PreToolUse hook on Bash (#2397): a subagent's permission prompt does not
say which slice is asking, so answer `ask` with a reason that does.

Reads the event on stdin. A call with no `agent_id` is the main session's and
gets no output. A subagent's command is matched against the `Bash(...)` rules
of `permissions.ask` in ~/.claude/settings.json, by the grammar of
code.claude.com/docs/en/permissions: `*` is any text, a trailing ` *` (or
`:*`) that is the only wildcard also matches the bare command, and a rule
applies when the whole command or any subcommand matches it, past leading
assignments and wrappers. The shell reading is block-footguns.py's.

On a match the reason names the run-file clump whose `agent` is the agent id
(its tickets and run id), else the agent id. The answer is never `allow`.
Anything unreadable (the event, the settings, a run file when no other run
file has the clump) prints nothing and leaves Claude's own ask to apply.
"""

import importlib.util
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "implement-spec"))
import runfile


def shell_reader():
    """block-footguns.py as a module; its name is not an identifier."""
    spec = importlib.util.spec_from_file_location(
        "footguns", HERE / "block-footguns.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def candidates(command):
    """The texts an ask rule is matched against."""
    shell = shell_reader()
    scan = shell.strip_heredocs(command)
    yield scan.strip()
    for words, _, _, _ in shell.scan_commands(scan):
        yield " ".join(words)
        yield " ".join(shell.strip_prefix(words))


def rule_regex(rule):
    """The regex of one `Bash(...)` rule's inner text."""
    if rule.endswith(":*"):
        rule = rule[:-2] + " *"
    tail = ""
    if rule.endswith(" *") and rule.count("*") == 1:
        rule, tail = rule[:-2], "(?: .*)?"
    body = ".*".join(re.escape(part) for part in rule.split("*"))
    return re.compile(body + tail, re.DOTALL)


def matched_rule(command):
    """The first ask rule `command` matches, or None."""
    settings = json.loads((Path.home() / ".claude" / "settings.json").read_text())
    ask = settings["permissions"]["ask"]
    if not isinstance(ask, list):
        raise TypeError("permissions.ask is not a list")
    texts = list(candidates(command))
    for entry in ask:
        found = re.fullmatch(r"Bash\((.*)\)", entry, re.DOTALL)
        if found and any(map(rule_regex(found[1]).fullmatch, texts)):
            return entry
    return None


def slice_names(agent_id):
    """`slice #<tickets> of run <id>` for every clump `agent_id` holds. Raises
    when none is found and some run file could not be read, since the clump
    may be in that one."""
    names, unread = [], None
    for path in sorted(Path(runfile.cache_root(runfile.env_root())).glob("*.json")):
        try:
            data = json.loads(path.read_text())
            # The cache also holds lists and other records beside run files.
            if not (isinstance(data, dict) and "clumps" in data):
                continue
            run = runfile.load(path.stem, runfile.env_root())
        except (OSError, ValueError, runfile.RunFileError) as exc:
            unread = exc
            continue
        for clump in run["clumps"]:
            if clump["agent"] == agent_id:
                tickets = " ".join(f"#{n}" for n in clump["tickets"])
                names.append(f"slice {tickets} of run {run['run_id']}")
    if not names and unread:
        raise unread
    return names


def main():
    event = json.load(sys.stdin)
    agent_id = event.get("agent_id")
    if not agent_id:
        return
    rule = matched_rule(event["tool_input"]["command"])
    if rule is None:
        return
    names = slice_names(agent_id)
    who = ", ".join(names) or f"subagent {agent_id} (no run-file clump has it)"
    reason = f"Asked by {who}. The command matches the ask rule {rule}."
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "ask",
                    "permissionDecisionReason": reason,
                }
            }
        )
    )


if __name__ == "__main__":
    main()

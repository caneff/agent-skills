#!/usr/bin/env python3
"""Print how many agents are working on the box, for `witness-check.sh`'s
bound (SKILL.md § 4 *The bound*). The count is
`implement-spec/agents.py`'s `count_working_herdr_agents`: working panes plus
the `claude` pids no pane resolves to; idle and done panes are not counted.
Exit 1, with the reason on stderr, when the count cannot be taken."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "implement-spec"))
import agents

try:
    working, unlisted = agents.count_working_herdr_agents()
except agents.AgentError as exc:
    print(exc, file=sys.stderr)
    sys.exit(1)
print(working + unlisted)

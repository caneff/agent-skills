#!/usr/bin/env python3
"""Print the box's headroom under the agent cap, for `witness-check.sh`'s
bound (SKILL.md § 4 *The bound*): `PROCESS_CAP` less the agents
`count_working_herdr_agents` counts, both `implement-spec/agents.py`'s.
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
print(max(agents.PROCESS_CAP - working - unlisted, 0))

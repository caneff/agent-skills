#!/usr/bin/env python3
"""Print the box's headroom under the agent cap, for `witness-check.sh`'s
bound (witness.md *The bound*): `PROCESS_CAP` less the agents
`count_working_herdr_agents` counts, `implement-spec/box_caps.py`'s and
`implement-spec/agents.py`'s.
Exit 1, with the reason on stderr, when the count cannot be taken."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "implement-spec"))
import agents
import box_caps

try:
    working, unlisted = agents.count_working_herdr_agents()
except agents.AgentError as exc:
    print(exc, file=sys.stderr)
    sys.exit(1)
print(max(box_caps.PROCESS_CAP - working - unlisted, 0))

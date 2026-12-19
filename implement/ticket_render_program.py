"""Finds `implement/SKILL.md`'s ticket read: the jq program that renders a ticket and its comments.

`gh issue view ... --json body,comments --jq '<program>'`: the program runs to the closing quote,
which ends the last line of the snippet. The suites that run the skill's own program, rather than
a copy of it, take it from here (`implement/ticket_comment_render_test.py`,
`drain/drain_testlib.py`), and so does `multi-axis-code-review/review_launch.py`.
"""

import re

FETCH_RE = re.compile(r"--json body,comments --jq '(?P<program>.*?)'\n", re.DOTALL)

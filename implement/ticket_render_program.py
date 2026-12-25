"""Finds `implement/SKILL.md`'s ticket read: the jq program that renders a ticket and its comments.

The program runs to the closing quote that ends the snippet's last line. Suites
and `multi-axis-code-review/review_launch.py` take it from here so they run the
skill's own program, never a copy.
"""

import re

FETCH_RE = re.compile(r"--json body,comments --jq '(?P<program>.*?)'\n", re.DOTALL)

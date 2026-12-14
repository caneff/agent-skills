"""`humanizer/references/examples.md` keys its sections on the pattern numbers in
`humanizer/SKILL.md` (#2742); upstream's own validator never reads it."""

import re
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent / "humanizer"


def headings(path, level):
    return re.findall(rf"(?m)^{level} (\d+\. .+)$", (SKILL / path).read_text())


def test_examples_follow_the_patterns():
    patterns = headings("SKILL.md", "###")
    assert patterns
    assert headings("references/examples.md", "##") == patterns

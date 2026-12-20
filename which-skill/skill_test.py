# all.sh: repo-wide (parking or removing any skill can break the router)
"""Tests for `which-skill/SKILL.md`, the router over our own skills. It writes
every skill it names as `/name`; each such name must be a skill directory that
exists and is not parked (`AGENTS.md` § Skill frontmatter). A
name written as a plain word in prose is not read.
"""

import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
ROUTER = ROOT / "which-skill" / "SKILL.md"
# `/name` as a whole token: not a step inside a path or after a `<placeholder>`
NAMED = re.compile(r"(?<![\w.~/>-])/([a-z][a-z0-9-]*)(?![\w/-])")


def split(path):
    match = re.match(r"---\n(.*?)\n---\n(.*)", path.read_text(), re.S)
    assert match is not None, f"{path} must open with frontmatter"
    return yaml.safe_load(match.group(1)), match.group(2)


def problem(name, root):
    """Why the router may not name `name`, or None."""
    path = root / name / "SKILL.md"
    if not path.is_file():
        return "no such skill"
    frontmatter, body = split(path)
    if str(frontmatter.get("description", "")).startswith("Parked: "):
        return "parked (description prefix)"
    if body.lstrip().startswith("> **Parked**"):
        return "parked (banner)"
    return None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (None, "no such skill"),
        ('---\ndescription: "Parked: old"\n---\n', "parked (description prefix)"),
        ("---\ndescription: >-\n  Parked: old\n---\n", "parked (description prefix)"),
        ("---\ndescription: d\n---\n\n> **Parked** — x\n", "parked (banner)"),
        ("---\ndescription: d\ndisable-model-invocation: true\n---\nBody\n", None),
    ],
)
def test_problem_reads_missing_and_parked(tmp_path, text, expected):
    if text is not None:
        (tmp_path / "s").mkdir()
        (tmp_path / "s" / "SKILL.md").write_text(text)
    assert problem("s", tmp_path) == expected


def test_router_is_user_invoked():
    frontmatter, _ = split(ROUTER)
    assert frontmatter["name"] == "which-skill"
    assert frontmatter["disable-model-invocation"] is True


def test_every_skill_it_names_exists_and_is_not_parked():
    names = set(NAMED.findall(split(ROUTER)[1]))
    assert names, "no skill found in the router: the pattern matched nothing"
    bad = {name: problem(name, ROOT) for name in sorted(names)}
    assert {name: why for name, why in bad.items() if why} == {}


def test_no_skill_is_named_without_its_slash():
    """A code span that is one bare word would dodge the check above."""
    spans = re.findall(r"`([^`\n]+)`", split(ROUTER)[1])
    assert [span for span in spans if re.fullmatch(r"[a-z][a-z0-9-]*", span)] == []


def test_the_pattern_reads_every_slash_span_whole():
    """A pattern that reads only some names would leave the rest unchecked."""
    spans = re.findall(r"`(/[^`\n]+)`", split(ROUTER)[1])
    assert spans, "no `/name` span in the router"
    assert [span for span in spans if not NAMED.fullmatch(span)] == []


def test_re_review_start_step_is_routed_and_triggered():
    """`re-review` has a start step; its trigger is in the skill's description
    and the router's `/re-review` line, so a session holding an audit finds it."""
    frontmatter, body = split(ROOT / "re-review" / "SKILL.md")
    assert "start a re-review" in frontmatter["description"]
    assert "## Start a re-review" in body
    line = next(l for l in split(ROUTER)[1].splitlines() if l.startswith("- `/re-review`"))
    assert "start" in line

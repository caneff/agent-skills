# all.sh: repo-wide (parking or removing any skill can break the router)
"""Tests for `which-skill/SKILL.md`, the router over our own skills (and the
one trigger it names that `re-review/SKILL.md` must carry). It writes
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
    """The router's `/re-review` line and the skill's own trigger and rules
    cover the start step, so a session holding an audit finds it."""
    frontmatter, body = split(ROOT / "re-review" / "SKILL.md")
    assert "start a re-review" in frontmatter["description"]
    start = body.split("## Start a re-review")[1].split("\n## ")[0]
    assert "no `Answers:` line" in start
    assert "Commit the note" in start
    assert "Never print the note's body" in start
    lines = split(ROUTER)[1].splitlines()
    router_line = next(x for x in lines if x.startswith("- `/re-review`"))
    assert "start" in router_line


def test_re_review_status_and_rounds_are_routed_and_stated():
    """The skill states the handover round line, the stale-round stop and the
    status command, and the router line names `status`."""
    frontmatter, body = split(ROOT / "re-review" / "SKILL.md")
    assert "re-review status" in frontmatter["description"]
    assert "Round 3 \u00b7 paste into agy" in body
    assert "(round <k>)" in body
    assert "paste is stale, naming" in body
    status = body.split("## Status")[1].split("\n## ")[0]
    assert "reviews nothing" in status
    assert "## Ruled" in status
    lines = split(ROUTER)[1].splitlines()
    router_line = next(x for x in lines if x.startswith("- `/re-review`"))
    assert "status" in router_line

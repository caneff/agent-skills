"""Pins the six skill-prose fixes of #2307 (the 2026-12-06 cold read,
docs/research/2026-12-06-fresh-eyes-skill-prose-cold-read-verified.md).
Each test reads one SKILL.md and asserts the sentence that closes the gap,
scoped to its own section so a phrase elsewhere in the file cannot satisfy it.
"""

import re
from pathlib import Path

ROOT = Path(__file__).absolute().parent.parent


def section(path, heading, level="##"):
    text = (ROOT / path).read_text()
    match = re.search(
        rf"^{re.escape(level)} {re.escape(heading)}\n(.*?)(?=^{re.escape(level)} |\Z)",
        text,
        re.S | re.M,
    )
    assert match, f"{path} has no '{heading}' section"
    return match.group(1)


def test_to_tickets_ends_once_published():
    last = (ROOT / "to-tickets/SKILL.md").read_text().rstrip().splitlines()[-1]
    assert "This skill ends once the tickets are published and verified" in last
    assert "later session" in last


def test_triage_single_issue_verifies_before_recommending():
    body = section("triage/SKILL.md", "Triage a specific issue or PR")
    verify = body.index("**Verify the claim.**")
    recommend = body.index("**Recommend.**")
    assert verify < recommend, "verification must come before the recommendation"


def test_triage_bucket_two_commit_closes_the_issues():
    text = (ROOT / "triage/SKILL.md").read_text()
    bucket = text[text.index("2. **Handle myself now**") :].split("3. **Brief")[0]
    assert "`Closes #<n>`" in bucket


def test_file_ticket_label_has_a_fallback():
    text = (ROOT / "file-ticket/SKILL.md").read_text()
    label = text[text.index("- **Label**") :].split("\n- **")[0]
    assert "/setup-matt-pocock-skills" in label
    assert "canonical" in label


def test_drain_status_repo_short_comes_from_start_step_1():
    opening = " ".join((ROOT / "drain/SKILL.md").read_text().split("\n## ", 1)[0].split())
    assert "`<repo-short>` always comes from Start step 1" in opening


def test_drain_live_layer_default_without_no_go_ruling():
    body = section("drain/SKILL.md", "On completion")
    live = " ".join(body[body.index("**Live layer**") :].split())
    assert "no ruling that a run needs no go" in live
    assert "ask for Chris's go" in live

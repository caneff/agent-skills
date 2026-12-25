"""The merge door of a PR body: `door_refusal` and `merge_refusal` say why
`pr_settle --merge` leaves a PR to Chris. `door_values` and `TWO_WAY` are the
grammar `pr_tail` validates a body against."""

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "implement-spec"))
from frontier import visible

ONE_WAY = "one-way door:"  # opens every `OneWayError` message
DOOR_LINE = re.compile(r"^Door:(.*)$")
TWO_WAY = re.compile(r"\s*two-way\s*(:.*)?")
SPEC_BRANCH = re.compile(r"spec-\d+")


def door_values(body):
    """Values after `Door:` on visible lines, comments stripped."""
    text = re.sub(r"<!--.*?(-->|\Z)", "", body or "", flags=re.DOTALL)
    return [
        m.group(1) for _, ln in visible(text.splitlines()) if (m := DOOR_LINE.match(ln))
    ]


def door_refusal(body):
    """Why the PR body `body` keeps this process from merging, else `None`. Only a
    `Door: two-way` line with no `Door:` line of another value is two-way; a missing
    line is one-way. The reason after the value is prose, and a line in a fence, a
    quote, an indented block or an HTML comment says nothing."""
    values = door_values(body)
    if not values:
        return f"{ONE_WAY} the PR body has no `Door:` line"
    for value in values:
        if not TWO_WAY.fullmatch(value):
            return f"{ONE_WAY} the PR body says `Door:{value.rstrip()}`"
    return None


def merge_refusal(view, merged_prs):
    """Why the settled `view` is not merged by this process, else `None`: its door
    (`door_refusal`), unless its base is a spec integration branch. The integration
    PR itself (head `spec-<p>`) is also refused over a slice PR whose `Door:` line
    is not two-way; a slice with no `Door:` line holds nothing."""
    if SPEC_BRANCH.fullmatch(view.get("baseRefName") or ""):
        return None
    refused = door_refusal(view["body"])
    branch = view.get("headRefName") or ""
    if refused or not SPEC_BRANCH.fullmatch(branch):
        return refused
    held = [
        p["number"]
        for p in merged_prs(branch)
        if door_values(p["body"]) and door_refusal(p["body"])
    ]
    if held:
        slices = ", ".join(f"#{n}" for n in held)
        return (
            f"{ONE_WAY} the PR body says `Door: two-way`, but slice PR {slices} "
            f"merged into {branch} did not"
        )
    return None

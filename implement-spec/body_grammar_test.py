"""Tests for `body_grammar`, the ticket body's Markdown grammar: fences,
quotation, sections and the `Blocked by` declaration.
"""

import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import frontier as F

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))

from frontier_testlib import (
    issue,
    no_settle_pause,  # noqa: F401 (autouse)
    numbers,
    read,
)


def test_an_inline_blocked_by_line_names_blockers():
    # `docs/agents/issue-tracker.md`: a `Blocked by: #<n>, #<n>` line at the
    # top of the body, which is what /wayfinder children carry.
    body = "Part of #500\n\nBlocked by: #7, #8\n\nSome prose.\n"
    got = read([issue(1, body=body)], states={7: "closed", 8: "open"})
    assert numbers(got["blocked"]) == [1], got
    assert got["blocked"][0]["blockers"] == [8], got


def test_a_bold_inline_blocked_by_line_is_the_same_form():
    # `to-tickets`'s local ticket template writes `**Blocked by:** ...`.
    body = "**Blocked by:** None — can start immediately.\n"
    got = read([issue(1, body=body)])
    assert numbers(got["unblocked"]) == [1], got


def test_a_closing_bold_marker_is_not_part_of_the_answer():
    # `**Blocked by**: None` puts the colon outside the markers; the answer
    # is what follows them, not `*: None`.
    got = read([issue(1, body="**Blocked by**: None — can start immediately.\n")])
    assert numbers(got["unblocked"]) == [1], got


def test_an_inline_line_reaches_only_to_its_end():
    body = "Blocked by: None — can start immediately.\n\nRelated: #7\n"
    got = read([issue(1, body=body)], states={7: "open"})
    assert numbers(got["unblocked"]) == [1], got


def test_an_inline_line_beside_a_section_is_two_declarations():
    body = "Blocked by: #7\n\n## Blocked by\n\nNone.\n"
    got = read([issue(1, body=body)], states={7: "open"})
    assert numbers(got["unresolved"]) == [1], got
    assert "more than once" in got["unresolved"][0]["why"], got


def test_prose_mentioning_a_blocker_mid_sentence_is_not_a_declaration():
    got = read(
        [issue(1, body="This one is blocked by #7, we think.\n")], states={7: "open"}
    )
    assert numbers(got["unblocked"]) == [1], got


def test_an_empty_inline_line_is_unresolved():
    got = read([issue(1, body="**Blocked by:**\n\nmore prose\n")])
    assert numbers(got["unresolved"]) == [1], got


FENCED_TEMPLATE = """The ticket template we emit:

```
## Blocked by

- #7
```

## TL;DR

Ship the thing.
"""


def test_a_fenced_section_is_a_quoted_example_not_a_declaration():
    # to-tickets/SKILL.md carries exactly this fenced template, and any
    # ticket quoting the grammar carries one too. Reading it as a real
    # declaration is the false-ready dispatch this whole reader exists to
    # stop.
    got = read([issue(1, body=FENCED_TEMPLATE)], states={7: "open"})
    assert numbers(got["unblocked"]) == [1], got


def test_a_fenced_inline_example_is_not_a_declaration():
    # In the preamble, where a real inline declaration would count, and
    # tilde-fenced rather than backtick-fenced.
    body = "~~~\nBlocked by: #7\n~~~\n\n## TL;DR\n\nSomething.\n"
    got = read([issue(1, body=body)], states={7: "open"})
    assert numbers(got["unblocked"]) == [1], got


def test_a_real_section_after_a_fenced_example_is_still_read():
    # The fence has to close: swallow the rest of the body and this ticket's
    # own declaration disappears into the quoted example.
    body = "```\n## Blocked by\n\nNone.\n```\n\n## Blocked by\n\n- #7\n"
    got = read([issue(1, body=body)], states={7: "open"})
    assert numbers(got["blocked"]) == [1], got


def test_an_inline_line_counts_only_in_the_preamble():
    # The grammar puts the inline form at the top of the body. Below a
    # heading it is prose about blockers, not the ticket's declaration.
    body = "## TL;DR\n\nSomething.\n\nBlocked by: #7\n"
    got = read([issue(1, body=body)], states={7: "open"})
    assert numbers(got["unblocked"]) == [1], got


def test_a_preamble_inline_line_still_declares():
    body = "Part of #500\n\nBlocked by: None\n\n## TL;DR\n\nSomething.\n"
    got = read([issue(1, body=body)], parents={1: issue(500, labels=())})
    assert numbers(got["unblocked"]) == [1], got


# Four backticks are exactly what you reach for to quote content that itself
# contains a triple-backtick fence — which is what a ticket quoting this
# repo's own grammar doc does. One inner fence line, deliberately an odd
# count: with an even count the heading lands back inside the fence and a
# broken reader looks correct.
LONG_FENCE = "\n".join(
    [
        "````",
        "quoted template, showing a fence:",
        "```",
        "## Blocked by",
        "",
        "- #7",
        "````",
        "",
    ]
)


LONG_TILDE_FENCE = "\n".join(
    [
        "~~~~",
        "quoted template, showing a fence:",
        "~~~",
        "## Blocked by",
        "",
        "- #7",
        "~~~~",
        "",
    ]
)


def test_a_shorter_fence_inside_a_longer_one_does_not_close_it():
    got = read([issue(1, body=LONG_FENCE)], states={7: "open"})
    assert numbers(got["unblocked"]) == [1], got


def test_the_fence_length_rule_is_not_backtick_specific():
    got = read([issue(1, body=LONG_TILDE_FENCE)], states={7: "open"})
    assert numbers(got["unblocked"]) == [1], got


def test_a_fence_closes_only_on_its_own_character():
    # A `~~~` line inside a backtick fence is content. If it were read as a
    # closer, everything after it — the whole quoted template — would come
    # back as this ticket's own declaration.
    body = "```\nquoted template:\n~~~\n\n## Blocked by\n\n- #7\n"
    got = read([issue(1, body=body)], states={7: "open"})
    assert numbers(got["unblocked"]) == [1], got


def test_a_closing_fence_may_not_carry_an_info_string():
    # CommonMark: an opener may be ```python, a closer may not. Reading one
    # as a closer hands the rest of the quotation back as live document.
    body = "```\nquoted example:\n```python\n\n## Blocked by\n\n- #7\n```\n"
    got = read([issue(1, body=body)], states={7: "open"})
    assert numbers(got["unblocked"]) == [1], got


def test_a_longer_run_closes_a_shorter_fence():
    # CommonMark: the closer must be at least as long as the opener, so a
    # longer one still closes. The declaration after it is this ticket's.
    body = "```\nquoted\n`````\n\n## Blocked by\n\n- #7\n"
    got = read([issue(1, body=body)], states={7: "open"})
    assert numbers(got["blocked"]) == [1], got


QUOTED_THEN_REAL = """Evidence, quoting the other ticket:

## Blocked by

- #906

And here is the real declaration appended by the skill:

## Blocked by

None — can start immediately.
"""


def test_two_visible_sections_are_unresolved_not_first_wins():
    got = read([issue(1, body=QUOTED_THEN_REAL)], states={906: "open"})
    assert numbers(got["unresolved"]) == [1], got
    assert got["blocked"] == [] and got["unblocked"] == [], got


def test_the_ambiguity_reason_is_not_the_silence_reason():
    got = read([issue(1, body=QUOTED_THEN_REAL)])
    why = got["unresolved"][0]["why"]
    assert "more than once" in why, why
    assert "states nothing" not in why, why


def test_a_fenced_quotation_beside_one_declaration_is_not_ambiguous():
    body = "```\n## Blocked by\n\n- #906\n```\n\n## Blocked by\n\nNone.\n"
    got = read([issue(1, body=body)], states={906: "open"})
    assert numbers(got["unblocked"]) == [1], got


def test_an_indented_quotation_beside_one_declaration_is_not_ambiguous():
    # Indented four spaces or more is an indented code block, not a heading.
    body = "    ## Blocked by\n\n    - #906\n\n## Blocked by\n\nNone.\n"
    got = read([issue(1, body=body)], states={906: "open"})
    assert numbers(got["unblocked"]) == [1], got


def test_two_inline_lines_in_the_preamble_are_ambiguous():
    body = "Blocked by: #7\nBlocked by: None\n"
    got = read([issue(1, body=body)], states={7: "open"})
    assert numbers(got["unresolved"]) == [1], got
    assert "more than once" in got["unresolved"][0]["why"], got


def test_an_ambiguous_spec_parent_stays_unresolved():
    got = read([issue(1, body=QUOTED_THEN_REAL, labels=("ready-for-agent", "spec"))])
    assert numbers(got["unresolved"]) == [1], got
    assert "more than once" in got["unresolved"][0]["why"], got


@pytest.mark.parametrize(
    "quoted", ["    Blocked by: #7", "\tBlocked by: #7"], ids=["four-spaces", "tab"]
)
def test_an_indented_inline_line_is_a_quotation_not_a_declaration(quoted):
    # Four spaces or a tab is an indented code block. Beside a real inline
    # line it must not make the body ambiguous.
    body = quoted + "\nBlocked by: None\n"
    got = read([issue(1, body=body)], states={7: "open"})
    assert numbers(got["unblocked"]) == [1], (quoted, got)


def test_an_indented_section_after_a_real_one_adds_nothing_to_its_answer():
    # The indent bound kept the quoted heading from counting as a second
    # declaration, but its lines still joined the real section's payload
    # and its `#906` blocked the ticket.
    body = "## Blocked by\n\nNone\n\n    ## Blocked by\n\n    - #906\n"
    got = read([issue(1, body=body)], states={906: "open"})
    assert numbers(got["unblocked"]) == [1], got


def test_a_quoted_line_after_a_real_section_adds_nothing_to_its_answer():
    body = "## Blocked by\n\nNone\n\n> Blocked by: #906\n> - #906\n"
    got = read([issue(1, body=body)], states={906: "open"})
    assert numbers(got["unblocked"]) == [1], got


def test_a_tab_indented_line_after_a_real_section_adds_nothing_to_its_answer():
    body = "## Blocked by\n\nNone\n\n\t- #906\n"
    got = read([issue(1, body=body)], states={906: "open"})
    assert numbers(got["unblocked"]) == [1], got


def test_an_indented_fence_marker_in_a_quotation_does_not_swallow_the_real_declaration():
    # CommonMark reads a four-space-indented ``` as indented code, not a
    # fence opener. A reader that opens a fence on it anyway, with no
    # closer in the quoted block, discards every later line — including the
    # real, unindented declaration.
    body = "Quoting another ticket:\n\n    ```\n    some quoted code\n\n## Blocked by\n\nNone\n"
    got = read([issue(1, body=body)])
    assert numbers(got["unblocked"]) == [1], got


def test_a_tab_indented_fence_marker_in_a_quotation_does_not_swallow_the_real_declaration():
    # Same bug as above, tab rather than four spaces — CommonMark treats a
    # tab the same way (the four-space fixture alone leaves this half of
    # the bound unwitnessed).
    body = "Quoting another ticket:\n\n\t```\n\tsome quoted code\n\n## Blocked by\n\nNone\n"
    got = read([issue(1, body=body)])
    assert numbers(got["unblocked"]) == [1], got


def test_an_indented_closer_does_not_end_an_unindented_fence_early():
    # The closer half of the same bound: CommonMark bounds a closing
    # fence marker the same way as an opener — a 4-space-indented ```
    # inside a real, unindented fence is quoted content, not the closer,
    # so the fence stays open through it and the quoted `## Blocked by`
    # inside stays quoted.
    body = (
        "```\nquoted example:\n    ```\n\n## Blocked by\n\nNone.\n```\n\n"
        "## Blocked by\n\n- #7\n"
    )
    got = read([issue(1, body=body)], states={7: "open"})
    assert numbers(got["blocked"]) == [1], got


# A `#` line indented to column four is a code block in CommonMark, not a
# heading. `visible()` drops a line opening with four spaces or a tab, but not
# one opening with a space and then a tab — the tab still reaches column four.
# That line reaches every reader, so only the shared `HEADING` rule keeps it
# from opening or ending a section: the same body must read the same in all
# three.
def test_heading_rule_allows_three_spaces_and_refuses_four():
    assert F.HEADING.match("   ## Blocked by")
    assert not F.HEADING.match("    ## Blocked by")
    assert not F.HEADING.match("\t## Blocked by")


def test_section_reads_to_next_heading():
    body = "## A\n\none\ntwo\n\n  ## B\n\nthree\n"
    assert (
        F.section(body, re.compile(r"^ {0,3}#{1,6}[ \t]+a[ \t]*$", re.I)) == "one\ntwo"
    )
    assert F.section(body, re.compile(r"^ {0,3}#{1,6}[ \t]+nope$", re.I)) is None


def test_three_readers_agree_on_an_indented_heading():
    import closing_ticket as T
    import closure as C

    code = " \t"  # a space then a tab: column four, and `visible()` keeps it
    body = (
        f"{code}## Include closure\n- decoy\n\n"
        f"{code}## End-to-end seam\n- **Seam**: `decoy`\n\n"
        f"## Blocked by\n\n- #7\n{code}# ends nothing\nmore\n\n"
        f"## Include closure\n\n- None\n{code}# ends nothing\nmore\n\n"
        f"## End-to-end seam\n\n- **Seam**: `make`\n{code}# wrapped\n"
        "- **Blind to**: x\n"
    )
    assert F.visible([f"{code}# x"]) == [(0, f"{code}# x")]
    assert F.blocked_by_section(body) == f"- #7\n{code}# ends nothing\nmore"
    assert C.declaration_section(body) == f"- None\n{code}# ends nothing\nmore"
    assert T.declaration(body) == {"seam": "`make` # wrapped", "blind to": "x"}

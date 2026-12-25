import re

import body_grammar as G
import pytest
from frontier_testlib import (
    issue,
    numbers,
    read,
)


def test_an_inline_blocked_by_line_names_blockers():
    body = "Part of #500\n\nBlocked by: #7, #8\n\nSome prose.\n"
    got = read([issue(1, body=body)], states={7: "closed", 8: "open"})
    assert numbers(got["blocked"]) == [1], got
    assert got["blocked"][0]["blockers"] == [8], got


def test_a_bold_inline_blocked_by_line_is_the_same_form():
    body = "**Blocked by:** None — can start immediately.\n"
    got = read([issue(1, body=body)])
    assert numbers(got["unblocked"]) == [1], got


def test_a_closing_bold_marker_is_not_part_of_the_answer():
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
    got = read([issue(1, body=FENCED_TEMPLATE)], states={7: "open"})
    assert numbers(got["unblocked"]) == [1], got


def test_a_fenced_inline_example_is_not_a_declaration():
    # In the preamble, where a real inline declaration would count, and
    # tilde-fenced rather than backtick-fenced.
    body = "~~~\nBlocked by: #7\n~~~\n\n## TL;DR\n\nSomething.\n"
    got = read([issue(1, body=body)], states={7: "open"})
    assert numbers(got["unblocked"]) == [1], got


def test_a_real_section_after_a_fenced_example_is_still_read():
    body = "```\n## Blocked by\n\nNone.\n```\n\n## Blocked by\n\n- #7\n"
    got = read([issue(1, body=body)], states={7: "open"})
    assert numbers(got["blocked"]) == [1], got


def test_an_inline_line_counts_only_in_the_preamble():
    body = "## TL;DR\n\nSomething.\n\nBlocked by: #7\n"
    got = read([issue(1, body=body)], states={7: "open"})
    assert numbers(got["unblocked"]) == [1], got


def test_a_preamble_inline_line_still_declares():
    body = "Part of #500\n\nBlocked by: None\n\n## TL;DR\n\nSomething.\n"
    got = read([issue(1, body=body)], parents={1: issue(500, labels=())})
    assert numbers(got["unblocked"]) == [1], got


# A four-backtick fence quoting one inner ``` line. Odd count on purpose: with an
# even count the heading lands back inside the fence and a broken reader passes.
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
    body = "```\nquoted template:\n~~~\n\n## Blocked by\n\n- #7\n"
    got = read([issue(1, body=body)], states={7: "open"})
    assert numbers(got["unblocked"]) == [1], got


def test_a_closing_fence_may_not_carry_an_info_string():
    body = "```\nquoted example:\n```python\n\n## Blocked by\n\n- #7\n```\n"
    got = read([issue(1, body=body)], states={7: "open"})
    assert numbers(got["unblocked"]) == [1], got


def test_a_longer_run_closes_a_shorter_fence():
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
    body = quoted + "\nBlocked by: None\n"
    got = read([issue(1, body=body)], states={7: "open"})
    assert numbers(got["unblocked"]) == [1], (quoted, got)


def test_an_indented_section_after_a_real_one_adds_nothing_to_its_answer():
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
    body = "Quoting another ticket:\n\n    ```\n    some quoted code\n\n## Blocked by\n\nNone\n"
    got = read([issue(1, body=body)])
    assert numbers(got["unblocked"]) == [1], got


def test_a_tab_indented_fence_marker_in_a_quotation_does_not_swallow_the_real_declaration():
    body = "Quoting another ticket:\n\n\t```\n\tsome quoted code\n\n## Blocked by\n\nNone\n"
    got = read([issue(1, body=body)])
    assert numbers(got["unblocked"]) == [1], got


def test_an_indented_closer_does_not_end_an_unindented_fence_early():
    body = (
        "```\nquoted example:\n    ```\n\n## Blocked by\n\nNone.\n```\n\n"
        "## Blocked by\n\n- #7\n"
    )
    got = read([issue(1, body=body)], states={7: "open"})
    assert numbers(got["blocked"]) == [1], got


# `visible()` keeps a line opening with a space then a tab, though the tab reaches
# column four (a code block in CommonMark), so only the shared `HEADING` rule stops
# that line opening or ending a section.
def test_heading_rule_allows_three_spaces_and_refuses_four():
    assert G.HEADING.match("   ## Blocked by")
    assert not G.HEADING.match("    ## Blocked by")
    assert not G.HEADING.match("\t## Blocked by")


def test_section_reads_to_next_heading():
    body = "## A\n\none\ntwo\n\n  ## B\n\nthree\n"
    assert (
        G.section(body, re.compile(r"^ {0,3}#{1,6}[ \t]+a[ \t]*$", re.I)) == "one\ntwo"
    )
    assert G.section(body, re.compile(r"^ {0,3}#{1,6}[ \t]+nope$", re.I)) is None


def test_two_readers_agree_on_an_indented_heading():
    import closing_ticket as T

    code = " \t"  # a space then a tab: column four, and `visible()` keeps it
    body = (
        f"{code}## End-to-end seam\n- **Seam**: `decoy`\n\n"
        f"## Blocked by\n\n- #7\n{code}# ends nothing\nmore\n\n"
        f"## End-to-end seam\n\n- **Seam**: `make`\n{code}# wrapped\n"
        "- **Blind to**: x\n"
    )
    assert G.visible([f"{code}# x"]) == [(0, f"{code}# x")]
    assert G.blocked_by_section(body) == f"- #7\n{code}# ends nothing\nmore"
    assert T.declaration(body) == {"seam": "`make` # wrapped", "blind to": "x"}

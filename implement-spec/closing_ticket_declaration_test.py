"""How the closing check reads a repo's seam declaration: what it refuses, and
how much of a key line is the value.
"""
# ruff: noqa: F811  (`repo` is a fixture imported from closing_ticket_testlib)

from pathlib import Path

import closing_ticket as T
import closure
import frontier
import pytest
from closing_ticket_testlib import body, repo  # noqa: F401


def test_a_repo_that_declares_no_seam_is_refused(repo):
    with pytest.raises(T.SeamError) as exc:
        body(repo(agents="# Fixture repo\n"), spec=366, surfaces=[])
    assert "End-to-end seam" in str(exc.value), exc.value


def test_the_exploration_pass_can_supply_a_seam_the_repo_does_not_declare(repo):
    got = body(
        repo(agents="# Fixture repo\n"),
        spec=366,
        surfaces=[],
        seam="`pytest tests/e2e`",
        blind_to="anything the browser draws",
    )
    assert "`pytest tests/e2e`" in got, got
    assert "anything the browser draws" in got, got


def test_a_seam_with_no_blind_spot_is_refused(repo):
    # Naming the seam is necessary and not sufficient: the seam that existed
    # on an earlier spec had diverged from the live editor inside that
    # same spec.
    with pytest.raises(T.SeamError) as exc:
        body(
            repo(
                agents="""# Fixture repo

## End-to-end seam

- **Seam**: `npm run test:e2e`
"""
            ),
            spec=366,
            surfaces=[],
        )
    assert "Blind to" in str(exc.value), exc.value


@pytest.fixture
def refusal(repo):
    def run(agents, **kw):
        with pytest.raises(T.SeamError) as exc:
            T.seam_of(repo(agents=agents), **kw)
        return str(exc.value)

    return run


def test_an_emphasis_only_seam_is_refused_naming_the_seam_and_the_value(refusal):
    got = refusal("# R\n\n## End-to-end seam\n\n- **Seam**:**\n- **Blind to**: x\n")
    assert "Seam" in got and "'**'" in got, got


def test_an_emphasis_only_blind_spot_is_refused_naming_the_blind_spot(refusal):
    got = refusal(
        "# R\n\n## End-to-end seam\n\n- **Seam**: `make e2e`\n- **Blind to**:__\n"
    )
    assert "Blind to" in got and "'__'" in got, got


def test_an_emphasis_only_exploration_value_is_refused_too(refusal):
    got = refusal("# R\n", seam=" * _ ", blind_to="x")
    assert "Seam" in got and "'*" in got, got


def test_any_whitespace_between_emphasis_markers_still_counts_as_only_markers(refusal):
    got = refusal("# R\n", seam="*\n*", blind_to="x")
    assert "Seam" in got and "'*\\n*'" in got, got


def test_a_fenced_example_is_not_a_declaration(repo):
    # The fence rule, as `implement-spec/references/closure.md` states
    # it for the include declaration: a grammar shown inside a fence is
    # an example. `references/closing-ticket.md` shows this very grammar
    # in a fence, so the first repo that pastes the doc would otherwise
    # declare the sample.
    fenced = """# Fixture repo

## End-to-end seam

```
- **Seam**: `npm run test:e2e` over the headless solver bundle
- **Blind to**: the live editor
```
"""
    with pytest.raises(T.SeamError) as exc:
        body(repo(agents=fenced), spec=366, surfaces=[])
    assert "declares no" in str(exc.value), exc.value


def test_an_indented_quotation_is_not_a_declaration():
    # The risk of the bounded fence opener: `unfenced()` now opens a fence
    # only at CommonMark's <=3-space bound, so a 4-space-indented example is
    # no longer hidden by an (incorrect) fence match. `declaration` reads raw
    # `unfenced()` with no `_QUOTED` filter of its own, so without this it
    # reads the quoted example as this doc's real declaration. The heading
    # itself is real and unindented, so the section is found (not `None`,
    # the "no such section" answer) — it just states nothing readable, the
    # same "empty section is silence" shape `or {}` already treats as one.
    text = (
        "## End-to-end seam\n\n- a doc quotes another repo's block:\n\n"
        "    ```\n"
        "    - **Seam**: `npm run test:e2e`\n"
        "    - **Blind to**: the live editor\n"
        "    ```\n"
    )
    assert not T.declaration(text), T.declaration(text)


def test_the_colon_may_sit_inside_the_emphasis(repo):
    # `- **Seam:** x` is as common in the wild as `- **Seam**: x`, and read
    # by the stricter grammar it yields a seam beginning with `**` — silently,
    # into the ticket body.
    got = body(
        repo(
            agents="""# Fixture repo

## End-to-end seam

- **Seam:** `npm run e2e`
- **Blind to:** the live editor
"""
        ),
        spec=366,
        surfaces=[],
    )
    assert "- **Seam**: `npm run e2e`" in got, got
    assert "**Seam**: **" not in got, got


def test_a_colon_inside_the_emphasis_needs_no_space_before_a_code_span(repo):
    # `- **Seam:**`npm run e2e`` is a balanced key followed directly by a
    # code span. The lookahead grammar left the closing `**` in the value.
    got = body(
        repo(
            agents="""# Fixture repo

## End-to-end seam

- **Seam:**`npm run e2e`
- **Blind to:**the live editor
"""
        ),
        spec=366,
        surfaces=[],
    )
    assert "- **Seam**: `npm run e2e`" in got, got
    assert "**Seam**: **" not in got, got


@pytest.mark.parametrize(
    "line",
    [
        "- **Seam**: bash tests/all.sh",
        "- **Seam:** bash tests/all.sh",
        "- **Seam**:**x**",
        "- Seam: plain",
        "* __Blind to__: a thing",
        "- **Seam**:**",
    ],
)
def test_both_readers_parse_a_key_line_as_frontier_does(line):
    # One key-line parser, in `frontier`: a second copy is the drift
    # that was already fixed once. Run the same awkward lines through
    # each reader and compare with `frontier.key_line`, so a copy under
    # any name that parses them differently fails.
    pair = frontier.key_line(line)
    got = T.declaration("## End-to-end seam\n" + line + "\n")
    assert got == ({pair[0]: pair[1]} if pair else {}), (line, got, pair)


def test_the_include_closure_reader_parses_a_key_line_as_frontier_does():
    directive = "- **Directive**: `#include <x>`"
    want = frontier.key_line(directive)[1].strip("`")
    parsed = closure.parse_declaration(
        "## Include closure\n" + directive + "\n- **Generator**: g\n"
    )
    assert parsed.directive == want, parsed


def test_a_root_that_is_not_a_directory_is_not_a_missing_declaration(repo):
    # A typo'd root reported as "this repo declares no seam" sends the
    # operator to edit an `AGENTS.md` that was never the problem.
    with pytest.raises(T.SeamError) as exc:
        body(str(Path(repo(), "no-such-dir")), spec=366, surfaces=[])
    assert "not a directory" in str(exc.value), exc.value
    assert "declares no" not in str(exc.value), exc.value


def test_a_blank_root_is_not_the_current_directory(repo, monkeypatch):
    # An unset `$ROOT` reaches here as "": `Path("")` is `.`, so without the
    # guard the check would read whatever repo the caller happens to sit in.
    monkeypatch.chdir(repo())
    with pytest.raises(T.SeamError) as exc:
        body("", spec=366, surfaces=[])
    assert "not a directory" in str(exc.value), exc.value


def test_an_agents_file_that_is_not_utf8_is_reported_not_raised(repo):
    root = repo(agents=None)
    with Path(root, "AGENTS.md").open("wb") as fh:
        fh.write("## End-to-end seam\n\n- **Seam**: caf\xe9 e2e\n".encode("latin-1"))
    # Decoded leniently rather than crashed on: the run this generates a
    # ticket in is unattended, and a five-frame traceback from `<frozen
    # codecs>` reads as a broken tool, not as a repo with an odd byte.
    with pytest.raises(T.SeamError) as exc:
        body(root, spec=366, surfaces=[])
    assert "Blind to" in str(exc.value), exc.value


def test_the_declaration_outranks_the_exploration_pass(repo):
    # A declaration an inferred value can silently override is not a
    # declaration: a stale exploration result would replace the repo's
    # canonical seam and nothing would say so.
    with pytest.raises(T.SeamError) as exc:
        body(
            repo(),
            spec=366,
            surfaces=[],
            seam="`pytest tests/e2e`",
            blind_to="the browser",
        )
    assert "npm run test:e2e" in str(exc.value), exc.value
    assert "pytest tests/e2e" in str(exc.value), exc.value
    assert "AGENTS.md" in str(exc.value), exc.value


def test_the_exploration_pass_fills_only_what_the_declaration_omits(repo):
    half = """# Fixture repo

## End-to-end seam

- **Seam**: `npm run test:e2e` over the headless solver bundle
"""
    got = body(
        repo(agents=half), spec=366, surfaces=[], blind_to="anything the browser draws"
    )
    assert "`npm run test:e2e` over the headless solver bundle" in got, got
    assert "anything the browser draws" in got, got


def test_an_exploration_value_equal_to_the_declaration_is_not_a_conflict(repo):
    got = body(
        repo(),
        spec=366,
        surfaces=[],
        seam="`npm run test:e2e` over the headless solver bundle",
    )
    assert "`npm run test:e2e` over the headless solver bundle" in got, got


WRAPPED = """# Fixture repo

## End-to-end seam

- **Seam**: `just test`
- **Blind to**: the live app — solve time (`just time`),
  how a link renders, and
  what the share sheet shows
- Notes: not a key of this section
"""


def test_a_wrapped_blind_spot_is_read_whole(repo):
    # A list item wrapped onto indented continuation lines was cut at
    # its first line break, and the closing ticket stated a partial blind
    # spot as the whole one.
    _seam, blind_to = T.seam_of(repo(agents=WRAPPED))
    assert blind_to == (
        "the live app — solve time (`just time`), "
        "how a link renders, and what the share sheet shows"
    ), blind_to


def test_a_wrapped_value_reaches_the_ticket_body(repo):
    got = body(repo(agents=WRAPPED), spec=366, surfaces=[])
    assert "what the share sheet shows" in got, got


def test_a_continuation_indented_four_spaces_is_still_the_value():
    # `visible()` drops a four-space line as quoted material; adjacent to a
    # key line it is that item's continuation, not a quotation.
    text = (
        "## End-to-end seam\n\n- **Seam**: `just test`\n"
        "- **Blind to**: the live app\n"
        "    and how a link renders\n"
    )
    assert T.declaration(text)["blind to"] == "the live app and how a link renders", (
        T.declaration(text)
    )


def test_an_indented_paragraph_after_a_blank_line_is_still_the_value():
    # A loose list item: Markdown keeps a paragraph indented under the item
    # after a blank line inside it, so the blind spot it states is part of
    # the value.
    text = (
        "## End-to-end seam\n\n- **Blind to**: the live app\n\n"
        "  and a later paragraph\n"
    )
    assert T.declaration(text)["blind to"] == "the live app and a later paragraph", (
        T.declaration(text)
    )


def test_a_blank_line_ends_a_key_line_that_is_no_list_item():
    # Markdown's loose paragraph lives inside a list item only: after a
    # blank line, an indented block under a bare key line is a code block,
    # never more of the value.
    text = (
        "## End-to-end seam\n\n**Blind to**: the live app\n\n"
        "    $ bash tests/all.sh   # an example run\n"
    )
    assert T.declaration(text)["blind to"] == "the live app", T.declaration(text)


def test_a_blank_line_then_a_line_at_the_item_depth_ends_the_item():
    text = (
        "## End-to-end seam\n\n- **Blind to**: the live app\n\n"
        "The gate runs the suites.\n"
    )
    assert T.declaration(text)["blind to"] == "the live app", T.declaration(text)


def test_a_declaration_nested_under_a_parent_bullet_still_reads():
    # A key line always ends the item, deeper or not: swallowing it into its
    # parent would turn a present declaration into "declares nothing".
    text = (
        "## End-to-end seam\n\n- Declaration:\n"
        "  - **Seam**: `just test`\n  - **Blind to**: the live app\n"
    )
    got = T.declaration(text)
    assert got["seam"] == "`just test`", got
    assert got["blind to"] == "the live app", got


@pytest.mark.parametrize(
    "after",
    [
        "- Run the gate before merging",
        "> quoted aside",
        "<!-- keep in sync with CI -->",
        "The gate runs the suites.",
    ],
)
def test_a_line_that_does_not_wrap_the_item_is_not_joined(after):
    # Only lines indented deeper than the item continue it: a sibling bullet,
    # a blockquote, a comment or a paragraph at the item's own depth is
    # another block, and joining it states text the author never put in the
    # blind spot.
    text = "## End-to-end seam\n\n- **Blind to**: the live app\n" + after + "\n"
    assert T.declaration(text)["blind to"] == "the live app", after


def test_a_fence_after_the_value_is_not_part_of_it():
    text = (
        "## End-to-end seam\n\n- **Blind to**: the live app\n"
        "  ```\n  echo hi\n  ```\n  and more\n"
    )
    assert T.declaration(text)["blind to"] == "the live app", T.declaration(text)


def test_a_wrapped_value_stops_at_the_next_heading():
    text = (
        "## End-to-end seam\n\n- **Blind to**: the live app\n"
        "## Next\n- **Seam**: elsewhere\n"
    )
    assert T.declaration(text) == {"blind to": "the live app"}, T.declaration(text)

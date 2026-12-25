# ruff: noqa: F811  (`repo` is a fixture imported from closing_ticket_testlib)

from pathlib import Path

import closing_ticket as T
import frontier
import pytest
from closing_ticket_testlib import body, repo  # noqa: F401


def test_a_repo_that_declares_no_seam_is_refused(repo):
    with pytest.raises(T.SeamError) as exc:
        body(repo(agents="# Fixture repo\n"), spec=366, surfaces=[])
    assert "End-to-end seam" in str(exc.value), exc.value


def test_a_flag_can_supply_a_seam_the_repo_does_not_declare(repo):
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


def test_an_emphasis_only_flag_is_refused_too(refusal):
    got = refusal("# R\n", seam=" * _ ", blind_to="x")
    assert "Seam" in got and "'*" in got, got


def test_any_whitespace_between_emphasis_markers_still_counts_as_only_markers(refusal):
    got = refusal("# R\n", seam="*\n*", blind_to="x")
    assert "Seam" in got and "'*\\n*'" in got, got


def test_a_fenced_example_is_not_a_declaration(repo):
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
    text = (
        "## End-to-end seam\n\n- a doc quotes another repo's block:\n\n"
        "    ```\n"
        "    - **Seam**: `npm run test:e2e`\n"
        "    - **Blind to**: the live editor\n"
        "    ```\n"
    )
    assert not T.declaration(text), T.declaration(text)


def test_the_colon_may_sit_inside_the_emphasis(repo):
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
def test_the_declaration_parses_a_key_line_as_frontier_does(line):
    pair = frontier.key_line(line)
    got = T.declaration("## End-to-end seam\n" + line + "\n")
    assert got == ({pair[0]: pair[1]} if pair else {}), (line, got, pair)


def test_a_root_that_is_not_a_directory_is_not_a_missing_declaration(repo):
    with pytest.raises(T.SeamError) as exc:
        body(str(Path(repo(), "no-such-dir")), spec=366, surfaces=[])
    assert "not a directory" in str(exc.value), exc.value
    assert "declares no" not in str(exc.value), exc.value


def test_a_blank_root_is_not_the_current_directory(repo, monkeypatch):
    # An unset `$ROOT` arrives as "", and `Path("")` is `.`.
    monkeypatch.chdir(repo())
    with pytest.raises(T.SeamError) as exc:
        body("", spec=366, surfaces=[])
    assert "not a directory" in str(exc.value), exc.value


def test_an_agents_file_that_is_not_utf8_is_reported_not_raised(repo):
    root = repo(agents=None)
    with Path(root, "AGENTS.md").open("wb") as fh:
        fh.write("## End-to-end seam\n\n- **Seam**: caf\xe9 e2e\n".encode("latin-1"))
    with pytest.raises(T.SeamError) as exc:
        body(root, spec=366, surfaces=[])
    assert "Blind to" in str(exc.value), exc.value


def test_the_declaration_outranks_a_flag(repo):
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


def test_a_flag_fills_only_what_the_declaration_omits(repo):
    half = """# Fixture repo

## End-to-end seam

- **Seam**: `npm run test:e2e` over the headless solver bundle
"""
    got = body(
        repo(agents=half), spec=366, surfaces=[], blind_to="anything the browser draws"
    )
    assert "`npm run test:e2e` over the headless solver bundle" in got, got
    assert "anything the browser draws" in got, got


def test_a_flag_equal_to_the_declaration_is_not_a_conflict(repo):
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
    _seam, blind_to = T.seam_of(repo(agents=WRAPPED))
    assert blind_to == (
        "the live app — solve time (`just time`), "
        "how a link renders, and what the share sheet shows"
    ), blind_to


def test_a_wrapped_value_reaches_the_ticket_body(repo):
    got = body(repo(agents=WRAPPED), spec=366, surfaces=[])
    assert "what the share sheet shows" in got, got


def test_a_continuation_indented_four_spaces_is_still_the_value():
    text = (
        "## End-to-end seam\n\n- **Seam**: `just test`\n"
        "- **Blind to**: the live app\n"
        "    and how a link renders\n"
    )
    assert T.declaration(text)["blind to"] == "the live app and how a link renders", (
        T.declaration(text)
    )


def test_an_indented_paragraph_after_a_blank_line_is_still_the_value():
    text = (
        "## End-to-end seam\n\n- **Blind to**: the live app\n\n"
        "  and a later paragraph\n"
    )
    assert T.declaration(text)["blind to"] == "the live app and a later paragraph", (
        T.declaration(text)
    )


def test_a_blank_line_ends_a_key_line_that_is_no_list_item():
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

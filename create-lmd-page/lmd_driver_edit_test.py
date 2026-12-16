"""`lmd_driver.mjs --edit` changes a puzzle already on LMD (#1720): what the fake LMD receives, and
what the driver reads back. Create mode is `lmd_driver_test.py`; the fake LMD is `lmd_fake.py`.
"""
# ruff: noqa: F811  (`endpoint` and `lmd` are fixtures imported from lmd_fake)

import json
import subprocess

import pytest
from lmd_fake import (  # noqa: F401
    CHANGED,
    DATE_FIELDS,
    DRIVER,
    EDIT_ID,
    FORM_ERROR,
    NEW_IMAGE_ID,
    OLD_HTML,
    PNG,
    PUZZLE_PATH,
    SUBMIT_PATH,
    _assert_refused,
    endpoint,
    lmd,
)

# ---- edit mode (#1720) ----


def run_edit(
    endpoint,
    lmd,
    tmp_path,
    html=OLD_HTML + "<p>New.</p>",
    values=None,
    puzzle_id=EDIT_ID,
    extra=(),
    comment="Test edit.",
):
    """`comment` is the revision comment LMD requires (#2635); None leaves it out of the values."""
    (tmp_path / "page.html").write_text(html, encoding="utf-8")
    args = ["--edit", puzzle_id, "--template", str(tmp_path / "page.html")]
    values = dict(values or {})
    if comment is not None:
        values.setdefault("comment", comment)
    if values:
        (tmp_path / "values.json").write_text(json.dumps(values), encoding="utf-8")
        args += ["--values", str(tmp_path / "values.json")]
    return subprocess.run(
        [
            "node",
            str(DRIVER),
            "--endpoint",
            endpoint,
            "--base-url",
            lmd.base,
            "--timeout-ms",
            "15000",
            *args,
            *extra,
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )


def _edit_posted(lmd):
    """The one edit form posted: all its fields, and the single-valued ones as plain strings."""
    [submit] = lmd.submits
    return submit, {k: v[0] for k, v in submit.items() if len(v) == 1}


def test_edit_replaces_only_the_html_and_sends_every_other_field_as_served(
    endpoint, lmd, tmp_path
):
    result = run_edit(endpoint, lmd, tmp_path)
    assert result.returncode == 0, result.stderr
    submit, one = _edit_posted(lmd)
    assert one["htmlcode_en"] == (OLD_HTML + "<p>New.</p>").replace("\n", "\r\n")
    assert (one["name"], one["code"], one["freetags"], one["dif"]) == (
        "Old Title",
        "OLDCODE",
        "Old Tag",
        "3",
    )
    assert (one["htmlcode"], one["codedescr"], one["codedescr_en"]) == (
        "Rätsel",
        "Zeile 5",
        "Old description.",
    )
    assert [k for k in submit if k.startswith("label_")] == ["label_3"]
    assert one["einstellen"] == "Change"
    assert "Sudoku_JaNein" not in submit
    assert lmd.uploads == []


def test_edit_opens_that_puzzles_edit_form_and_prints_the_id_and_html(
    endpoint, lmd, tmp_path
):
    result = run_edit(endpoint, lmd, tmp_path)
    assert result.returncode == 0, result.stderr
    assert ("GET", f"{SUBMIT_PATH}?id={EDIT_ID}") in lmd.requests
    out = json.loads(result.stdout)
    assert out == {
        "puzzle_id": EDIT_ID,
        "puzzle_url": f"{lmd.base}{PUZZLE_PATH}?id={EDIT_ID}",
        "html": OLD_HTML + "<p>New.</p>",
    }


def test_edit_never_touches_activation_nor_visits_the_puzzle_page(
    endpoint, lmd, tmp_path
):
    lmd.edit_shape = "inactive"  # the only shape with activation fields
    result = run_edit(endpoint, lmd, tmp_path)
    assert result.returncode == 0, result.stderr
    _, one = _edit_posted(lmd)
    # exactly what the form served: a scheduled activation, not the create path's "nein" and emptied dates
    assert one["frei"] == "ja"
    assert [one[k] for k in DATE_FIELDS] == ["06", "11", "2026", "15", "45", "04"]
    assert not any(
        "aktiv" in p.lower() or p.startswith(PUZZLE_PATH) for _, p in lmd.requests
    )


def test_edit_changes_the_optional_fields_it_is_given(endpoint, lmd, tmp_path):
    values = {
        "title": "New Title",
        "code": "987",
        "difficulty": 5,
        "labels": [3, 4],
        "freetags": "Killer (Variant)",
        "codedescr_en": "Column 1.",
    }
    result = run_edit(endpoint, lmd, tmp_path, values=values)
    assert result.returncode == 0, result.stderr
    submit, one = _edit_posted(lmd)
    assert (
        one["name"],
        one["code"],
        one["dif"],
        one["freetags"],
        one["codedescr_en"],
    ) == ("New Title", "987", "5", "Killer (Variant)", "Column 1.")
    assert sorted(k for k in submit if k.startswith("label_")) == [
        "label_3",
        "label_4",
    ]


def test_edit_fills_the_revision_comment_it_is_given(endpoint, lmd, tmp_path):
    result = run_edit(
        endpoint, lmd, tmp_path, values={"comment": "Added an example image."}
    )
    assert result.returncode == 0, result.stderr
    _, one = _edit_posted(lmd)
    assert one["comment"] == "Added an example image."


def test_edit_of_an_inactive_puzzle_skips_the_comment_its_form_lacks(
    endpoint, lmd, tmp_path
):
    lmd.edit_shape = "inactive"
    result = run_edit(endpoint, lmd, tmp_path)
    assert result.returncode == 0, result.stderr
    submit, one = _edit_posted(lmd)
    assert one["htmlcode_en"] == (OLD_HTML + "<p>New.</p>").replace("\n", "\r\n")
    assert "comment" not in submit
    # the output says the comment given never reached LMD
    assert json.loads(result.stdout)["comment_posted"] is False


def test_edit_refuses_a_form_with_neither_comment_nor_activation(
    endpoint, lmd, tmp_path
):
    lmd.edit_shape = "neither"
    _assert_refused(
        run_edit(endpoint, lmd, tmp_path), "the edit form has no field comment"
    )
    assert lmd.submits == []


def test_edit_leaves_a_field_it_is_not_given_as_served(endpoint, lmd, tmp_path):
    result = run_edit(endpoint, lmd, tmp_path, values={"title": "Only Title"})
    assert result.returncode == 0, result.stderr
    submit, one = _edit_posted(lmd)
    assert (one["name"], one["code"], one["freetags"]) == (
        "Only Title",
        "OLDCODE",
        "Old Tag",
    )
    assert [k for k in submit if k.startswith("label_")] == ["label_3"]


def test_edit_is_refused_logged_out_before_anything_is_sent(endpoint, lmd, tmp_path):
    lmd.edit_mode = "login"
    _assert_refused(run_edit(endpoint, lmd, tmp_path), "login page", "not logged in")
    assert lmd.submits == []


def test_edit_of_a_puzzle_with_no_form_is_refused(endpoint, lmd, tmp_path):
    lmd.edit_mode = "missing"
    _assert_refused(
        run_edit(endpoint, lmd, tmp_path), "puzzle edit form", "No such puzzle."
    )
    assert lmd.submits == []


@pytest.mark.parametrize(
    "mode, needle",
    [
        ("error", FORM_ERROR),
        ("nolink", CHANGED),
        ("nonotice", "Saved."),
        ("otherid", "000ZZZ"),
    ],
)
def test_edit_without_the_changed_notice_for_that_id_is_a_refusal(
    endpoint, lmd, tmp_path, mode, needle
):
    lmd.edit_mode = mode
    result = run_edit(endpoint, lmd, tmp_path)
    assert (
        result.returncode == 1
        and 'no "changed" notice' in result.stderr
        and needle in result.stderr
    ), result.stderr
    assert (
        json.loads(result.stdout)["submitted"] is True
    )  # Change was clicked: the page may have changed


IMG_HTML = OLD_HTML + '<img:{{IMAGE_ID}} width="600">'


def run_edit_png(endpoint, lmd, tmp_path, values=None, html=IMG_HTML, extra=()):
    """An edit that uploads a new board image (#1847): --png, named by values.slug."""
    (tmp_path / "board.png").write_bytes(PNG)
    return run_edit(
        endpoint,
        lmd,
        tmp_path,
        html=html,
        values={"slug": "test-puzzle"} if values is None else values,
        extra=("--png", str(tmp_path / "board.png"), *extra),
    )


def test_edit_with_a_png_uploads_it_by_slug_and_fills_the_image_id(
    endpoint, lmd, tmp_path
):
    result = run_edit_png(
        endpoint, lmd, tmp_path, values={"slug": "test-puzzle", "code": "987"}
    )
    assert result.returncode == 0, result.stderr
    [upload] = lmd.uploads
    assert (upload["datei"], upload["name"], upload["anmerkung"]) == (
        PNG,
        "test-puzzle",
        "author created",
    )
    assert "offen" not in upload
    _, one = _edit_posted(lmd)
    html = IMG_HTML.replace("{{IMAGE_ID}}", NEW_IMAGE_ID)
    assert (one["htmlcode_en"], one["code"]) == (html, "987")
    assert json.loads(result.stdout) == {
        "puzzle_id": EDIT_ID,
        "puzzle_url": f"{lmd.base}{PUZZLE_PATH}?id={EDIT_ID}",
        "image_id": NEW_IMAGE_ID,
        "html": html,
    }


def test_edit_with_an_image_id_fills_it_and_uploads_nothing(endpoint, lmd, tmp_path):
    result = run_edit(
        endpoint, lmd, tmp_path, html=IMG_HTML, extra=("--image-id", "0099AB")
    )
    assert result.returncode == 0, result.stderr
    assert lmd.uploads == []
    _, one = _edit_posted(lmd)
    assert one["htmlcode_en"] == IMG_HTML.replace("{{IMAGE_ID}}", "0099AB")
    assert json.loads(result.stdout)["image_id"] == "0099AB"


@pytest.mark.parametrize(
    "values, html, extra, message",
    [
        ({}, IMG_HTML, (), "values.slug"),  # an upload needs its name
        (
            None,
            OLD_HTML,
            (),
            "no {{IMAGE_ID}} placeholder",
        ),  # an image with nowhere to go
        (None, IMG_HTML, ("--image-id", "0099AB"), "--image-id"),  # two images
    ],
)
def test_edit_with_a_png_refuses_what_it_cannot_place_before_any_request(
    endpoint, lmd, tmp_path, values, html, extra, message
):
    result = run_edit_png(
        endpoint, lmd, tmp_path, values=values, html=html, extra=extra
    )
    assert result.returncode in (1, 2) and message in result.stderr, result.stderr
    assert lmd.requests == []


def test_edit_whose_upload_yields_no_id_reports_the_upload_and_changes_nothing(
    endpoint, lmd, tmp_path
):
    lmd.upload_mode = "noid"
    _assert_refused(
        run_edit_png(endpoint, lmd, tmp_path),
        'no new image named "test-puzzle"',
        posted={"uploaded": True, "image_id": None, "submitted": False},
    )
    assert lmd.submits == []


@pytest.mark.parametrize(
    "values, message",
    [
        ({"slug": "x"}, "slug"),
        ({"sudoku": "Ja"}, "sudoku"),
        ({"difficulty": 9}, "values.difficulty must be 1-5"),
        ({"code": "a_b"}, "would strip"),
        ({"title": " "}, "values.title"),
        ({"comment": " "}, "values.comment"),
        ({"comment": ""}, "values.comment"),
        ({"labels": [3, 25]}, "label 25 (Online solving tool) is never used"),
    ],
)
def test_edit_refuses_bad_or_create_only_values_before_any_request(
    endpoint, lmd, tmp_path, values, message
):
    _assert_refused(run_edit(endpoint, lmd, tmp_path, values=values), message)
    assert lmd.requests == []


@pytest.mark.parametrize("values", [None, {"title": "No Comment Title"}])
def test_edit_without_a_revision_comment_is_refused_before_any_request(
    endpoint, lmd, tmp_path, values
):
    result = run_edit(endpoint, lmd, tmp_path, values=values, comment=None)
    _assert_refused(result, "values.comment", "revision comment")
    assert lmd.requests == []


def test_edit_refuses_an_unfilled_image_placeholder_and_a_bad_id(
    endpoint, lmd, tmp_path
):
    _assert_refused(
        run_edit(endpoint, lmd, tmp_path, html="<img:{{IMAGE_ID}}>"), "{{IMAGE_ID}}"
    )
    result = run_edit(endpoint, lmd, tmp_path, puzzle_id="00 W0N")
    assert result.returncode == 2 and "--edit" in result.stderr
    assert lmd.requests == []


def test_edit_label_the_form_lacks_exits_before_the_submit(endpoint, lmd, tmp_path):
    _assert_refused(
        run_edit(endpoint, lmd, tmp_path, values={"labels": [999]}), "no label 999"
    )
    assert lmd.submits == []


@pytest.mark.parametrize("html", ["", "  \n\t\n"])
def test_edit_refuses_an_empty_page_file_before_any_request(
    endpoint, lmd, tmp_path, html
):
    _assert_refused(
        run_edit(endpoint, lmd, tmp_path, html=html), "is empty: edit mode would blank"
    )
    assert lmd.requests == []

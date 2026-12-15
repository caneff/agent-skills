"""polish-audit's report renderer (`polish.py render`): the designer log as
one HTML page."""

from html.parser import HTMLParser

import polish_testlib as lib
import pytest


class _Page(HTMLParser):
    """The report's table rows, each cell's text split by whether a reader sees
    it before clicking (outside `<details>`, or in its `<summary>`)."""

    def __init__(self, text):
        super().__init__()
        self.rows, self.shown, self.hidden = [], [], []
        self.open_details, self.in_summary, self.details = 0, False, []
        self.links, self.images = [], []
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "tr":
            self.rows.append({"shown": "", "hidden": "", "cells": 0})
        elif tag == "td":
            self.rows[-1]["cells"] += 1
        elif tag == "details":
            self.open_details += 1
            self.details.append("open" in attrs)
        elif tag == "summary":
            self.in_summary = True
        elif tag == "a":
            self.links.append(attrs.get("href"))
        elif tag == "img":
            self.images.append(attrs.get("src"))

    def handle_endtag(self, tag):
        if tag == "details":
            self.open_details -= 1
        elif tag == "summary":
            self.in_summary = False

    def handle_data(self, data):
        folded = self.open_details and not self.in_summary
        (self.hidden if folded else self.shown).append(data)
        if self.rows:
            self.rows[-1]["hidden" if folded else "shown"] += data + " "

    def finding_rows(self):
        return [r for r in self.rows if r["cells"]]


def _sample_log(tmp_path):
    (tmp_path / "shots").mkdir()
    for name in ("a b.png", "second.png", "third.png"):
        (tmp_path / "shots" / name).write_bytes(b"png")
    return lib.write(
        tmp_path,
        [
            lib.designer(
                round=2,
                evidence=str(tmp_path / "shots" / "third.png"),
                short_problem="third problem",
                earlier="2026-12-03 run 1.4",
            ),
            lib.designer(
                evidence="shots/a b.png",
                short_problem="first problem <b>",
                short_fix="first fix",
                saw="saw-one",
                change="change-one",
                cost="cost-one",
                ruling="ruling-one, 2026-12-03",
            ),
            lib.designer(evidence="shots/second.png", short_problem="second problem"),
        ],
    )


def test_the_report_is_one_row_per_finding_with_the_details_folded(tmp_path):
    r = lib.cli("render", _sample_log(tmp_path))
    assert r.returncode == 0, r
    report = tmp_path / "report.html"
    assert r.stdout.strip() == str(report)
    text = report.read_text()
    page = _Page(text)
    rows = page.finding_rows()
    assert [row["cells"] for row in rows] == [4, 4, 4]
    assert [row["shown"].split()[0] for row in rows] == ["1.1", "1.2", "2.1"]
    assert "first problem <b>" in rows[0]["shown"] and "first fix" in rows[0]["shown"]
    assert "ruled" in rows[0]["shown"] and "ruled" not in rows[1]["shown"]
    for full in ("saw-one", "change-one", "cost-one", "ruling-one"):
        assert full in rows[0]["hidden"] and full not in " ".join(page.shown)
    assert page.details == [False, False, False]
    assert "3 findings, 2 new" in " ".join(page.shown)
    shots = ["shots/a%20b.png", "shots/second.png", "shots/third.png"]
    assert page.images == shots and page.links == shots
    assert text.index("Round 1") < text.index("Round 2") < text.index("third problem")
    assert (tmp_path / "assets" / "base" / "base.css").is_file()


def test_the_report_keeps_the_run_notes_folded(tmp_path):
    """What the log cannot hold: not covered, did not fit, dropped."""
    notes = tmp_path / "notes.txt"
    notes.write_text("Not covered: <zoom> was not seen\n")
    r = lib.cli("render", _sample_log(tmp_path), "--notes", str(notes))
    assert r.returncode == 0, r
    page = _Page((tmp_path / "report.html").read_text())
    assert "<zoom> was not seen" in " ".join(page.hidden)
    assert "was not seen" not in " ".join(page.shown)


@pytest.mark.parametrize(
    "rows,fragment",
    [
        ([lib.designer(short_fix="")], "short_fix"),
        ([lib.row()], "not a designer finding"),
        ([lib.designer(evidence="shots/gone.png")], "no screenshot"),
    ],
)
def test_the_renderer_refuses_a_log_it_cannot_show_whole(tmp_path, rows, fragment):
    r = lib.cli("render", lib.write(tmp_path, rows))
    assert r.returncode == 1 and fragment in r.stdout, r
    assert not (tmp_path / "report.html").exists()


def test_a_report_with_no_notes_says_so_unfolded(tmp_path):
    """A forgotten `--notes` never reads as a run that covered everything."""
    assert lib.cli("render", _sample_log(tmp_path)).returncode == 0
    page = _Page((tmp_path / "report.html").read_text())
    assert "No run notes" in " ".join(page.shown)


def test_the_renderer_refuses_notes_it_cannot_read(tmp_path):
    r = lib.cli("render", _sample_log(tmp_path), "--notes", str(tmp_path / "gone.txt"))
    assert r.returncode == 1 and "cannot read the notes" in r.stdout, r
    assert "Traceback" not in r.stderr
    assert not (tmp_path / "report.html").exists()


def test_an_empty_log_with_no_notes_is_refused(tmp_path):
    """A run that never wrote its rows looks the same as one that found none."""
    r = lib.cli("render", lib.write(tmp_path, []))
    assert r.returncode == 1 and "no findings and no notes" in r.stdout, r
    assert not (tmp_path / "report.html").exists()


def test_an_empty_log_with_notes_renders_as_no_findings(tmp_path):
    notes = tmp_path / "notes.txt"
    notes.write_text("three rounds, nothing found")
    r = lib.cli("render", lib.write(tmp_path, []), "--notes", str(notes))
    assert r.returncode == 0, r
    page = _Page((tmp_path / "report.html").read_text())
    assert page.finding_rows() == [] and "0 findings, 0 new" in " ".join(page.shown)

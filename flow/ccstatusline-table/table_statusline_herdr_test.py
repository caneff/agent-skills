"""table-statusline.py: the NOT MAIN banner in any herdr tab but the first (#3214).

Seam: the script as a process, with a fake `herdr` first on PATH and
`HERDR_PANE_ID` set; the rendered stdout is the observable.
"""

import json
import stat
import subprocess
import sys

import pytest
from table_statusline_support import LINE, plain, render_raw

pytestmark = pytest.mark.usefixtures("isolated_git")

FAKE = """#!/bin/bash
echo "$*" >> "$FAKE_HERDR_DIR/calls"
[ -e "$FAKE_HERDR_DIR/fail" ] && { echo "boom" >&2; exit 1; }
[ -e "$FAKE_HERDR_DIR/hang" ] && sleep 30
case "$1 $2" in
  "pane get") cat "$FAKE_HERDR_DIR/pane.json" ;;
  "tab list") cat "$FAKE_HERDR_DIR/tabs.json" ;;
  *) exit 2 ;;
esac
"""


def tab(tab_id, label, number):
    return {"tab_id": tab_id, "label": label, "number": number, "workspace_id": "wD"}


class Herdr:
    def __init__(self, dir, set_tabs):
        self.dir = dir
        self.set_tabs = set_tabs


@pytest.fixture
def herdr(env, tmp_path):
    """A fake herdr: the pane sits in `wD:t8`, the listing is `set_tabs`."""
    d = tmp_path / "herdr"
    d.mkdir()
    exe = tmp_path / "bin" / "herdr"
    exe.write_text(FAKE)
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
    env["FAKE_HERDR_DIR"] = str(d)
    env["HERDR_PANE_ID"] = "wD:pQ"
    # HERDR_TAB_ID is stale on purpose: the pane's current tab is what counts.
    env["HERDR_TAB_ID"] = "wD:tSTALE"
    pane = {
        "result": {
            "pane": {"pane_id": "wD:pQ", "tab_id": "wD:t8", "workspace_id": "wD"}
        }
    }
    (d / "pane.json").write_text(json.dumps(pane))

    def set_tabs(*tabs):
        (d / "tabs.json").write_text(json.dumps({"result": {"tabs": list(tabs)}}))

    set_tabs(tab("wD:t1", "1", 1), tab("wD:t8", "host", 8))
    return Herdr(d, set_tabs)


def go(env, repo, session=None):
    p = subprocess.run(
        [sys.executable, str(LINE)],
        input=json.dumps(session or {"cwd": str(repo)}),
        env=env,
        capture_output=True,
        text=True,
        cwd=repo,
    )
    assert p.returncode == 0, p.stderr
    return plain(p.stdout), p.stderr


def test_a_tab_that_is_not_first_gets_the_banner_above_the_table(env, repo, herdr):
    out, _ = go(env, repo)
    lines = out.splitlines()
    assert "NOT MAIN" in lines[0] and "host" in lines[0]
    assert lines[1].startswith("╭")
    assert len(lines[0]) == len(lines[1]), "banner not padded to the table's width"


def test_the_banner_is_hot_pink_with_bold_black_text(env, repo, herdr):
    raw = render_raw(env, "{}", repo)
    assert "\x1b[1;38;2;0;0;0;48;2;255;20;147m" in raw


def test_the_first_listed_tab_gets_no_banner(env, repo, herdr):
    herdr.set_tabs(tab("wD:t8", "host", 8), tab("wD:t9", "triage", 9))
    out, err = go(env, repo)
    assert out.splitlines()[0].startswith("╭"), out
    assert err == ""


def test_first_means_first_listed_not_the_lowest_number(env, repo, herdr):
    herdr.set_tabs(tab("wD:t8", "main", 8), tab("wD:t1", "host", 1))
    out, _ = go(env, repo)
    assert out.splitlines()[0].startswith("╭"), "tab number was used for order"


def test_the_pane_is_looked_up_not_the_start_time_tab_id(env, repo, herdr):
    go(env, repo)
    assert "pane get wD:pQ" in (herdr.dir / "calls").read_text()


def test_outside_herdr_the_table_is_unchanged(env, repo, herdr):
    del env["HERDR_PANE_ID"]
    out, err = go(env, repo)
    assert out.splitlines()[0].startswith("╭")
    assert err == "", "a lookup was attempted outside herdr"
    assert not (herdr.dir / "calls").exists(), "herdr was called outside herdr"


def test_a_failed_lookup_prints_no_banner_and_names_the_cause(env, repo, herdr):
    (herdr.dir / "fail").write_text("")
    out, err = go(env, repo)
    assert out.splitlines()[0].startswith("╭")
    assert "herdr" in err and "boom" in err


def test_a_hanging_lookup_times_out_to_the_plain_table(env, repo, herdr):
    (herdr.dir / "hang").write_text("")
    out, err = go(env, repo)
    assert out.splitlines()[0].startswith("╭")
    assert "herdr" in err


def test_an_unparseable_listing_prints_no_banner(env, repo, herdr):
    (herdr.dir / "tabs.json").write_text("not json")
    out, err = go(env, repo)
    assert out.splitlines()[0].startswith("╭")
    assert "herdr" in err


def test_agy_gets_the_banner_too(env, repo, herdr):
    out, _ = go(env, repo, {"product": "antigravity", "cwd": str(repo)})
    assert "NOT MAIN" in out.splitlines()[0]


def test_an_empty_listing_is_a_failed_lookup_not_a_first_tab(env, repo, herdr):
    herdr.set_tabs()
    out, err = go(env, repo)
    assert out.splitlines()[0].startswith("╭")
    assert "listed no tabs" in err


def test_a_pane_tab_missing_from_the_listing_names_the_cause(env, repo, herdr):
    herdr.set_tabs(tab("wD:t1", "1", 1), tab("wD:t9", "triage", 9))
    out, err = go(env, repo)
    assert out.splitlines()[0].startswith("╭")
    assert "wD:t8 is not in the listing" in err


def test_a_label_with_control_characters_stays_on_one_line(env, repo, herdr):
    herdr.set_tabs(tab("wD:t1", "1", 1), tab("wD:t8", "a\nb\x1b[31mc", 8))
    out, _ = go(env, repo)
    assert out.splitlines()[1].startswith("╭"), out

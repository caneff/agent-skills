"""The page shell an author copies is the bare frame (#2368)."""

import re
from pathlib import Path

DOC = Path(__file__).parent / "assets" / "visual-teach.md"
OPT_IN = ("vt-metabar", "vt-objectives", "vt-recap", "vt-teacher", "vt-upnext")


def html_fences(text):
    return re.findall(r"^```html\n(.*?)^```", text, re.M | re.S)


def test_skeleton_is_the_bare_frame_and_each_opt_in_block_has_markup_elsewhere():
    fences = html_fences(DOC.read_text())
    (skeleton,) = [f for f in fences if f.startswith("<main>")]
    assert "vt-kicker" in skeleton and "vt-lede" in skeleton and "<h2" in skeleton
    assert [c for c in OPT_IN if c in skeleton] == []
    others = "".join(f for f in fences if f != skeleton)
    assert [c for c in OPT_IN if f'class="{c}"' not in others] == []

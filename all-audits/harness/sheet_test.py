"""The picture sheet (#2254). The tool needs Pillow, which the box has on the
system python3 and the locked test venv does not, so the tool and every read of
its output run there."""

import subprocess
from pathlib import Path

import pytest

SHEET = str(Path(__file__).resolve().parent / "sheet.py")
PYTHON = "/usr/bin/python3"


@pytest.fixture(scope="module", autouse=True)
def _pillow():
    r = subprocess.run([PYTHON, "-c", "import PIL"], capture_output=True, text=True)
    assert r.returncode == 0, f"{PYTHON} has no Pillow, which sheet.py needs"


def _python(code, *args):
    r = subprocess.run(
        [PYTHON, "-c", code, *args], capture_output=True, text=True, check=True
    )
    return r.stdout.split()


def _image(path, colour, size):
    _python(
        "import sys; from PIL import Image;"
        "Image.new('RGB', (int(sys.argv[3]), int(sys.argv[4])), sys.argv[2])"
        ".save(sys.argv[1])",
        str(path),
        colour,
        str(size[0]),
        str(size[1]),
    )


def _sheet(*args):
    return subprocess.run([PYTHON, SHEET, *args], capture_output=True, text=True)


# Prints the sheet's size, the pixel at the middle of each tile and, per tile,
# how many pixels of its label strip are not white and a digest of the strip.
_READ = """
import hashlib, sys
from PIL import Image
s = Image.open(sys.argv[1]).convert('RGB')
print(s.width, s.height)
for x in (0, 106):
    print('%02x%02x%02x' % s.getpixel((x + 50, 20 + 25)))
    strip = s.crop((x, 0, x + 100, 20))
    print(sum(p != (255, 255, 255) for p in strip.getdata()))
    print(hashlib.sha256(strip.tobytes()).hexdigest())
"""


def test_two_images_are_tiled_each_under_its_label(tmp_path):
    _image(tmp_path / "before.png", "#ff0000", (200, 100))
    _image(tmp_path / "after.png", "#0000ff", (100, 50))
    out = tmp_path / "sheet.png"
    r = _sheet(
        str(out),
        "2",
        "100",
        f"1.1 before={tmp_path / 'before.png'}",
        str(tmp_path / "after.png"),
    )
    assert r.returncode == 0, r.stderr
    width, height, red, ink_one, one, blue, ink_two, two = _python(_READ, str(out))
    # Two 100x50 tiles in one row, each with a 20 px label strip and a 6 px gap.
    assert (width, height) == ("212", "72")
    assert (red, blue) == ("ff0000", "0000ff")
    assert int(ink_one) > 0 and int(ink_two) > 0 and one != two


def test_the_label_text_is_what_is_drawn(tmp_path):
    """The same picture under two labels gives two different strips."""
    _image(tmp_path / "a.png", "#ff0000", (100, 50))
    path = tmp_path / "a.png"
    out = tmp_path / "sheet.png"
    assert _sheet(str(out), "2", "100", f"1.1={path}", f"2.3={path}").returncode == 0
    read = _python(_READ, str(out))
    assert read[4] != read[7]


def test_a_second_row_is_added_past_the_columns(tmp_path):
    _image(tmp_path / "a.png", "#ff0000", (100, 50))
    out = tmp_path / "sheet.png"
    assert _sheet(str(out), "1", "100", *[str(tmp_path / "a.png")] * 2).returncode == 0
    assert _python(_READ.split("for x")[0], str(out)) == ["106", "144"]


def test_a_bad_call_writes_no_sheet(tmp_path):
    out = tmp_path / "sheet.png"
    for args in ([str(out), "2", "100"], [str(out), "0", "100", "a.png"]):
        r = _sheet(*args)
        assert r.returncode == 2 and "sheet.py <out>" in r.stderr, r
    r = _sheet(str(out), "2", "100", str(tmp_path / "gone.png"))
    assert r.returncode == 1 and r.stderr.startswith("sheet.py: "), r
    assert "gone.png" in r.stderr and "Traceback" not in r.stderr, r
    assert not out.exists()


def test_a_path_holding_an_equals_sign_is_taken_whole(tmp_path):
    _image(tmp_path / "w=100.png", "#ff0000", (100, 50))
    out = tmp_path / "sheet.png"
    r = _sheet(str(out), "1", "100", str(tmp_path / "w=100.png"))
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == str(out)

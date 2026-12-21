"""Tile labelled screenshots into one picture (#2254): the designer lens's
contact sheets and the before/after pairs of `VISUAL-PICKS.md` § Picture the
visual picks.

    python3 sheet.py <out> <columns> <tile width> <[label=]image>...

Each image is scaled to the tile width, keeping its shape, under a strip with
its label; an image given with no label is labelled with its file name. An
argument that names a file is taken whole, so a path may hold `=`. Needs
Pillow, which the box's system python3 has. Exits 2 on a bad call and 1 on an
image it cannot read, writing no sheet either way.
"""

import sys
from pathlib import Path

LABEL_HEIGHT = 20
GAP = 6


def labelled(argument):
    """(label, path) for one `[label=]image` argument."""
    if Path(argument).is_file() or "=" not in argument:
        return Path(argument).name, argument
    label, path = argument.split("=", 1)
    return label, path


def sheet(out, columns, width, arguments):
    # Imported here so that reading this module needs no Pillow.
    from PIL import Image, ImageDraw

    tiles = []
    for label, path in map(labelled, arguments):
        with Image.open(path) as image:
            height = max(1, round(image.height * width / image.width))
            tiles.append((label, image.convert("RGB").resize((width, height))))
    row_height = LABEL_HEIGHT + max(tile.height for _, tile in tiles) + 2
    rows = (len(tiles) + columns - 1) // columns
    page = Image.new("RGB", (columns * (width + GAP), rows * row_height), "white")
    draw = ImageDraw.Draw(page)
    for index, (label, tile) in enumerate(tiles):
        x, y = (index % columns) * (width + GAP), (index // columns) * row_height
        draw.text((x + 4, y + 4), label, fill="black")
        page.paste(tile, (x, y + LABEL_HEIGHT))
    page.save(out)


def main(argv):
    numbers = argv[2:4]
    if len(argv) < 5 or not all(n.isdigit() and int(n) > 0 for n in numbers):
        print(__doc__, file=sys.stderr)
        return 2
    try:
        sheet(argv[1], int(argv[2]), int(argv[3]), argv[4:])
    except OSError as e:
        print(f"sheet.py: {e}", file=sys.stderr)
        return 1
    print(argv[1])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

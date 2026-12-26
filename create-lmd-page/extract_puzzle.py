"""Pull title/author/rules from a SudokuPad link or id.

Usage: uv run --project ~/src/sudokupad-render python extract_puzzle.py <sudokupad-url-or-id>
Prints JSON {title, author, rules, dropped_rules, solution, layout} to stdout; exits non-zero if
fetch/decode fails. `solution` is the embedded solution string (row-major digits) or null.
`rules` leaves out paragraphs about solution checking; `dropped_rules` lists them.

The puzzle is read by sudokupad-render's codec, which reads every blob format SudokuPad serves
and hoists the fields into `metadata`."""

import json
import re
import sys


def layout_hint(rules_text):
    """`"two"` columns unless the Rules card would stand taller than the image,
    then `"one"`. The constants estimate the card: a ~320px column (~52
    chars/line), 21px lines and a bold title line per rule, against a ~450px
    image."""
    IMG_H, CPL, LINE, GAP, CHROME = 450, 52, 21, 14, 70
    h = CHROME
    for para in filter(str.strip, rules_text.split("\n\n")):
        body = para.split(": ", 1)[1] if ": " in para[:30] else para
        h += LINE * (1 + max(1, -(-len(body) // CPL))) + GAP
    return "one" if h > IMG_H else "two"


# Paragraphs about solution checking (a checking word within a few words of solution/answer,
# or the grid turning green) stay off the LMD page, Chris's ruling: LMD's own answer box does
# the checking.
_CHECK = r"(?:check|verif|validat)\w*"
_SOLUTION = r"(?:solution|answer)s?"
_CHECKS_SOLUTION = re.compile(
    rf"\b{_CHECK}\W+(?:\w+\W+){{0,3}}?{_SOLUTION}\b"
    rf"|\b{_SOLUTION}\W+(?:\w+\W+){{0,3}}?{_CHECK}\b",
    re.I,
)
_CHECK_GREEN = re.compile(r"\b(?:turns?|goes|go) green\b", re.I)


def split_rules(rules_text):
    """(kept rules text, [dropped paragraphs]): paragraphs about solution checking are dropped."""
    kept, dropped = [], []
    for para in re.split(r"\r?\n[ \t]*\r?\n", rules_text):
        about = _CHECK_GREEN.search(para) or _CHECKS_SOLUTION.search(para)
        (dropped if about else kept).append(para)
    return "\n\n".join(kept), dropped


def main():
    if len(sys.argv) != 2:
        sys.exit("usage: extract_puzzle.py <sudokupad-url-or-id>")
    from sudokupad_render import codec

    try:
        puzzle = codec.load(sys.argv[1])
    except (ValueError, OSError, RuntimeError) as exc:
        sys.exit(f"could not read the puzzle: {exc}")
    # The codec hoists a SudokuMaker export's fields into `metadata`; an older SudokuPad
    # blob keeps them at the top level.
    metadata = puzzle.get("metadata") or puzzle
    out = {k: metadata.get(k) for k in ("title", "author", "rules", "solution")}
    out["solution"] = out["solution"] or None
    if not out["rules"]:
        sys.exit("no rules field found in puzzle data")
    out["rules"], out["dropped_rules"] = split_rules(out["rules"])
    if not out["rules"]:
        sys.exit(
            "every rules paragraph is about solution checking: nothing left for the page"
        )
    out["layout"] = layout_hint(out["rules"])
    print(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

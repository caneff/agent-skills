"""A shell test that runs `script -c` pins the shell `script` starts (#3021).

# all.sh: repo-wide (reads every tracked *.test.sh)

util-linux `script -c` runs `"$SHELL" -c ...` with the caller's `$SHELL`, which
misparses bash's `%q` quoting or, as `/bin/false`, never runs it. So each such
command in a `*.test.sh` sets `SHELL` (on the command or by an earlier
`export`), and where that shell is bash also scrubs `BASH_ENV`, which
`bash -c` would read.
"""

import re
from pathlib import Path

import pinned_gate
import pytest
from pinned_gate import nodes, parse, parse_source, words
from tracked_scan import tracked

ROOT = Path(__file__).resolve().parent.parent
PREFIX = "script-shell"


def runs_a_string(argv):
    """Whether `argv` holds `script` with `-c`, alone or in a flag cluster."""
    for i, word in enumerate(argv):
        if word.rsplit("/", 1)[-1] == "script":
            return any(
                re.fullmatch(r"-[a-zA-Z]*c|--command(=.*)?", w) for w in argv[i + 1 :]
            )
    return False


def source_of(text, node):
    data = text.encode()
    return data[node["Pos"]["Offset"] : node["End"]["Offset"]].decode()


def findings(tree, text):
    """The line of each `script -c` whose shell the caller can still choose."""
    calls = [n for n in nodes(tree) if n.get("Type") == "CallExpr" and n.get("Args")]
    found = []
    for call in calls:
        if not runs_a_string(words(call)):
            continue
        start = call["Pos"]["Offset"]
        command = source_of(text, call).split("script", 1)[0]
        earlier = text.encode()[:start].decode()
        pinned = re.search(r"(?<![\w$])SHELL=(\S*)", command)
        exported = re.findall(r"^\s*export\b.*?(?<![\w$])SHELL=(\S*)", earlier, re.M)
        value = pinned[1] if pinned else exported[-1] if exported else None
        scrubbed = re.search(r"-u ?BASH_ENV\b|\bBASH_ENV=", command) or re.search(
            r"^\s*(unset\b.*\bBASH_ENV\b|export\b.*\bBASH_ENV=)", earlier, re.M
        )
        # An expanded value may be bash, so it needs the scrub as bash does.
        if value is None or (re.search(r"bash|BASH\b|\$", value) and not scrubbed):
            found.append(call["Pos"]["Line"])
    return found


def test_every_script_command_pins_its_shell():
    binary = pinned_gate.pinned(PREFIX, "shfmt", str(ROOT))
    bad = [
        f"{raw.decode()}:{line}"
        for raw in tracked(ROOT, "*.test.sh")
        for line in findings(*parse(PREFIX, binary, ROOT / raw.decode()))
    ]
    assert bad == [], (
        "set `SHELL=/bin/bash` and scrub `BASH_ENV` on each `script -c` command"
    )


def check(tmp_path, source):
    return findings(*parse_source(PREFIX, ROOT, tmp_path, source))


@pytest.mark.parametrize(
    "source",
    [
        'script -qec "$c" /dev/null\n',
        'out=$(timeout 8 script -c "$c" /dev/null)\n',
        'env -u BASH_ENV script -q --command "$c" /dev/null\n',
        'SHELL=/bin/bash script -qec "$c" /dev/null\n',
        'script -qec "$c" /dev/null\nexport SHELL=/bin/sh\n',
        'BASH_SHELL=/bin/sh script -qec "$c" /dev/null\n',
        'SHELL="$(command -v bash)" script -qec "$c" /dev/null\n',
        'SHELL=$sh script -qec "$c" /dev/null\n',
    ],
)
def test_an_unpinned_shell_is_reported(tmp_path, source):
    assert len(check(tmp_path, source)) == 1


@pytest.mark.parametrize(
    "source",
    [
        'env -u BASH_ENV SHELL=/bin/bash timeout 8 script -qec "$c" /dev/null\n',
        'SHELL=/bin/sh script -c "$c" /dev/null\n',
        'export SHELL=/bin/bash\nunset BASH_ENV\nscript -qec "$c" /dev/null\n',
        'BASH_ENV= SHELL="$BASH" script -qec "$c" /dev/null\n',
        'script -q /dev/null\necho "script -c"\n',
    ],
)
def test_a_pinned_shell_passes(tmp_path, source):
    assert check(tmp_path, source) == []

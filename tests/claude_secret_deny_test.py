"""Claude's `Read` deny rules and the `agy` walk's secret lists name the same stores (#2594).

`flow/claude/settings.json` is compared with the rules built here from
`common/agy_session.py`'s constants: a store either list gains or loses alone fails.

Name patterns are a regex there and gitignore globs here, which cannot say "except a source
file". So a `credentials` / `token` name is denied only bare or with a `DATA_SUFFIXES` suffix
(`token_prod` and `tokens.db` stay readable), and `.env.example` stays denied (a `!` carve-out
cannot reach a `//**/` rule). Claude Code 2.1.346 matches these rules ignoring case (probed
2026-12-13), as the walk does.
"""

from __future__ import annotations

import itertools
import json
import re
import sys
from fnmatch import fnmatchcase
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "common"))

import agy_session

SETTINGS = ROOT / "flow/claude/settings.json"

# The regexes the globs below were written from: a change to either means rewriting the globs.
NAME_REGEX = (
    r"^\.env"
    r"|(^|[._-])(credentials?|tokens?)([._-]|$)"
    r"|\.(pem|key)$"
    r"|^id_(rsa|ed25519|ecdsa|dsa)"
)
DIR_NAME_REGEX = r"^(\.env.*|credentials?|tokens?)$"

STEMS = ("credential", "credentials", "token", "tokens")
DATA_SUFFIXES = ("json", "txt", "yaml", "yml", "toml", "sh", "ini", "env", "cfg", "csv")
# A directory a glob matches is denied with all under it, so these also carry `DIR_NAME_REGEX`.
NAME_GLOBS = (
    ".env*",
    "*.pem",
    "*.key",
    *(f"id_{kind}*" for kind in ("rsa", "ed25519", "ecdsa", "dsa")),
    *(f"{lead}{stem}" for stem in STEMS for lead in ("", "*[._-]")),
    *(
        f"{lead}{stem}{tail}.{suffix}"
        for stem in STEMS
        for suffix in DATA_SUFFIXES
        for lead in ("", "*[._-]")
        for tail in ("", "[._-]*")
    ),
)


def expected_rules() -> set[str]:
    """Every `Read` deny rule. `/proc` alone has none: hooks and skills read it."""
    homes = ("~", f"/{agy_session.WINDOWS_USERS}/*")
    return {
        f"Read({pattern})"
        for pattern in (
            *(f"{h}/{d}/**" for h in homes for d in agy_session.SECRET_HOME_DIRS),
            *(f"{h}/{f}" for h in homes for f in agy_session.SECRET_HOME_FILES),
            *(f"/{top}/**" for top in agy_session.SECRET_ABS_DIRS if top != "/proc"),
            *(f"//**/{glob}" for glob in NAME_GLOBS),
        )
    }


def test_settings_deny_reads_of_exactly_the_secret_stores():
    deny = json.loads(SETTINGS.read_text(encoding="utf-8"))["permissions"]["deny"]
    have = {rule for rule in deny if rule.startswith("Read(")}
    want = expected_rules()
    assert not want - have, "settings.json lacks:\n" + "\n".join(sorted(want - have))
    assert not have - want, "settings.json alone denies:\n" + "\n".join(
        sorted(have - want)
    )


def test_the_globs_were_written_from_the_walks_regexes():
    assert agy_session.SECRET_NAME.pattern == NAME_REGEX
    assert agy_session.SECRET_DIR_NAME.pattern == DIR_NAME_REGEX
    for regex in (agy_session.SECRET_NAME, agy_session.SECRET_DIR_NAME):
        assert regex.flags & re.IGNORECASE


def denied_by_name(name: str) -> bool:
    return any(fnmatchcase(name.lower(), glob) for glob in NAME_GLOBS)


def test_no_glob_denies_a_name_the_walk_reads():
    """Sources named after what they handle (`token.py`, `token_utils.ts`) stay readable."""
    leads = ("", "api_", "my-", "x.", "not")
    # `id_rsa*` is left broader than the walk: it denies an `id_rsa.py`, so that
    # `id_rsa_work` stays denied.
    stems = (*STEMS, "tokenizer", "env", ".env", "key", "pem")
    tails = ("", "s", "_prod", "-v2", ".old", "izer")
    suffixes = ("", *agy_session.NOT_A_SECRET_SUFFIX, ".json", ".txt", ".pem", ".key")
    wrong = [
        name
        for name in map("".join, itertools.product(leads, stems, tails, suffixes))
        if denied_by_name(name) and not agy_session.secret_name(name)
    ]
    assert wrong == []


def test_the_globs_deny_the_secret_names():
    names = (
        ".env",
        ".env.local",
        ".env.example",
        "credentials",
        "credentials.json",
        "aws_credentials",
        "client.credentials.yaml",
        "credentials-prod.yml",
        "token",
        "tokens.txt",
        "credential",
        "token.sh",
        "credentials.ini",
        "credentials.env",
        "token.cfg",
        "aws_credentials.csv",
        "Credentials.json",
        "GITHUB_TOKEN",
        "server.PEM",
        "ID_RSA",
        ".ENV",
        "github_token",
        "my-token_cache.json",
        "server.pem",
        "tls.key",
        "id_rsa",
        "id_ed25519.pub",
        "id_rsa_work",
    )
    assert [n for n in names if not agy_session.secret_name(n)] == []
    assert [n for n in names if not denied_by_name(n)] == []

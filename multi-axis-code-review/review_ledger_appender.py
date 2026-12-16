"""The `append`/`harvest` command runner shared by the
`review_ledger.py append` suites."""
# test-only: the review_ledger append suites'

import json

from review_ledger_support import Env, build_cost_fixture
from review_ledger_transcript_support import (
    SKILLS_PROJ,
    finding,
    transcript,
    usage,
    write_jsonl,
    wt,
)


class Appender(Env):
    """The cost fixture's cache and transcripts, and the `append`/`harvest` commands over them."""

    def __init__(self, tmp):
        super().__init__(tmp)
        self.cache, self.tr = build_cost_fixture(tmp)

    def append(self, ticket, rtype, rnd=1, repo="skills", cache=None, tr=None):
        return self.run(
            "append",
            "--repo",
            repo,
            "--ticket",
            ticket,
            "--type",
            rtype,
            "--round",
            rnd,
            "--cache",
            cache or self.cache,
            "--transcripts",
            tr or self.tr,
            "--ledger",
            self.ledger,
        )

    def ok(self, *a, **k):
        r = self.append(*a, **k)
        assert r.returncode == 0, r.stderr
        return r

    def harvest(self, tr=None):
        r = self.run(
            "harvest",
            "--cache",
            self.cache,
            "--transcripts",
            tr or self.tr,
            "--ledger",
            self.ledger,
            "--review-file",
            self.tmp / "h.md",
        )
        assert r.returncode == 0, r.stderr
        return r

    def harvested(self):
        other = self.tmp / "harvested.jsonl"
        r = self.run(
            "harvest",
            "--cache",
            self.cache,
            "--transcripts",
            self.tr,
            "--ledger",
            other,
            "--review-file",
            self.tmp / "h.md",
        )
        assert r.returncode == 0, r.stderr
        return {r["row_id"]: r for r in map(json.loads, other.read_text().splitlines())}

    def shared_pair(self):
        write_jsonl(
            self.cache / "skills" / "findings-standards-420.jsonl",
            [finding("S1", "hard", "a.py", "Duplicated loader helper")],
        )
        write_jsonl(
            self.cache / "skills" / "findings-spec-420.jsonl",
            [finding("P1", "hard", "a.py", "loader helper duplicated", axis="spec")],
        )
        for axis, agent in (("Standards", "s"), ("Spec", "p")):
            transcript(
                self.tr,
                wt(SKILLS_PROJ, 420),
                agent,
                f"{axis} review #420",
                "Repo: x",
                [("2026-09-20T10:00:00Z", "m1", usage(1, 1, 1, 1))],
            )

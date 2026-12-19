"""`harvest`: merging what it read into the ledger without losing what `append` wrote."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ledger_harvest import harvest_cache, review_file_text
from ledger_outcomes import mark_overlap
from ledger_schema import (
    DEFAULT_TRANSCRIPTS,
    REVIEWER_TYPES,
    _findings_field,
    is_gemini,
)
from ledger_store import update_ledger


def rescore(ledger: dict, ticket: tuple, matches: list | None = None) -> None:
    """Re-split overlap credit across every reviewer row of one (repo, ticket) in the ledger,
    appending each cross-reviewer match to `matches`. Only rows of reviewer types, Gemini
    included: a mutation row is not ours to re-score."""
    mark_overlap(
        [
            r
            for r in ledger.values()
            if (r.get("repo"), r.get("ticket")) == ticket
            and (r.get("type") in REVIEWER_TYPES or is_gemini(r.get("type")))
        ],
        [] if matches is None else matches,
        [],
    )


def _known(field) -> bool:
    return isinstance(field, dict) and field.get("status") == "known"


def _keep_known(old: dict, new: dict) -> dict:
    """`new`, a harvest's rebuild of the row `old` that `append` wrote, kept `append`. When the
    rebuild read every source `old` counted, its known cost fields and model win, since it may
    also hold a retry or a transcript that grew after the append; otherwise `old`'s known
    ones win. `old`'s findings, or a finding's outcome with the label mappings, fill in what `new`
    reads as unknown."""
    complete = set(old["status"]["sources"]) <= set(new["status"]["sources"])
    status = {
        **new["status"],
        "fields": dict(new["status"]["fields"]),
        "sources": list(
            dict.fromkeys(new["status"]["sources"] + old["status"]["sources"])
        ),
    }
    if _known(_findings_field(old)) and not _known(_findings_field(new)):
        # The findings source itself is gone (a Gemini `.out` pruned before its record): keep them whole.
        findings = old["findings"]
        status["fields"]["findings"], status["mappings"] = (
            _findings_field(old),
            old["status"]["mappings"],
        )
    else:
        known_outcomes = {
            f["id"]: f for f in old.get("findings", []) if f.get("outcome") != "unknown"
        }
        findings = [
            {
                **f,
                **{
                    k: known_outcomes[f["id"]][k]
                    for k in ("outcome", "outcome_status", "partial")
                },
            }
            if f["outcome"] == "unknown" and f["id"] in known_outcomes
            else f
            for f in new["findings"]
        ]
        if findings != new["findings"]:
            # One dispositions sidecar serves the whole ticket, so a restored outcome means the rebuild
            # joined none and mapped no label: the labels mapped are the ones `old` recorded.
            status["mappings"] = old["status"]["mappings"]
    # A rebuild can read fewer transcripts than append summed, or one from a round whose sidecar is gone.
    kept_cost = {
        k: v
        for k, v in (old.get("cost") or {}).items()
        if _known(v) and not (complete and _known(new["cost"].get(k)))
    }
    row = {
        **new,
        "origin": "append",
        "status": status,
        "findings": findings,
        "cost": {**new["cost"], **kept_cost},
    }
    # The hash dates the row to the sidecar `append` read; a rebuild must not re-date it to a rewritten one.
    if old.get("sidecar_sha256"):
        row["sidecar_sha256"] = old["sidecar_sha256"]
    if old.get("model") and not (complete and new.get("model")):
        row["model"], status["fields"]["model"] = (
            old["model"],
            old["status"]["fields"]["model"],
        )
    return row


def merge_harvest(ledger: dict, rows: list[dict]) -> tuple[int, list[dict]]:
    """Replace every earlier harvest row with `rows`, never losing a row `append` wrote: the
    review cache is pruned after 14 days, so a later harvest may have nothing to rebuild it
    from. A rebuilt appended row stays `append`, so that later harvest keeps it, re-splitting only
    its overlap credit. Returns (rows written, the overlap matches of every ticket an appended row is on)."""
    for k in [k for k, r in ledger.items() if r.get("origin") == "harvest"]:
        del ledger[k]
    written, matches = 0, []
    for r in rows:
        old = ledger.get(r["row_id"])
        if old and old.get("origin") == "append":
            # A refusal is the controller's ruling on a run, which the record alone does not say: keep it.
            if not old.get("refusal"):
                ledger[r["row_id"]], written = _keep_known(old, r), written + 1
        else:
            ledger[r["row_id"]], written = r, written + 1
    # A ticket's harvested findings were scored without its appended rows the harvest could not rebuild.
    for ticket in {
        (r.get("repo"), r.get("ticket"))
        for r in ledger.values()
        if r.get("origin") == "append"
    }:
        rescore(ledger, ticket, matches)
    return written, matches


def _match_key(m: dict) -> tuple:
    """One overlap match, whichever of its two findings `mark_overlap` met first."""
    return m["repo"], m["ticket"], frozenset((m["a"], m["b"]))


def cmd_harvest(args) -> int:
    try:
        transcripts, missing = args.transcripts, None
        if transcripts is None:
            transcripts = DEFAULT_TRANSCRIPTS
            if not transcripts.is_dir():
                transcripts, missing = (
                    None,
                    f"transcripts tree not found: {DEFAULT_TRANSCRIPTS}",
                )
        elif not transcripts.is_dir():
            raise FileNotFoundError(f"transcripts tree not found: {transcripts}")
        merged = []

        def harvest_into(ledger: dict) -> None:
            # Under the ledger's lock, so no append lands between reading what is held and the merge.
            # A transcript an appended row holds is counted there, whichever row it would join here.
            held = {
                s: r["row_id"]
                for r in ledger.values()
                if r.get("origin") == "append"
                for s in r.get("status", {}).get("sources", [])
            }
            rows, facts = harvest_cache(args.cache, transcripts, missing, held=held)
            merged.append((facts, *merge_harvest(ledger, rows)))

        update_ledger(args.ledger, harvest_into)
        facts, written, rescored = merged[0]
        seen = {_match_key(m) for m in facts["matches"]}
        for m in rescored:  # a match with an appended row the harvest could not rebuild
            if _match_key(m) not in seen:
                seen.add(_match_key(m))
                facts["matches"].append(m)
    except (FileNotFoundError, ValueError) as e:
        print(f"review_ledger: {e}", file=sys.stderr)
        return 2
    review = args.review_file or args.ledger.with_suffix(".review.md")
    review.write_text(review_file_text(facts))
    print(
        f"harvested {written} rows into {args.ledger}; {sum(facts['unmapped'].values())} unmapped values, "
        f"{len(facts['matches'])} overlap matches, {len(facts['unharvested'])} sidecars not harvested, "
        f"{len(facts['skipped'])} skipped lines or duplicates, "
        f"{len(facts['unattributed'])} transcripts not attributed, listed in {review}"
    )
    return 0

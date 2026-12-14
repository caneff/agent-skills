"""Harvest of a review cache: sidecar reading, one row per run, and the review file."""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "docs" / "research"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from ledger_costs import attach_costs, read_transcripts
from ledger_gemini import harvest_gemini
from ledger_outcomes import (
    _OE_ID_RE,
    _ROUND_ID_RE,
    TITLE_MATCH_JACCARD,
    HarvestFacts,
    Joined,
    Mapping,
    _dispositions_group,
    _finding_entry,
    _name_tickets,
    _RepoHarvest,
    findings_name,
    mark_overlap,
    normalise_outcome,
)
from ledger_schema import _dict_line, _norm_repo, new_row
from review_cache import fold_repo
from sidecar_records import load_jsonl
from tally_review_axes import find_gemini_records, find_sidecar_files


def _read_sidecar(path: Path, skipped: list) -> tuple[list[dict], int]:
    """(dict lines, number of unreadable lines); the loss is recorded in `skipped`."""
    rows = load_jsonl(path, _dict_line)
    nonblank = sum(
        1 for line in path.read_text(errors="replace").splitlines() if line.strip()
    )
    lost = nonblank - len(rows)
    if lost:
        skipped.append(f"{path.parent.name}/{path.name}: {lost} unreadable line(s)")
    return rows, lost


def _claim_row_id(
    seen: set[str],
    repo_dir: str,
    repo: str,
    ticket,
    row_type: str,
    rnd: int,
    run_id: str,
) -> tuple[str, str]:
    """(row id, run id) of a new row, claimed in `seen`. Two cache directories the alias fold
    puts on one repo can name one run alike: the later one's run id carries its directory."""
    row_id = f"{repo}/{ticket}/{row_type}/{rnd}/{run_id}"
    if row_id in seen:
        run_id = f"{repo_dir}:{run_id}"
        row_id = f"{repo}/{ticket}/{row_type}/{rnd}/{run_id}"
    seen.add(row_id)
    return row_id, run_id


def _select_pairs(cache: Path, only: tuple[str, int] | None) -> list[tuple[str, str]]:
    """Every (cache directory, file name) a harvest reads; `only` narrows to one repo's ticket."""
    pairs = find_sidecar_files(cache)  # FileNotFoundError when the cache is missing
    gemini_pairs = find_gemini_records(cache)
    if only:
        gemini_pairs = [
            (d, n)
            for d, n in gemini_pairs
            if fold_repo(d) == fold_repo(only[0])
            and re.fullmatch(rf"gemini-adversarial-{only[1]}-.+\.json", n)
        ]
    if not pairs and not gemini_pairs:
        raise ValueError(
            f"no findings or dispositions sidecars or Gemini records under {cache}"
        )
    if only:  # a cache directory name is literal; only a transcript's project directory loses `_` and `.`
        pairs = [
            (d, n)
            for d, n in pairs
            if fold_repo(d) == fold_repo(only[0]) and only[1] in _name_tickets(n)
        ]
    return pairs + gemini_pairs


def _read_dispositions(
    cache: Path, repo_dir: str, names: list[str], facts: HarvestFacts
) -> dict[str, dict[str, dict]]:
    """Pass 1: each `dispositions-<group>.jsonl` of one cache directory, as {group: {id: line}}."""
    dispositions: dict[str, dict[str, dict]] = {}
    for name in sorted(names):
        if not name.startswith("dispositions-"):
            continue
        group = _dispositions_group(name)
        if group is None:
            facts.unharvested.append(f"{repo_dir}/{name}")
            continue
        table: dict[str, dict] = {}
        for d in _read_sidecar(cache / repo_dir / name, facts.skipped)[0]:
            if not isinstance(d.get("id"), str):
                facts.skipped.append(
                    f"{repo_dir}/{name}: disposition without a string id"
                )
            elif d["id"] in table:
                facts.skipped.append(
                    f"{repo_dir}/{name}: duplicate disposition id {d['id']} (the later line wins)"
                )
                table[d["id"]] = d
            else:
                table[d["id"]] = d
        dispositions[group] = table
    return dispositions


def _findings_file_status(raw_findings: list, lost: int) -> dict:
    if lost:
        return {
            "status": "unknown",
            "reason": f"{lost} unreadable line(s) in the sidecar",
        }
    if not raw_findings:
        return {
            "status": "unknown",
            "reason": "sidecar is empty: nothing found, or nothing written",
        }
    return {"status": "known"}


def _harvest_findings_file(
    cache: Path,
    repo_dir: str,
    repo: str,
    name: str,
    parsed: tuple,
    state: _RepoHarvest,
    seen_ids: set[str],
) -> list[dict]:
    """Pass 2: the rows of one `findings-*` sidecar, one per (type, round) its finding ids name,
    each finding joined to its disposition."""
    axis, group, name_round = parsed
    tickets = [int(t) for t in group.split("-")]
    # A mapping the file name carries is every row's of this file, and counted once.
    file_mappings = (
        [Mapping("verify", "verification (axis in filename)")]
        if axis == "verify"
        else []
    )
    state.facts.mappings.update(file_mappings)
    base = "verification" if axis in ("verify", "verification") else axis
    path = cache / repo_dir / name
    raw_findings, lost = _read_sidecar(path, state.facts.skipped)
    by_type: dict[tuple[str, int], list] = {(base, name_round): []}
    file_dispositions = state.dispositions.get(group)
    row_mappings: dict[tuple[str, int], list] = {}
    for raw in raw_findings:
        if not all(
            isinstance(raw.get(k), str) and raw[k]
            for k in ("id", "severity", "file", "title")
        ):
            state.facts.skipped.append(
                f"{repo_dir}/{name}: finding without id/severity/file/title"
            )
            lost += 1
            continue
        if (group, raw["id"]) in state.seen_finding_ids:
            state.facts.skipped.append(
                f"{repo_dir}/{name}: duplicate finding id {raw['id']} for ticket {group} "
                "(both kept; they join the same disposition)"
            )
        state.seen_finding_ids.add((group, raw["id"]))
        row_type = (
            "over-engineering"
            if base == "standards" and _OE_ID_RE.match(raw["id"])
            else base
        )
        rm = _ROUND_ID_RE.match(raw["id"])
        key = (row_type, int(rm.group(1)) if rm else name_round)
        if file_dispositions is None:
            joined_outcome = Joined.unknown(f"no dispositions file for ticket {group}")
        elif raw["id"] not in file_dispositions:
            joined_outcome = Joined.unknown(f"no disposition line for {raw['id']}")
        else:
            state.joined.add((group, raw["id"]))
            joined_outcome = normalise_outcome(file_dispositions[raw["id"]])
        state.facts.tally(joined_outcome.mapping, row_mappings.setdefault(key, []))
        by_type.setdefault(key, []).append(
            _finding_entry(
                raw["id"], raw["severity"], joined_outcome, raw["file"], raw["title"]
            )
        )
    # A file named for round 1 whose every id says round 2 holds no round-1 run.
    base_key = (base, name_round)
    other_rounds = [row_key[1] for row_key in by_type if row_key != base_key]
    if not by_type[base_key] and other_rounds and name_round not in other_rounds:
        del by_type[base_key]
    findings_status = _findings_file_status(raw_findings, lost)
    rows = []
    for (row_type, rnd), findings in by_type.items():
        row_id, run_id = _claim_row_id(
            seen_ids, repo_dir, repo, tickets[0], row_type, rnd, path.stem
        )
        sources = [f"{repo_dir}/{name}"]
        if file_dispositions is not None:
            sources.append(f"{repo_dir}/dispositions-{group}.jsonl")
        rows.append(
            new_row(
                row_id,
                repo,
                tickets,
                row_type,
                rnd,
                run_id,
                findings,
                findings_status,
                sources,
                mappings=file_mappings + row_mappings.get((row_type, rnd), []),
            )
        )
    return rows


def harvest_cache(
    cache: Path,
    transcripts: Path | None,
    missing: str | None = None,
    only: tuple[str, int] | None = None,
    held: dict[str, str] | None = None,
) -> tuple[list[dict], dict]:
    """(rows, review-file facts) for a whole cache tree. `transcripts` is the tree the
    Claude reviewers' cost is read from; None means there is none, for the reason `missing`.
    `only` is (repo, ticket): harvest just that ticket's sidecars and transcripts, which is
    what `append` does, so its rows are the ones a full harvest writes. `held` maps each
    transcript an appended row already counts to that row's id: no other row is costed from it
    Three passes per cache directory: dispositions, findings files, Gemini records; then the
    transcripts cost the rows."""
    pairs = _select_pairs(cache, only)
    by_repo: dict[str, list[str]] = {}
    for repo_dir, name in pairs:
        by_repo.setdefault(repo_dir, []).append(name)
    rows: list[dict] = []
    gemini_rows: list[
        dict
    ] = []  # costed from their own records, so kept out of the transcript join
    seen_ids: set[str] = set()
    facts = HarvestFacts()
    orphans: list[str] = []
    for repo_dir in sorted(by_repo):
        repo = fold_repo(repo_dir)
        dispositions = _read_dispositions(cache, repo_dir, by_repo[repo_dir], facts)
        state = _RepoHarvest(dispositions, facts)
        for name in sorted(by_repo[repo_dir]):
            if not name.startswith("findings-"):
                continue
            parsed = findings_name(name)
            if parsed is None:
                facts.unharvested.append(f"{repo_dir}/{name}")
                continue
            rows += _harvest_findings_file(
                cache, repo_dir, repo, name, parsed, state, seen_ids
            )
        for r in harvest_gemini(cache / repo_dir, repo, by_repo[repo_dir], state):
            r["row_id"], r["run_id"] = _claim_row_id(
                seen_ids,
                repo_dir,
                repo,
                r["ticket"],
                r["type"],
                r["round"],
                r["run_id"],
            )
            gemini_rows.append(r)
        for group, table in sorted(dispositions.items()):
            orphans.extend(
                f"{repo_dir} #{group} `{fid}` ({table[fid].get('outcome')})"
                for fid in sorted(table)
                if (group, fid) not in state.joined
            )
    wanted = {t for r in rows for t in r["tickets"]} if only else None
    runs, unattributed, ignored = (
        read_transcripts(transcripts, wanted) if transcripts else ([], [], 0)
    )
    if only:  # a ticket number repeats across repos
        runs = [
            r
            for r in runs
            if _norm_repo(fold_repo(r["repo"])) == _norm_repo(fold_repo(only[0]))
        ]
    new_rows, listed = attach_costs(rows, runs, missing, held)
    rows += new_rows + gemini_rows
    rows.sort(key=lambda r: r["row_id"])
    matches: list[dict] = []
    restatements: list[dict] = []
    mark_overlap(rows, matches, restatements)
    return rows, {
        **listed,
        "restatements": restatements,
        "unattributed": sorted(unattributed),
        "ignored": ignored,
        "mappings": facts.mappings,
        "unmapped": facts.unmapped,
        "matches": matches,
        "orphans": sorted(set(orphans)),
        "skipped": sorted(set(facts.skipped)),
        "unharvested": sorted(facts.unharvested),
    }


def review_file_text(facts: dict) -> str:
    def table(counter):
        return (
            "\n".join(
                f"- `{k.source}` -> {k.to}: {n}" for k, n in sorted(counter.items())
            )
            or "- none"
        )

    def bullets(items):
        return "\n".join(f"- {i}" for i in items) or "- none"

    def match_lines(found):
        return (
            "\n".join(
                f'- {m["repo"]} #{m["ticket"]} `{m["file"]}`: {m["a"].type} {m["a"].id} "{m["a"].title}"'
                f' = {m["b"].type} {m["b"].id} "{m["b"].title}"'
                for m in sorted(
                    found, key=lambda m: (m["repo"], m["ticket"], m["a"], m["b"])
                )
            )
            or "- none"
        )

    matches = match_lines(facts["matches"])
    return "\n".join(
        [
            "# Review ledger harvest: review file",
            "",
            "## Label mappings applied",
            table(facts["mappings"]),
            "",
            "## Unmapped values",
            table(facts["unmapped"]),
            "",
            f"## Overlap matches ({len(facts['matches'])})",
            f"Rule: same file, and the word sets of the two normalised titles overlap by at least "
            f"{TITLE_MATCH_JACCARD} (Jaccard); matches chain transitively; findings group by ticket.",
            matches,
            "",
            f"## Verification restatements ({len(facts['restatements'])})",
            "A verification finding matching another reviewer's finding (same rule) is a restatement: it earns no "
            "credit and leaves that finding unique (ruling 8).",
            match_lines(facts["restatements"]),
            "",
            "## Dispositions with no finding",
            bullets(facts["orphans"]),
            "",
            "## Sidecars not harvested (file name off the harvested patterns)",
            bullets(facts["unharvested"]),
            "",
            "## Skipped lines and duplicates",
            bullets(facts["skipped"]),
            "",
            "## Rows with more than one transcript",
            "Summed. Two or more can be a retried reviewer, or a transcript joined to the wrong row.",
            bullets(facts["multi"]),
            "",
            "## Transcripts behind a key several sidecar rows share",
            "Not summed into any row: which sidecar row a transcript belongs to cannot be told.",
            bullets(facts["shared"]),
            "",
            "## Transcripts not attributed",
            f"{facts['ignored']} transcript(s) of other agent types were out of scope and are not listed.",
            bullets(facts["unattributed"]),
            "",
        ]
    )

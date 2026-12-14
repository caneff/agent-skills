"""The review cache as `fix_check.py` reads it: each review round's findings sidecar and marker,
the ledger rows behind them, and a Gemini record from before that pass was retired. `findings` is
the one entry point; the rules it enforces are stated in `fix_check.py`'s docstring."""

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "multi-axis-code-review"))
import review_cache
import review_ledger

AXES = ("standards", "spec", "correctness")
RATINGS = ("CONFIRMED", "PLAUSIBLE")


class Unanswerable(Exception):
    """The environment cannot answer (git, gh or the cache): exit 2, not a verdict.
    Defined here so these readers and `fix_check.py`, which imports them, share one."""


def read_lines(path):
    """The non-blank lines of a file, or None when it is absent."""
    try:
        return [
            (n, line)
            for n, line in enumerate(Path(path).read_text().splitlines(), 1)
            if line.strip()
        ]
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as exc:
        raise Unanswerable(f"{path} is unreadable: {exc}") from exc


def json_object(line):
    try:
        obj = json.loads(line)
    except ValueError:
        return None
    return obj if isinstance(obj, dict) else None


def findings(reviews, n, fresh):
    """Every finding id of ticket `n`'s review, as `(ids, problems, notes)`. An id raised twice is
    in `ids` twice and named in `problems`. `fresh(path)` is the caller's age rule: None for a file
    of this dispatch, else the problem with it."""
    rowed, skipped = _ledger_types(reviews, n)
    problems, notes = [], []
    ids = _axis_findings(reviews, n, fresh, rowed, skipped, problems)
    ids += _gemini_findings(reviews, n, fresh, problems, notes)
    problems.extend(
        f"{fid} is raised twice across the findings sidecars"
        for fid in sorted({i for i in ids if ids.count(i) > 1})
    )
    return ids, problems, notes


def _ledger_types(reviews, n):
    """What the ledger holds for ticket `n` of this repo: `(ran, skipped)`. `ran` maps each review
    `(type, round)` with a row that ran to the set of `sidecar_sha256` its rows carry (a row written
    before the digest field carries none, so adds none; a row with no
    `round` is round 1, one with a malformed `round` counts for none);
    `skipped` is the types it records as not run, which excuses round 1
    only. A skip row is no evidence a review ran."""
    repo = review_cache.fold_repo(Path(reviews).name)
    try:
        rows = review_ledger.read_ledger(review_ledger.DEFAULT_LEDGER)
    except FileNotFoundError:
        return {}, set()
    except ValueError as exc:
        raise Unanswerable(str(exc)) from exc
    mine = [
        r
        for r in rows
        if r.get("repo") == repo and n in (r.get("tickets") or [r.get("ticket")])
    ]
    skipped = {
        r["type"]
        for r in mine
        if r["status"]["fields"]["findings"]["status"] == "skipped"
    }
    ran = {}
    for r in mine:
        rnd = r.get("round", 1)  # a row from before the field is round 1
        if not isinstance(rnd, int) or isinstance(rnd, bool) or rnd < 1:
            continue  # a malformed round vouches for no sidecar
        # A skip row records round 1 not run (`append --skip-reason` is round 1 only): it
        # discards round 1's ran rows, never a later round's.
        if r["type"] not in skipped or rnd > 1:
            digests = ran.setdefault((r["type"], rnd), set())
            if isinstance(r.get("sidecar_sha256"), str):
                digests.add(r["sidecar_sha256"])
    return ran, skipped


def _axis_rounds(reviews, n, axis):
    """Each review round of `axis` present in the cache as `{round: [file stems]}`: round 1 always
    (its absence is the check's to report), and every later round that left a sidecar or a marker,
    read through `review_ledger.findings_name`, the one parser of the `-rK` names (#1576). A round
    spelled two ways (`-r2` and `-round2`) lists both, so neither is left unread."""
    rounds = {1: [f"findings-{axis}-{n}"]}
    try:
        names = [p.name for p in Path(reviews).iterdir()]
    except OSError as exc:
        raise Unanswerable(f"{reviews} is unreadable: {exc}") from exc
    for name in sorted(names):
        stem, ext = Path(name).stem, Path(name).suffix
        if ext not in (".jsonl", ".done"):
            continue
        parsed = review_ledger.findings_name(stem + ".jsonl")
        if parsed and parsed[0] == axis and parsed[1] == str(n) and parsed[2] > 1:
            stems = rounds.setdefault(parsed[2], [])
            if stem not in stems:
                stems.append(stem)
    return dict(sorted(rounds.items()))


def _axis_findings(reviews, n, fresh, rowed, skipped, problems):
    ids = []
    for axis in AXES:
        for rnd, stems in _axis_rounds(reviews, n, axis).items():
            for stem in stems:
                ids += _round_findings(
                    reviews, n, fresh, axis, rnd, stem, rowed, skipped, problems
                )
    return ids


def _round_findings(reviews, n, fresh, axis, rnd, stem, rowed, skipped, problems):
    """The finding ids of one round of one axis, its problems appended. Round 1 of a skipped axis
    needs no sidecar; a later round is never excused by that skip row."""
    name, marker = f"{stem}.jsonl", f"{stem}.done"
    path = str(Path(reviews) / name)
    lines = read_lines(path)
    if lines is None and rnd == 1 and axis in skipped:
        return []
    if lines is None and rnd > 1:
        if (Path(reviews) / marker).exists():
            problems.append(
                f"{marker} has no sidecar {name} — round {rnd} of the {axis} review left a "
                "marker and no findings"
            )
        return []
    if lines is None:
        problems.append(
            f"{name} is missing — that reviewer never ran, and the ledger "
            "records no skip for it"
        )
        return []
    append = (
        f"review_ledger.py append --repo {Path(reviews).name} --ticket {n} "
        f"--type {axis}" + (f" --round {rnd}" if rnd > 1 else "")
    )
    digests = rowed.get((axis, rnd))
    if digests is None:
        problems.append(
            f"no ledger row for the {axis} review of #{n}{f' round {rnd}' if rnd > 1 else ''} "
            f"under repo {Path(reviews).name}, though {name} exists — a skip row is "
            f"not one: {append}"
        )
    elif review_ledger.sidecar_digest(path) not in digests:
        problems.append(
            f"the ledger carries no row for this wave's {name}: no {axis} row of #{n} holds "
            "its sha256 — the row is an earlier dispatch's or predates the field, or the "
            f"sidecar changed after its append; re-append: {append}"
        )
    if not (Path(reviews) / marker).exists():
        problems.append(
            f"{name} has no completion marker {marker} — a reviewer that crashed or "
            "was cut off leaves an empty or truncated sidecar too"
        )
        return []
    ids = []
    for stale in (fresh(path), fresh(Path(reviews) / marker)):
        if stale:
            problems.append(stale)
    for num, line in lines:
        obj = json_object(line)
        if obj is None or not isinstance(obj.get("id"), str) or not obj["id"].strip():
            problems.append(f"{name}:{num} is not a finding line with an id")
        elif axis == "correctness" and "rating" not in obj:
            problems.append(
                f"{name}:{num} has no rating, which a correctness finding carries in its "
                "sidecar (#1230)"
            )
        elif axis == "correctness" and obj["rating"] not in RATINGS:
            problems.append(
                f"{name}:{num} rating {obj['rating']!r} is not CONFIRMED or PLAUSIBLE"
            )
        else:
            ids.append(obj["id"])
    return ids


def _gemini_findings(reviews, n, fresh, problems, notes):
    """The finding ids of a Gemini pass recorded before the pass was retired (#2582). No record is
    no pass: the wave has none now, so its absence asks for nothing."""
    record = str(Path(reviews) / f"gemini-adversarial-{n}-gate.json")
    out_name = f"gemini-adversarial-{n}-gate.out"
    if not Path(record).exists():
        return []
    try:
        with Path(record).open() as fh:
            rec = json.load(fh)
    except (OSError, ValueError) as exc:
        problems.append(f"{Path(record).name} is unreadable: {exc}")
        return []
    if not isinstance(rec, dict) or rec.get("status") != 0:
        notes.append(
            f"gemini pass refused (status {rec.get('status') if isinstance(rec, dict) else '?'}), "
            "its findings are not required"
        )
        return []
    if rec.get("launch_sha") != rec.get("completion_sha"):
        notes.append(
            "gemini pass refused (the branch moved while it read), its findings are not required"
        )
        return []
    try:
        found, why = review_ledger.parse_gemini_out(
            (Path(reviews) / out_name).read_text()
        )
    except (OSError, UnicodeDecodeError) as exc:
        problems.append(f"{out_name} is unreadable: {exc}")
        return []
    for stale in (fresh(record), fresh(str(Path(reviews) / out_name))):
        if stale:
            problems.append(stale)
    if found is None:
        problems.append(f"{out_name} cannot be read as findings: {why}")
        return []
    return [f"gemini-gate-{k}" for k in range(1, len(found) + 1)]

"""The ledger file: rows, lock, corrections, migrate, read and write."""

from __future__ import annotations

import fcntl
import hashlib
import io
import json
import os
import sys
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ledger_fields import _unknown_field, with_mutation_fields
from ledger_schema import (
    ARCHIVED_NAME,
    ARCHIVED_PREFIX,
    CORRECTION_TYPE,
    DISPOSITION_TYPE,
    MUTATION_OUTCOMES,
    MUTATION_TYPES,
    REVIEW_TYPES,
)


def check_row_type(row: dict, where: str) -> None:
    """Raise ValueError naming a row type this reader does not know: skipped, the row would read
    as a review that never ran."""
    row_type = row.get("type")
    if row_type in (*REVIEW_TYPES, CORRECTION_TYPE, DISPOSITION_TYPE):
        return
    hint = (
        f" (a {ARCHIVED_NAME} row: `review_ledger.py migrate` archives it)"
        if str(row_type).startswith(ARCHIVED_PREFIX)
        else ""
    )
    raise ValueError(f"{where}: unknown row type {row_type!r}{hint}")


def read_ledger_raw(path: Path) -> list[dict]:
    """Every line of a ledger as written, correction rows included; a line that is not a JSON
    object fails loud, since the ledger also holds rows no harvest can rebuild. Only the writer
    (`update_ledger`) and `correct` read this; every other reader wants `read_ledger`."""
    rows = []
    for n, line in enumerate(path.read_text().splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as e:
            raise ValueError(f"{path}:{n}: not valid JSON ({e})") from e
        if not isinstance(row, dict):
            raise ValueError(f"{path}:{n}: not a JSON object")
        check_row_type(row, f"{path}:{n}")
        rows.append(row)
    return rows


def row_digest(row: dict) -> str:
    """The sha256 of a row as written: what a correction is made against."""
    return hashlib.sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()


def check_correctable(target: dict | None, row_id: str) -> None:
    """Raise ValueError unless `target` is a mutation row: the one rule of what a correction can
    name, shared by the writer (`cmd_correct`) and the reader (`fold_corrections`)."""
    if target is None:
        raise ValueError(f"no row {row_id} in the ledger")
    if target.get("type") not in MUTATION_TYPES:
        raise ValueError(
            f"{row_id} is a {target.get('type')} row; only a mutation row's outcome is corrected"
        )


def fold_corrections(rows: list[dict]) -> list[dict]:
    """The ledger as every reader sees it, worker dispositions folded in too: a
    `worker-disposition` row becomes its worker-mutation row's `disposition` (the
    highest-numbered wins), and one naming anything else raises ValueError, never dropped.
    Each `correction` row supersedes the mutation row
    it names by id, the highest-numbered correction of a row winning. The superseded row's
    outcome is replaced and the row keeps a `corrected` note; the correction rows themselves are
    not returned. A correction applies only to the row as it stood when it was written
    (`target_sha256`): a mutation re-run under the same id replaces that row, and a correction
    made against the old one is listed in the new row's `stale_corrections` and changes nothing,
    since the new run's outcome is the newer fact. A correction whose target is absent, is not a
    mutation row or carries an outcome no mutation has raises ValueError, never reads as nothing:
    the false row would then stand unnoticed."""
    held = {
        r.get("row_id"): r
        for r in rows
        if r.get("type") not in (CORRECTION_TYPE, DISPOSITION_TYPE)
    }
    latest: dict[str, dict] = {}
    stale: dict[str, list[str]] = {}
    for c in rows:
        if c.get("type") != CORRECTION_TYPE:
            continue
        try:
            check_correctable(held.get(c.get("corrects")), c.get("corrects"))
        except ValueError as e:
            raise ValueError(f"correction {c.get('row_id')}: {e}") from None
        if c.get("outcome") not in MUTATION_OUTCOMES:
            raise ValueError(
                f"correction {c.get('row_id')} has outcome {c.get('outcome')!r}, "
                f"not one of {', '.join(MUTATION_OUTCOMES)}"
            )
        if c.get("target_sha256") != row_digest(held[c["corrects"]]):
            stale.setdefault(c["corrects"], []).append(c["row_id"])
        elif c["corrects"] not in latest or c.get("seq", 0) >= latest[
            c["corrects"]
        ].get("seq", 0):
            latest[c["corrects"]] = c
    disposed: dict[str, dict] = {}
    for d in rows:
        if (
            d.get("type") == DISPOSITION_TYPE
            and (held.get(d.get("disposes")) or {}).get("type") != "worker-mutation"
        ):
            raise ValueError(
                f"disposition {d.get('row_id')} names {d.get('disposes')!r}, which is not a worker-mutation row"
            )
        if d.get("type") == DISPOSITION_TYPE and (
            d["disposes"] not in disposed
            or d.get("seq", 0) >= disposed[d["disposes"]].get("seq", 0)
        ):
            disposed[d["disposes"]] = d
    folded = []
    for r in rows:
        if r.get("type") in (CORRECTION_TYPE, DISPOSITION_TYPE):
            continue
        if d := disposed.get(r.get("row_id")):
            r = {
                **r,
                "disposition": {
                    "status": "known",
                    "disposition": d["disposition"],
                    "reason": d["reason"],
                    "sha": d.get("sha"),
                },
            }
        won = latest.get(r.get("row_id"))
        if won:
            r = {
                **r,
                "outcome": won["outcome"],
                "corrected": {
                    "from": r.get("outcome"),
                    "by": won["row_id"],
                    "reason": won.get("reason"),
                },
                "failing_test": _unknown_field(
                    f"the outcome was corrected to {won['outcome']} after the row was written"
                ),
            }
        if r.get("row_id") in stale:
            r = {**r, "stale_corrections": stale[r["row_id"]]}
        folded.append(r)
    return folded


MAX_WALL_SECONDS = 86_400  # one day: no review or mutation runs that long (#2113)


def bound_wall_clock(rows: list[dict]) -> list[dict]:
    """`rows` with any known wall clock over `MAX_WALL_SECONDS` served as `unknown`, with the
    reason: a value that large is a timestamp written where a duration belongs (#2113), and a
    sum over it is wrong. The ledger file is not edited (#1658)."""
    bounded = []
    for r in rows:
        wall = (r.get("cost") or {}).get("wall_clock")
        if (
            isinstance(wall, dict)
            and wall.get("status") == "known"
            and isinstance(wall.get("seconds"), (int, float))
            and wall["seconds"] > MAX_WALL_SECONDS
        ):
            why = (
                f"recorded {wall['seconds']}s, over the {MAX_WALL_SECONDS}s bound: "
                "likely a timestamp written as a duration; not summed"
            )
            r = {
                **r,
                "cost": {
                    **r["cost"],
                    "wall_clock": {"status": "unknown", "reason": why},
                },
            }
        bounded.append(r)
    return bounded


def read_ledger(path: Path) -> list[dict]:
    """The rows every reader of the ledger sees: `read_ledger_raw` with corrections folded in
    (`fold_corrections`) and an over-bound wall clock served as unknown (`bound_wall_clock`)."""
    return [
        with_mutation_fields(r)
        for r in bound_wall_clock(fold_corrections(read_ledger_raw(path)))
    ]


@contextmanager
def _ledger_lock(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_name(path.name + ".lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _replace(path: Path, data: bytes) -> None:
    """Put `data` at `path` whole: a reader sees the old file or the new one."""
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    with tmp.open("wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(path)


def update_ledger(path: Path, change) -> None:
    """The one writer of rows: `change` edits {row_id: row} in place, under a lock, and the
    result replaces the file whole. `harvest` and `append` both come through here because three
    reviewers finish together and a harvest can overlap them; two plain read-modify-writes lose a row.
    A ledger that is not valid JSON, or holds an unknown row type, raises ValueError and is left
    as found."""
    with _ledger_lock(path):
        rows = {r["row_id"]: r for r in read_ledger_raw(path)} if path.exists() else {}
        change(rows)
        _replace(
            path,
            "".join(
                json.dumps(rows[k], sort_keys=True) + "\n" for k in sorted(rows)
            ).encode(),
        )


def archive_retired_rows(path: Path) -> tuple[int, Path]:
    """Move every ARCHIVED_PREFIX line of the ledger at `path` into the archive beside it, as the bytes
    it holds, under the writer's lock; (lines moved, archive). The archive is written first, so a
    run that dies between the two writes loses nothing, and its rerun adds no line the archive
    already holds. A line that is not a JSON object raises ValueError with nothing written."""
    archive = path.with_name(f"{path.stem}.{ARCHIVED_PREFIX}archive{path.suffix}")
    with _ledger_lock(path):
        kept, moved = [], []
        for n, line in enumerate(io.BytesIO(path.read_bytes()), 1):
            if not line.strip():
                kept.append(line)
                continue
            try:
                row = json.loads(line)
            except ValueError as e:
                raise ValueError(f"{path}:{n}: not valid JSON ({e})") from e
            if not isinstance(row, dict):
                raise ValueError(f"{path}:{n}: not a JSON object")
            old = str(row.get("type")).startswith(ARCHIVED_PREFIX)
            (moved if old else kept).append(line)
        if moved:
            held = archive.read_bytes() if archive.exists() else b""
            if held and not held.endswith(b"\n"):
                held += b"\n"
            seen = {line.rstrip(b"\n") for line in io.BytesIO(held)}
            new = [m.rstrip(b"\n") for m in moved]
            _replace(archive, held + b"".join(m + b"\n" for m in new if m not in seen))
            _replace(path, b"".join(kept))
    return len(moved), archive


def cmd_migrate(args) -> int:
    try:
        if not args.ledger.exists():
            raise ValueError(f"no ledger at {args.ledger}")
        moved, archive = archive_retired_rows(args.ledger)
    except (OSError, ValueError) as e:
        print(f"review_ledger migrate: {e}", file=sys.stderr)
        return 2
    print(f"moved {moved} {ARCHIVED_NAME} row(s) from {args.ledger} to {archive}")
    return 0

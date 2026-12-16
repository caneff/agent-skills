"""The `multi` and `load` modes."""

import datetime as _dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent / "harness"))
from index import collect, open_index
from multi_index import NOT_YET_RUN, MultiIndexError, RepoRow, write_multi_page
from procs import AGY, CLAUDE
from records import _abspath, cache_base, repo_key
from stored_sweeps import (
    MULTI_DIR,
    earlier_record,
    find_stored_sweep,
    prune_closed_sweeps,
    record_repo,
    repo_identity,
    resume_unposted,
)
from sweep import (
    RUN_TTL_DAYS,
    Plan,
    RunDir,
    agy_limits,
    agy_timeout,
    sweep_jobs,
)
from sweep_record import SWEEP_STATE_FILE, _sweep_origin_default


def _path_label(repo):
    return Path(repo.rstrip("/")).name or repo


def _multi_one(
    repo,
    base,
    sweep_id,
    only,
    short,
    force,
    seen,
    second_opinion=False,
    backend=CLAUDE,
):
    """One repo of a multi-repo sweep: (its RepoRow, whether it failed)."""
    slug, refusal = repo_identity(repo)
    label = slug.split("/", 1)[1] if slug else _path_label(repo)
    if refusal:
        return RepoRow(label, "refused", refusal), False
    if (
        label == MULTI_DIR
    ):  # its stored sweeps would land in the multi-repo index folder
        return RepoRow(
            label,
            "refused",
            f"a repo named `{MULTI_DIR}` collides with the multi-repo index folder",
        ), False
    if slug in seen:
        return RepoRow(
            label, "skipped", f"{repo} is {slug} again, already swept from {seen[slug]}"
        ), False
    seen[slug] = repo
    why = resume_unposted(label)
    if why:
        return RepoRow(label, "failed", why), True
    open_record, why = earlier_record(label)
    if why:
        return RepoRow(label, "refused", why), False
    if open_record and not force:
        return RepoRow(
            label, "triage pending", open_record, issue_url=open_record
        ), False
    o = _sweep_origin_default(
        repo,
        slug,
        str(Path(base, repo_key(repo))),
        sweep_id,
        only,
        short,
        force,
        open_record,
        second_opinion,
        backend=backend,
    )
    if o.status == "refused":
        return RepoRow(label, "refused", o.reason), False
    return RepoRow(
        label, o.status, o.reason, o.stored, o.issue_url
    ), o.status == "failed"


def multi_mode(repos, out, only, short, force, second_opinion=False, backend=CLAUDE):
    """Sweep each repo in turn (never overlapping); one summary line per repo.
    Exits 1 if any repo failed; a refused repo is reported, not a failure. A
    repo that crashes is that repo's failure, and the rest still run. The
    multi-repo index is rewritten after each repo and opened once, at the end."""
    sweep_jobs()  # a bad SWEEP_JOBS stops the run before any repo is touched
    if second_opinion:
        agy_limits()
    if backend == AGY:
        agy_timeout()
    prune_closed_sweeps(RUN_TTL_DAYS)
    sweep_id = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    base = _abspath(out) if out else str(Path(cache_base(), "multi-" + sweep_id))
    paths = [_abspath(p) for p in repos]
    rows = [RepoRow(_path_label(p), NOT_YET_RUN) for p in paths]
    page, failed = _write_page_or_say(sweep_id, rows), False
    if page:
        print(f"multi-repo index (rewritten as each repo finishes): {page}")
    page_ok, seen = bool(page), {}
    for i, repo in enumerate(paths):
        try:
            rows[i], bad = _multi_one(
                repo,
                base,
                sweep_id,
                only,
                short,
                force,
                seen,
                second_opinion,
                backend,
            )
        except Exception as e:  # reported by name, never swallowed
            rows[i], bad = RepoRow(_path_label(repo), "failed", f"crashed: {e!r}"), True
        failed = failed or bad
        page = _write_page_or_say(sweep_id, rows)
        page_ok = page_ok and bool(page)
    print("\n== multi-repo summary ==")
    print("\n".join(row.summary_line() for row in rows))
    if page:
        print(f"index: {page}")
        open_index(page)
    if failed or not page_ok:
        sys.exit(1)


def _write_page_or_say(sweep_id, rows):
    """The page's path, or None after naming on stderr why it was not written:
    a page that fails never stops the sweeps it reports on, and the pass exits
    1 for it."""
    try:
        return write_multi_page(sweep_id, rows)
    except (OSError, MultiIndexError) as e:
        print(f"multi-repo index not written: {e}", file=sys.stderr)
        return None


def load_mode(issue, repo_name):
    """`load ISSUE [REPO]`: rebuild the stored sweep's index so it can be
    triaged, with the failed and unchanged audits' notes it was swept with and
    its stored synthesis; no `claude` runs. Prints `stored:`, `checkout:` and
    `index:`; exits 1 naming the issue and the path when the sweep or its
    collection is missing."""
    found, why = find_stored_sweep(
        issue, Path((repo_name or "").rstrip("/")).name or None
    )
    if why:
        sys.exit(f"all-audits load: {why}")
    stored, rec = found
    collection = str(Path(stored, "collection"))
    if not Path(collection).is_dir():
        sys.exit(
            f"all-audits load: audit record #{issue}: stored collection missing at {collection}"
        )
    state_path = str(Path(stored, SWEEP_STATE_FILE))
    state = (
        json.loads(Path(state_path).read_text(encoding="utf-8"))
        if Path(state_path).is_file()
        else {}
    )
    notes = {
        **state.get("skip_note", {}),
        **{n: f"FAILED: {why}" for n, why in state.get("failed", {}).items()},
    }
    run = RunDir.create(stored)
    slug = record_repo(stored, rec)
    print(f"stored: {stored}")
    print(f"repo: {slug}")
    print(f"checkout: {rec.get('checkout', '(not recorded)')}")
    open_index(
        collect(
            run,
            slug,
            Plan(skip_note=notes),
            reuse_synthesis=True,
            recompute_numbers=False,
        )
    )

# skills-status walking upstream history to spot an old hand sync

`skills-status` does not walk an upstream skill's commit history to find local
edits that are really a hand sync to an older upstream version.

## Why this is out of scope

The case it would catch is already flagged. A skill hand-synced to an older
upstream tree differs from its lock hash (local ≠ lock), and once upstream moves
again the lock is behind upstream (lock ≠ upstream). `skills-status.sh` prints
that row as `EDITED+STALE`: "your edits sit on an OLD upstream (update =>
manual merge)". The #2548 stale-lock warning adds one hint on top: some of
the edits already equal upstream. It gives that hint only against current
upstream HEAD.

Extending the hint to older upstream versions means listing the upstream commits
that touched each `EDITED+STALE` skill's folder, plus their trees, on every
status run. On 2026-12-15 that was 15 skills, several `gh api` calls each, for a
read-only report run before updates. All it saves is rediscovering, during a
manual merge you already know is coming, which edits were an old sync.

No incident: no friction-log entry or ticket records a merge that went wrong
because of a missed hand sync. Revisit if one does.

## Prior requests

- #2606 — "skills-status: flag a hand sync to an upstream version since left behind" (closed 2026-12-15, Chris)

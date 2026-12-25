//! The bound on every git and gh call.

use super::*;

/// How long a dispatch waits for another dispatch of the same repository to
/// finish claiming before it refuses. `LANE_CLAIM_LOCK_WAIT_MS` shortens it
/// for the test that holds the lock.
pub(crate) fn claim_lock_wait() -> std::time::Duration {
    env_ms_or("LANE_CLAIM_LOCK_WAIT_MS", 90_000)
}

/// OS-level bound for the `git fetch` inside the claim lock: unlike the
/// plain git calls around it — rev-parse, worktree list, branch checks, all
/// local and fast — fetch hits the network, and a stalled remote pinned the
/// claim lock for this run's whole life, refusing every other dispatch of
/// the repo past the lock wait. `LANE_FETCH_TIMEOUT_MS` shortens it for
/// tests.
pub(crate) fn fetch_timeout() -> std::time::Duration {
    env_ms_or("LANE_FETCH_TIMEOUT_MS", 120_000)
}

/// OS-level bound for a local, read-only `git` call (`show-ref`,
/// `symbolic-ref`, `worktree list`, `remote get-url`, `rev-parse
/// --git-path`) — all fast against a healthy repo, so this is generous
/// headroom against a loaded box, not a query's expected latency.
/// `LANE_GIT_QUERY_TIMEOUT_MS` shortens it for tests.
pub(crate) fn git_query_timeout() -> std::time::Duration {
    env_ms_or("LANE_GIT_QUERY_TIMEOUT_MS", 10_000)
}

/// OS-level bound for a `gh` query. `LANE_GH_QUERY_TIMEOUT_MS` shortens it
/// for tests.
pub(crate) fn gh_query_timeout() -> std::time::Duration {
    env_ms_or("LANE_GH_QUERY_TIMEOUT_MS", 15_000)
}

/// OS-level bound for a `gh` mutation (`issue edit`, the claim and its
/// release) — same reasoning as `gh_query_timeout`.
/// `LANE_GH_MUTATION_TIMEOUT_MS` shortens it for tests.
pub(crate) fn gh_mutation_timeout() -> std::time::Duration {
    env_ms_or("LANE_GH_MUTATION_TIMEOUT_MS", 15_000)
}

/// OS-level bound for `implement/gemini-usage-gate.py --percent`, whose own
/// internal `AGY_TIMEOUT` is 30s. `LANE_GEMINI_GATE_TIMEOUT_MS` shortens it
/// for tests.
pub(crate) fn gemini_gate_timeout() -> std::time::Duration {
    env_ms_or("LANE_GEMINI_GATE_TIMEOUT_MS", 40_000)
}

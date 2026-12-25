
use super::*;

/// How long a dispatch waits for another dispatch of the repository to finish
/// claiming before it refuses.
pub(crate) fn claim_lock_wait() -> std::time::Duration {
    env_ms_or("LANE_CLAIM_LOCK_WAIT_MS", 90_000)
}

/// Bound on the `git fetch` inside the claim lock: a stalled remote would
/// otherwise pin the lock and refuse every other dispatch of the repo.
pub(crate) fn fetch_timeout() -> std::time::Duration {
    env_ms_or("LANE_FETCH_TIMEOUT_MS", 120_000)
}

/// Bound on a local read-only `git` call: headroom for a loaded box, not the
/// expected latency.
pub(crate) fn git_query_timeout() -> std::time::Duration {
    env_ms_or("LANE_GIT_QUERY_TIMEOUT_MS", 10_000)
}

/// Bound on a `gh` query.
pub(crate) fn gh_query_timeout() -> std::time::Duration {
    env_ms_or("LANE_GH_QUERY_TIMEOUT_MS", 15_000)
}

/// Bound on a `gh` mutation: `issue edit`, the claim and its release.
pub(crate) fn gh_mutation_timeout() -> std::time::Duration {
    env_ms_or("LANE_GH_MUTATION_TIMEOUT_MS", 15_000)
}

/// Bound on `implement/gemini-usage-gate.py --percent`: above that script's
/// own 30s `AGY_TIMEOUT`.
pub(crate) fn gemini_gate_timeout() -> std::time::Duration {
    env_ms_or("LANE_GEMINI_GATE_TIMEOUT_MS", 40_000)
}

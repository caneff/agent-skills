
use super::*;

/// How long a dispatch waits for another dispatch of the repository to finish
/// claiming before it refuses.
pub(crate) fn claim_lock_wait() -> std::time::Duration {
    let ms = env::var("LANE_CLAIM_LOCK_WAIT_MS").ok().and_then(|v| v.parse().ok()).unwrap_or(90_000);
    std::time::Duration::from_millis(ms)
}

/// Bound on the `git fetch` inside the claim lock: a stalled remote would
/// otherwise pin the lock and refuse every other dispatch of the repo.
pub(crate) fn fetch_timeout() -> std::time::Duration {
    let ms = env::var("LANE_FETCH_TIMEOUT_MS").ok().and_then(|v| v.parse().ok()).unwrap_or(120_000);
    std::time::Duration::from_millis(ms)
}

/// A bound in ms that the named env var overrides, so a test need not wait out
/// the default.
pub(crate) fn env_ms_or(var: &str, default_ms: u64) -> std::time::Duration {
    let ms = env::var(var).ok().and_then(|v| v.parse().ok()).unwrap_or(default_ms);
    std::time::Duration::from_millis(ms)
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

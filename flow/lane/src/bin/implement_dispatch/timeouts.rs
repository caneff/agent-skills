//! The bound on every herdr, git, gh and node call.

use super::*;

/// OS-level bound for the two herdr calls that mutate state (`worktree
/// open`, `agent start`) rather than just read it — looser than
/// `HERDR_QUERY_TIMEOUT` because registering a workspace or spawning a
/// claude process on a loaded box can legitimately take longer than a
/// status query, and killing one mid-mutation risks a half-registered
/// agent that the next retry then trips over (`herdr agent <n> already
/// exists`) instead of cleanly retrying.
pub(crate) const HERDR_MUTATION_TIMEOUT: Duration = Duration::from_secs(30);

/// OS-level bound for `herdr agent prompt --wait --timeout 120000`: herdr's
/// own `--timeout` is an internal flag it enforces itself, not an OS-level
/// bound on the subprocess — this is the backstop for herdr's own wait
/// logic hanging past the deadline it was told to keep.
pub(crate) const HERDR_PROMPT_TIMEOUT: Duration = Duration::from_secs(130);

/// How long the stalled-prompt path waits, after resending Enter, for the
/// agent to start working (herdr's own `--timeout`), and the OS-level backstop
/// on that subprocess.
pub(crate) const STALL_RESEND_WAIT_MS: &str = "30000";

pub(crate) const STALL_RESEND_WAIT_TIMEOUT: Duration = Duration::from_secs(40);

/// Per-call bound inside `poll_worker_session_name`'s loop: short enough
/// that one hung `herdr agent list` call can't eat the whole
/// `SESSION_POLL_DEADLINE` by itself, since the loop's own elapsed check
/// only runs between calls, not during one.
pub(crate) const HERDR_POLL_CALL_TIMEOUT: Duration = Duration::from_secs(2);

/// How long a dispatch waits for another dispatch of the same repository to
/// finish claiming before it refuses. `LANE_CLAIM_LOCK_WAIT_MS` shortens it
/// for the test that holds the lock.
pub(crate) fn claim_lock_wait() -> std::time::Duration {
    let ms = env::var("LANE_CLAIM_LOCK_WAIT_MS").ok().and_then(|v| v.parse().ok()).unwrap_or(90_000);
    std::time::Duration::from_millis(ms)
}

/// OS-level bound for the `git fetch` inside the claim lock: unlike the
/// plain git calls around it — rev-parse, worktree list, branch checks, all
/// local and fast — fetch hits the network, and a stalled remote pinned the
/// claim lock for this run's whole life, refusing every other dispatch of
/// the repo past the lock wait. `LANE_FETCH_TIMEOUT_MS` shortens it for
/// tests.
pub(crate) fn fetch_timeout() -> std::time::Duration {
    let ms = env::var("LANE_FETCH_TIMEOUT_MS").ok().and_then(|v| v.parse().ok()).unwrap_or(120_000);
    std::time::Duration::from_millis(ms)
}

/// Env-overridden bound, shared by the `git`/`gh` timeout functions below —
/// same pattern as `fetch_timeout`/`claim_lock_wait`, so a test can shorten
/// any of them without waiting out a real-world default.
pub(crate) fn env_ms_or(var: &str, default_ms: u64) -> std::time::Duration {
    let ms = env::var(var).ok().and_then(|v| v.parse().ok()).unwrap_or(default_ms);
    std::time::Duration::from_millis(ms)
}

/// OS-level bound for a local, read-only `git` call (`show-ref`,
/// `symbolic-ref`, `worktree list`, `remote get-url`, `rev-parse
/// --git-path`) — all fast against a healthy repo, so this is generous
/// headroom against a loaded box, not a query's expected latency.
/// `LANE_GIT_QUERY_TIMEOUT_MS` shortens it for tests.
pub(crate) fn git_query_timeout() -> std::time::Duration {
    env_ms_or("LANE_GIT_QUERY_TIMEOUT_MS", 10_000)
}

/// OS-level bound for a `git` call that mutates the repo (`worktree add`) —
/// looser than `git_query_timeout`, on the same reasoning as
/// `HERDR_MUTATION_TIMEOUT` above: killing one mid-mutation risks a
/// half-registered worktree the next retry then trips over.
/// `LANE_GIT_MUTATION_TIMEOUT_MS` shortens it for tests.
pub(crate) fn git_mutation_timeout() -> std::time::Duration {
    env_ms_or("LANE_GIT_MUTATION_TIMEOUT_MS", 30_000)
}

/// The bound on `npm ci` in a new worktree, passed to `scratch_run.py install`
/// so the script's own failure (npm's tail, the re-run line) is what a slow
/// install reports. `LANE_NODE_INSTALL_TIMEOUT_MS` shortens it for tests.
pub(crate) fn node_install_timeout() -> std::time::Duration {
    env_ms_or("LANE_NODE_INSTALL_TIMEOUT_MS", 900_000)
}

/// OS-level bound for a `gh` read (`issue view`) — a GitHub API round trip,
/// so looser than a local git query. `LANE_GH_QUERY_TIMEOUT_MS` shortens it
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

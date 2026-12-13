//! Refusals and exit codes, and the one read that is retried.

use super::*;

pub(crate) fn die(msg: impl AsRef<str>) -> ExitCode {
    eprintln!("implement-dispatch: {}", msg.as_ref());
    ExitCode::FAILURE
}

/// The exit status of a refusal whose cause is a GitHub read that failed (a
/// timeout, a transport error), sysexits.h's `EX_TEMPFAIL`: the ticket was
/// never judged, so a caller may try it again later. Every other refusal is an
/// answer and exits 1. `drain` reads this status, never the message (#2133).
pub(crate) const READ_FAILED_EXIT: u8 = 75;

pub(crate) fn die_read_failed(msg: impl AsRef<str>) -> ExitCode {
    eprintln!("implement-dispatch: {}", msg.as_ref());
    ExitCode::from(READ_FAILED_EXIT)
}

/// Why a blocker check refused: an answer about the ticket, or a read that
/// failed and said nothing about it.
pub(crate) struct Refusal {
    pub(crate) msg: String,
    pub(crate) read_failed: bool,
}

impl Refusal {
    pub(crate) fn answer(msg: impl Into<String>) -> Self {
        Refusal { msg: msg.into(), read_failed: false }
    }
    pub(crate) fn read(msg: impl Into<String>) -> Self {
        Refusal { msg: msg.into(), read_failed: true }
    }
}

pub(crate) fn die_refusal(r: Refusal) -> ExitCode {
    if r.read_failed { die_read_failed(r.msg) } else { die(r.msg) }
}

/// How many times a ticket's body is read before a failed read refuses.
pub(crate) const READ_TRIES: u32 = 3;

/// Issue `n`'s body, tried `READ_TRIES` times with a pause between (a slow
/// GitHub read passes on the second try, #2133). The error names the last
/// failure, its stderr or the bound that fired. `LANE_READ_RETRY_PAUSE_MS`
/// shortens the pause for tests.
pub(crate) fn body_retrying(slug: &str, n: &str) -> Result<String, String> {
    let mut last = String::new();
    for i in 0..READ_TRIES {
        if i > 0 {
            std::thread::sleep(env_ms_or("LANE_READ_RETRY_PAUSE_MS", 2000));
        }
        match lane::issue_state::body_checked(slug, n, gh_query_timeout()) {
            Ok(body) => return Ok(body),
            Err(e) => last = e,
        }
    }
    Err(format!("{} (after {READ_TRIES} tries)", last.trim()))
}

/// The exit status of a refusal that only waiting clears: the session cap, or
/// a repo's declared worker cap. sysexits.h's `EX_UNAVAILABLE`. `drain` reads
/// this status, never the message, and waits with `--await-slot`.
pub(crate) const AT_CAP_EXIT: u8 = 69;

pub(crate) fn die_at_cap(msg: impl AsRef<str>) -> ExitCode {
    eprintln!("implement-dispatch: {}", msg.as_ref());
    ExitCode::from(AT_CAP_EXIT)
}

//! Refusals and exit codes, and the one read that is retried.

use super::*;

pub(crate) fn die(msg: impl AsRef<str>) -> ExitCode {
    eprintln!("implement-dispatch: {}", msg.as_ref());
    ExitCode::FAILURE
}

/// The exit status of a refusal whose cause is a GitHub read that failed (a
/// timeout, a transport error), sysexits.h's `EX_TEMPFAIL`: the ticket was
/// never judged, so a caller may try it again later. `drain` reads this
/// status, never the message (#2133).
pub(crate) const READ_FAILED_EXIT: u8 = 75;

/// The exit status of a refusal that is an answer about a named ticket (its
/// labels, its blockers, its branch or workspace already there), sysexits.h's
/// `EX_DATAERR`: nothing was claimed, and it says nothing about another ticket,
/// so `drain` passes this one over and goes on (#3210). Every refusal that is
/// not about a ticket exits 1.
pub(crate) const TICKET_REFUSED_EXIT: u8 = 65;

pub(crate) fn die_ticket(msg: impl Into<String>) -> ExitCode {
    die_refusal(Refusal::answer(msg))
}

pub(crate) fn die_read_failed(msg: impl AsRef<str>) -> ExitCode {
    eprintln!("implement-dispatch: {}", msg.as_ref());
    ExitCode::from(READ_FAILED_EXIT)
}

/// Why a check of a ticket refused: an answer about the ticket, a read that
/// failed and said nothing about it, or (from a bare `String`) neither.
pub(crate) struct Refusal {
    pub(crate) msg: String,
    exit: u8,
}

impl Refusal {
    pub(crate) fn answer(msg: impl Into<String>) -> Self {
        Refusal { msg: msg.into(), exit: TICKET_REFUSED_EXIT }
    }
    pub(crate) fn read(msg: impl Into<String>) -> Self {
        Refusal { msg: msg.into(), exit: READ_FAILED_EXIT }
    }
}

impl From<String> for Refusal {
    fn from(msg: String) -> Self {
        Refusal { msg, exit: 1 }
    }
}

pub(crate) fn die_refusal(r: Refusal) -> ExitCode {
    eprintln!("implement-dispatch: {}", r.msg);
    ExitCode::from(r.exit)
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

//! Bounded runs that read an answer: stdout or the exit status of a command
//! with stdin closed, telling a genuine "no" from the bound firing, and the
//! passed-through [`status_bounded`].

use std::os::unix::process::CommandExt;
use std::process::{Command, ExitStatus, Stdio};
use std::time::Duration;

use super::bounded::{READ_GRACE, run_bounded, wait_bounded};
use super::{command_in, trim_trailing_newlines};

/// One bounded quiet run: what [`run_bounded`] returned for a command with
/// stdin closed, or the error naming the command when it could not start.
struct Quiet {
    status: ExitStatus,
    stdout: Vec<u8>,
    stderr: Vec<u8>,
    timed_out: bool,
    truncated: bool,
    /// `program arg arg`, and the bound it ran under: what an error names.
    command: String,
    timeout: Duration,
}

fn run_quiet(program: &str, args: &[&str], timeout: Duration) -> Result<Quiet, String> {
    let cmd = command_in(None, program, args);
    let command = format!("{program} {}", args.join(" "));
    let (status, stdout, stderr, timed_out, truncated) = run_bounded(cmd, timeout).map_err(|e| format!("{command}: {e}"))?;
    Ok(Quiet { status, stdout, stderr, timed_out, truncated, command, timeout })
}

impl Quiet {
    /// The error a caller that must tell a genuine "no" from the bound
    /// firing returns instead of an answer, or `None` when the run was
    /// complete. A child that exited while a descendant still held a pipe
    /// open past READ_GRACE (a hook backgrounding a daemon, e.g.) gives a
    /// possibly partial read, which must not be handed back as the
    /// command's real answer.
    fn incomplete(&self) -> Option<String> {
        if self.timed_out {
            return Some(format!("{} timed out after {:?}", self.command, self.timeout));
        }
        if self.truncated {
            return Some(format!(
                "{}: a descendant is still holding a pipe open past {READ_GRACE:?}; the read may be incomplete",
                self.command
            ));
        }
        None
    }

    fn text(&self) -> String {
        let mut s = String::from_utf8_lossy(&self.stdout).into_owned();
        trim_trailing_newlines(&mut s);
        s
    }
}

/// `quiet_stdout`, bounded — see [`super::run_timeout`].
pub fn quiet_stdout_timeout(program: &str, args: &[&str], timeout: Duration) -> Option<String> {
    let run = run_quiet(program, args, timeout).ok()?;
    run.status.success().then(|| run.text())
}

/// `quiet_ok`, bounded — see [`super::run_timeout`].
pub fn quiet_ok_timeout(program: &str, args: &[&str], timeout: Duration) -> bool {
    run_quiet(program, args, timeout).map(|run| run.status.success()).unwrap_or(false)
}

/// Bounded read whose caller must be able to tell a genuine "no" — the
/// command ran, exited non-zero or produced nothing — from the bound
/// firing: unlike [`quiet_stdout_timeout`], which folds both into `None`,
/// indistinguishable from a completed command's own negative answer.
/// `Ok(None)` is the real negative a caller may read as a fact (no such
/// ref, no origin remote); `Err` names the program and its arguments and
/// must never be read that way.
pub fn quiet_stdout_bounded(program: &str, args: &[&str], timeout: Duration) -> Result<Option<String>, String> {
    let run = run_quiet(program, args, timeout)?;
    if let Some(err) = run.incomplete() {
        return Err(err);
    }
    Ok(run.status.success().then(|| run.text()))
}

/// [`quiet_stdout_bounded`] for a caller that has no negative answer to
/// read: a command that ran and exited non-zero is an `Err` too, carrying the
/// command's own stderr, so the refusal names why instead of a guess.
pub fn stdout_bounded(program: &str, args: &[&str], timeout: Duration) -> Result<String, String> {
    let run = run_quiet(program, args, timeout)?;
    if let Some(err) = run.incomplete() {
        return Err(err);
    }
    if !run.status.success() {
        return Err(format!("{} failed: {}", run.command, String::from_utf8_lossy(&run.stderr).trim()));
    }
    Ok(run.text())
}

/// Bounded existence-style check whose caller must be able to tell a
/// genuine "no" from the bound firing — see [`quiet_stdout_bounded`]. Only
/// the exit status is the answer here, but a pipe still open past READ_GRACE
/// means a descendant is still running: the same uncertainty applies.
pub fn quiet_ok_bounded(program: &str, args: &[&str], timeout: Duration) -> Result<bool, String> {
    let run = run_quiet(program, args, timeout)?;
    match run.incomplete() {
        Some(err) => Err(err),
        None => Ok(run.status.success()),
    }
}

/// [`quiet_ok_bounded`] for a caller that reads the exit code itself
/// (`git ls-remote --exit-code`, whose 2 is "no such ref"). `Ok(None)` is a
/// child killed by a signal it was not sent here.
pub fn quiet_code_bounded(program: &str, args: &[&str], timeout: Duration) -> Result<Option<i32>, String> {
    let run = run_quiet(program, args, timeout)?;
    match run.incomplete() {
        Some(err) => Err(err),
        None => Ok(run.status.code()),
    }
}

/// [`super::status`], bounded: stdin, stderr and (unless `drop_stdout`)
/// stdout are this process's own, so the operator sees the command's output as
/// it runs, and the child's process group is killed past `timeout`. Its own
/// group means a command reading the terminal (a credential prompt) is stopped
/// rather than answered, and so fails at the bound; and Ctrl-C reaches this
/// process but not the child, which is left running. Both are accepted costs
/// of a bound that can kill the whole group. `Err` names the command and why:
/// it timed out, or it could not be spawned.
pub fn status_bounded(program: &str, args: &[&str], drop_stdout: bool, timeout: Duration) -> Result<bool, String> {
    let command = format!("{program} {}", args.join(" "));
    let mut cmd = super::command(program);
    cmd.args(args).process_group(0);
    if drop_stdout {
        cmd.stdout(Stdio::null());
    }
    let mut child = cmd.spawn().map_err(|e| format!("{command}: {e}"))?;
    match wait_bounded(&mut child, timeout).map_err(|e| format!("{command}: {e}"))? {
        (_, true) => Err(format!("{command} timed out after {timeout:?}")),
        (status, false) => Ok(status.success()),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    // The hang tests exec `sleep` directly; the note above the hang tests in
    // `bounded.rs` says why.

    #[test]
    fn quiet_stdout_timeout_returns_none_on_a_hang_rather_than_the_bound_never_firing() {
        use std::time::{Duration, Instant};
        let start = Instant::now();
        let got = quiet_stdout_timeout("sleep", &["5"], Duration::from_millis(200));
        assert!(start.elapsed() < Duration::from_secs(2), "waited {:?} past a 200ms timeout", start.elapsed());
        assert_eq!(got, None);
    }

    #[test]
    fn quiet_ok_timeout_returns_false_on_a_hang() {
        use std::time::{Duration, Instant};
        let start = Instant::now();
        let got = quiet_ok_timeout("sleep", &["5"], Duration::from_millis(200));
        assert!(start.elapsed() < Duration::from_secs(2), "waited {:?} past a 200ms timeout", start.elapsed());
        assert!(!got);
    }

    // A bounded query must fail loud when the bound fires, never fold that
    // into the same `None`/`false` a completed command's own negative
    // answer produces.
    #[test]
    fn quiet_stdout_bounded_errs_on_a_hang_instead_of_returning_none() {
        use std::time::Duration;
        let got = quiet_stdout_bounded("sleep", &["5"], Duration::from_millis(200));
        assert!(got.is_err(), "expected Err on a hang, got {got:?}");
        assert!(got.unwrap_err().to_lowercase().contains("timed out"));
    }

    #[test]
    fn quiet_stdout_bounded_returns_none_on_a_real_failure() {
        use std::time::Duration;
        let got = quiet_stdout_bounded("sh", &["-c", "exit 1"], Duration::from_secs(5));
        assert_eq!(got, Ok(None));
    }

    #[test]
    fn quiet_stdout_bounded_returns_the_output_on_success() {
        use std::time::Duration;
        let got = quiet_stdout_bounded("printf", &["%s", "hello"], Duration::from_secs(5));
        assert_eq!(got, Ok(Some("hello".to_string())));
    }

    #[test]
    fn stdout_bounded_carries_the_commands_own_stderr_on_a_non_zero_exit() {
        let got = stdout_bounded("sh", &["-c", "echo boom >&2; exit 3"], Duration::from_secs(5));
        let err = got.unwrap_err();
        assert!(err.contains("failed: boom"), "{err}");
    }

    #[test]
    fn quiet_ok_bounded_errs_on_a_hang_instead_of_returning_false() {
        use std::time::Duration;
        let got = quiet_ok_bounded("sleep", &["5"], Duration::from_millis(200));
        assert!(got.is_err(), "expected Err on a hang, got {got:?}");
        assert!(got.unwrap_err().to_lowercase().contains("timed out"));
    }

    #[test]
    fn quiet_ok_bounded_returns_false_on_a_real_failure() {
        use std::time::Duration;
        assert_eq!(quiet_ok_bounded("sh", &["-c", "exit 1"], Duration::from_secs(5)), Ok(false));
    }

    #[test]
    fn quiet_ok_bounded_returns_true_on_success() {
        use std::time::Duration;
        assert_eq!(quiet_ok_bounded("true", &[], Duration::from_secs(5)), Ok(true));
    }
}

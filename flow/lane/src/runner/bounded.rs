
use std::io::Read;
use std::os::unix::process::CommandExt;
use std::path::Path;
use std::process::{Child, Command, ExitStatus, Stdio};
use std::sync::mpsc;
use std::thread;
use std::time::{Duration, Instant};

use super::{CommandOutput, combine, command_in};

const TIMEOUT_POLL_INTERVAL: Duration = Duration::from_millis(20);

/// Grace for the pipe-reading threads after the child is bounded, on top of
/// `timeout`. Killing the direct child does not close its pipes when it
/// forked: the fork holds the write end, and `read_to_end` would block
/// forever. The process-group kill handles that; this grace is the backstop
/// for a grandchild that escaped the group, e.g. via `setsid`.
pub(super) const READ_GRACE: Duration = Duration::from_secs(2);

/// Runs `cmd` with stdout and stderr piped (stdin is the caller's) and kills
/// its process group past `timeout`. Returns the status, both outputs, whether
/// it timed out, and whether a read was cut short. The drain deadline applies
/// even when the child exits on its own, since a backgrounded descendant can
/// hold a pipe open; the group kill stays timeout-only, because a daemon a
/// hook launched is not this call's to kill.
pub(super) fn run_bounded(mut cmd: Command, timeout: Duration) -> std::io::Result<(ExitStatus, Vec<u8>, Vec<u8>, bool, bool)> {
    cmd.stdout(Stdio::piped()).stderr(Stdio::piped());
    cmd.process_group(0);
    let mut child = cmd.spawn()?;
    let stdout_pipe = child.stdout.take().expect("stdout is piped above");
    let stderr_pipe = child.stderr.take().expect("stderr is piped above");
    let stdout_rx = drain(stdout_pipe);
    let stderr_rx = drain(stderr_pipe);

    let (status, timed_out) = wait_bounded(&mut child, timeout)?;

    // One shared deadline, not READ_GRACE per read, caps the total added wait
    // at READ_GRACE, not twice it.
    let deadline = Instant::now() + READ_GRACE;
    let (stdout, stdout_eof) = recv_drained(stdout_rx, deadline);
    let (stderr, stderr_eof) = recv_drained(stderr_rx, deadline);
    Ok((status, stdout, stderr, timed_out, !(stdout_eof && stderr_eof)))
}

/// Spawns a thread draining `pipe`, sending each new chunk once, never the
/// buffer so far: `buf.clone()` per chunk, with nothing consuming until the
/// child exits, queues quadratic bytes. The bool marks the final message (EOF
/// or error). A pipe stuck open past the receiver's deadline leaks this
/// thread: accepted, since the alternative is the caller blocking on it.
fn drain(mut pipe: impl Read + Send + 'static) -> mpsc::Receiver<(Vec<u8>, bool)> {
    let (tx, rx) = mpsc::channel();
    thread::spawn(move || {
        let mut chunk = [0u8; 8192];
        loop {
            match pipe.read(&mut chunk) {
                Ok(0) => {
                    let _ = tx.send((Vec::new(), true));
                    return;
                }
                Ok(n) => {
                    if tx.send((chunk[..n].to_vec(), false)).is_err() {
                        return;
                    }
                }
                Err(_) => {
                    let _ = tx.send((Vec::new(), true));
                    return;
                }
            }
        }
    });
    rx
}

/// Reads from `rx` until EOF or `deadline`, returning what was read and
/// whether it is complete. `false` means a descendant still holds the pipe
/// open, and the caller must say so, not pass a partial read off as whole.
fn recv_drained(rx: mpsc::Receiver<(Vec<u8>, bool)>, deadline: Instant) -> (Vec<u8>, bool) {
    let mut buf = Vec::new();
    loop {
        // `recv_timeout(0)` still returns queued chunks, so a descendant that
        // keeps writing would hold this loop past the deadline: stop on the
        // clock, not on an empty queue.
        let now = Instant::now();
        if now >= deadline {
            return take_queued(rx, buf);
        }
        match rx.recv_timeout(deadline - now) {
            Ok((chunk, true)) => {
                buf.extend_from_slice(&chunk);
                return (buf, true);
            }
            Ok((chunk, false)) => buf.extend_from_slice(&chunk),
            Err(_) => return (buf, false),
        }
    }
}

/// Chunks still taken from the queue after the deadline (`drain` sends 8 KiB
/// at most, so 2 MiB). The two pipes share one deadline and stdout is read
/// first, so without it a slow stdout would cost the direct child's stderr.
/// The cap stops a descendant that never stops writing from extending the
/// read.
const POST_DEADLINE_CHUNKS: usize = 256;

fn take_queued(rx: mpsc::Receiver<(Vec<u8>, bool)>, mut buf: Vec<u8>) -> (Vec<u8>, bool) {
    for _ in 0..POST_DEADLINE_CHUNKS {
        match rx.try_recv() {
            Ok((chunk, eof)) => {
                buf.extend_from_slice(&chunk);
                if eof {
                    return (buf, true);
                }
            }
            Err(_) => break,
        }
    }
    (buf, false)
}

/// Polls `try_wait` until the child exits or `timeout` elapses, then kills its
/// process group and reaps it. Returns whether it timed out: the status alone
/// does not say a bound fired rather than the program failing.
pub(super) fn wait_bounded(child: &mut Child, timeout: Duration) -> std::io::Result<(ExitStatus, bool)> {
    let start = Instant::now();
    loop {
        if let Some(status) = child.try_wait()? {
            return Ok((status, false));
        }
        if start.elapsed() >= timeout {
            // A negative pid signals the whole process group; `Child::kill`
            // reaches only the direct child. With no `kill` on PATH, or one
            // that failed, `Child::kill` is the fallback, or the wait below
            // has no bound at all.
            let grouped = Command::new("kill")
                .args(["-9", "--", &format!("-{}", child.id())])
                .status()
                .is_ok_and(|s| s.success());
            if !grouped {
                let _ = child.kill();
            }
            return Ok((child.wait()?, true));
        }
        thread::sleep(TIMEOUT_POLL_INTERVAL);
    }
}

/// `run`, bounded: past `timeout` the child and its process group are killed
/// and the call fails.
pub fn run_timeout(program: &str, args: &[&str], timeout: Duration) -> std::io::Result<CommandOutput> {
    run_in_timeout(None, program, args, timeout)
}

/// `run_in`, bounded: see [`run_timeout`]. A timed-out call says so in
/// `combined`, with or without output.
pub fn run_in_timeout(dir: Option<&Path>, program: &str, args: &[&str], timeout: Duration) -> std::io::Result<CommandOutput> {
    let (status, stdout, stderr, timed_out, truncated) = run_bounded(command_in(dir, program, args), timeout)?;
    let mut combined = combine(&stdout, &stderr);
    if timed_out {
        if combined.is_empty() {
            combined = format!("(no output; timed out after {timeout:?})");
        } else {
            combined.push_str(&format!(" (timed out after {timeout:?})"));
        }
    }
    if truncated {
        combined.push_str(&format!(" (output truncated: a descendant is still holding a pipe open past {READ_GRACE:?})"));
    }
    Ok(CommandOutput { success: status.success(), combined })
}

#[cfg(test)]
mod tests {
    use super::*;

    // These hang via a direct exec of `sleep`, not `sh -c "sleep 5"`: a shell
    // forks sleep as a grandchild, so killing the shell leaves sleep holding
    // the pipe. `git`/`gh`, the real callers, are direct execs too.
    #[test]
    fn run_timeout_kills_a_hanging_child_instead_of_waiting_it_out() {
        use std::time::{Duration, Instant};
        let start = Instant::now();
        let out = run_timeout("sleep", &["5"], Duration::from_millis(200)).unwrap();
        assert!(start.elapsed() < Duration::from_secs(2), "waited {:?} past a 200ms timeout", start.elapsed());
        assert!(!out.success);
    }

    #[test]
    fn run_timeout_still_captures_output_when_the_child_finishes_in_time() {
        use std::time::Duration;
        let out = run_timeout("printf", &["%s", "hello"], Duration::from_secs(5)).unwrap();
        assert!(out.success);
        assert_eq!(out.combined, "hello");
    }

    #[test]
    fn run_timeout_does_not_hang_on_a_grandchild_still_holding_the_pipe_open() {
        use std::time::{Duration, Instant};
        let start = Instant::now();
        let out = run_timeout("sh", &["-c", "sleep 5 & wait"], Duration::from_millis(200)).unwrap();
        // Under 1s, not a READ_GRACE-sized bound: only a group kill that
        // reaches the grandchild closes the pipe that fast. Loosened to fit
        // READ_GRACE, this passes with the group kill a no-op.
        assert!(start.elapsed() < Duration::from_secs(1), "waited {:?} past a 200ms timeout", start.elapsed());
        assert!(!out.success);
    }

    #[test]
    fn run_timeout_says_it_timed_out_when_the_child_had_nothing_to_say() {
        use std::time::Duration;
        let out = run_timeout("sleep", &["5"], Duration::from_millis(200)).unwrap();
        assert!(!out.success);
        assert!(out.combined.to_lowercase().contains("timed out"), "combined was {:?}", out.combined);
    }

    #[test]
    fn run_timeout_does_not_hang_forever_when_a_normally_exiting_child_backgrounds_a_pipe_holding_descendant() {
        use std::time::{Duration, Instant};
        let start = Instant::now();
        let out = run_timeout("sh", &["-c", "sleep 60 >&2 & exit 0"], Duration::from_secs(5)).unwrap();
        assert!(start.elapsed() < Duration::from_secs(4), "waited {:?} for a child that exited on its own", start.elapsed());
        assert!(out.success, "the direct child's own successful exit must still be reported: {:?}", out.combined);
        assert!(out.combined.to_lowercase().contains("truncated"), "combined was {:?}", out.combined);
    }

    #[test]
    fn run_timeout_names_the_timeout_even_when_the_child_printed_first() {
        use std::time::Duration;
        let out = run_timeout("sh", &["-c", "echo partial; sleep 5"], Duration::from_millis(200)).unwrap();
        assert!(!out.success);
        assert!(out.combined.contains("partial"), "captured output was dropped: {:?}", out.combined);
        assert!(out.combined.to_lowercase().contains("timed out"), "combined was {:?}", out.combined);
    }

    // Driven at the function with the deadline already past: an end-to-end
    // writer fast enough to show it would hold gigabytes in memory for the
    // whole grace.
    #[test]
    fn recv_drained_reads_a_bounded_amount_past_the_deadline_however_much_is_queued() {
        use std::time::{Duration, Instant};
        let (tx, rx) = mpsc::channel();
        for _ in 0..(POST_DEADLINE_CHUNKS * 4) {
            tx.send((vec![b'x'; 8], false)).unwrap();
        }
        let past = Instant::now() - Duration::from_millis(1);
        let (buf, eof) = recv_drained(rx, past);
        assert!(!eof, "a read cut by the deadline must not claim EOF");
        assert_eq!(buf.len(), POST_DEADLINE_CHUNKS * 8, "the post-deadline read must stop at its cap");
        drop(tx);
    }

    #[test]
    fn recv_drained_keeps_what_was_already_queued_when_the_deadline_has_passed() {
        use std::time::{Duration, Instant};
        let (tx, rx) = mpsc::channel();
        tx.send((b"boom: the error".to_vec(), false)).unwrap();
        let past = Instant::now() - Duration::from_millis(1);
        let (buf, eof) = recv_drained(rx, past);
        assert_eq!(buf, b"boom: the error");
        assert!(!eof);
        drop(tx);
    }

    // Size alone does not prove it: the mutation check (revert `drain` to send
    // `buf.clone()`) is what shows the growth was quadratic.
    #[test]
    fn run_timeout_drains_several_megabytes_without_quadratic_blowup() {
        use std::time::{Duration, Instant};
        let start = Instant::now();
        let out = run_timeout("sh", &["-c", "head -c 16777216 /dev/zero"], Duration::from_secs(10)).unwrap();
        assert!(out.success, "combined length was {}", out.combined.len());
        assert_eq!(out.combined.len(), 16_777_216, "expected exactly 16 MiB back");
        assert!(start.elapsed() < Duration::from_secs(5), "waited {:?} to drain 16 MiB", start.elapsed());
    }
}

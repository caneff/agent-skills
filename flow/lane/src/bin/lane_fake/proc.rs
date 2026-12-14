//! The `git` role, and the hangs that stand in for a hung subprocess.

use std::env;
use std::process::ExitCode;

/// `GIT_HANG`/`GH_HANG`: when set to a non-empty substring found in this
/// call's joined args, sleeps forever instead of answering — standing in
/// for a hung `git`/`gh` subprocess. The caller's own OS-level timeout is
/// what ends the wait by killing this process's group; nothing here ever
/// returns on its own once triggered, so a test that fails to wire an
/// actual bound would simply hang instead of getting a false pass.
pub(crate) fn hangs_on(var: &str, args: &[String]) -> bool {
    match env::var(var) {
        Ok(pat) if !pat.is_empty() => args.join(" ").contains(&pat),
        _ => false,
    }
}

pub(crate) fn hang_forever() -> ! {
    loop {
        std::thread::sleep(std::time::Duration::from_secs(3600));
    }
}

/// Runs as `git`: a thin proxy over the real binary (`REAL_GIT`, an
/// absolute path — resolving `"git"` again here would just re-enter this
/// same proxy, since the fake dir sits ahead of the real PATH), unless
/// `GIT_HANG` names a substring of this call's args, in which case it hangs
/// instead of ever reaching the real git. Stdio is inherited, so a caller
/// piping this process's stdout/stderr (as `implement-dispatch`'s bounded
/// runner does) sees exactly what the real git would have written.
pub(crate) fn run_git(args: &[String]) -> ExitCode {
    if hangs_on("GIT_HANG", args) {
        hang_forever();
    }
    // No silent "git" fallback: this proxy sits ahead of the real git on
    // PATH, so resolving "git" by name here would just re-invoke this same
    // binary, forever, rather than reaching the real thing. A caller that
    // shadows "git" with this proxy owes it REAL_GIT; refuse loudly
    // instead of hanging on the caller's behalf.
    let Ok(real) = env::var("REAL_GIT") else {
        eprintln!("lane-fake: invoked as git with no REAL_GIT set; refusing rather than re-entering this proxy");
        return ExitCode::FAILURE;
    };
    // `GIT_BEFORE_PUSH`: a shell command run just before a `push` reaches
    // the real git, standing in for another session pushing between this
    // run's fetch and its push.
    if args.iter().any(|a| a == "push") {
        if let Ok(cmd) = env::var("GIT_BEFORE_PUSH") {
            let _ = std::process::Command::new("sh").args(["-c", &cmd]).status();
        }
    }
    match std::process::Command::new(&real).args(args).status() {
        Ok(status) => match status.code() {
            Some(0) => ExitCode::SUCCESS,
            Some(c) => ExitCode::from((c & 0xff) as u8),
            None => ExitCode::FAILURE,
        },
        Err(e) => {
            eprintln!("lane-fake: could not exec real git ({real}): {e}");
            ExitCode::FAILURE
        }
    }
}


use std::env;
use std::process::ExitCode;

/// True when `var` holds a non-empty substring of this call's joined args. The
/// caller then never returns, so a test that wires no real bound hangs instead
/// of passing falsely.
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

/// The `git` role: proxies the real binary at `REAL_GIT` (absolute: `git` by
/// name would re-enter this proxy) with stdio inherited, unless `GIT_HANG`
/// matches the args.
pub(crate) fn run_git(args: &[String]) -> ExitCode {
    if hangs_on("GIT_HANG", args) {
        hang_forever();
    }
    let Ok(real) = env::var("REAL_GIT") else {
        eprintln!("lane-fake: invoked as git with no REAL_GIT set; refusing rather than re-entering this proxy");
        return ExitCode::FAILURE;
    };
    // `GIT_BEFORE_PUSH` stands in for another session pushing between this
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

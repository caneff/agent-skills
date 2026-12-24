//! Stdout writes that exit quietly instead of panicking when the pipe
//! closes early. `println!`/`print!` panic on a write error because Rust
//! ignores SIGPIPE, so piping into `head` would end in a panic and exit 101.

use std::io::Write;

/// Exit code for a write that failed because stdout closed: 128 + SIGPIPE
/// (13), as a shell reports a process the pipe killed.
pub const BROKEN_PIPE_EXIT: i32 = 141;

/// Writes to stdout, or exits if the write fails: quietly on a closed pipe,
/// with a stderr diagnostic on any other error. Never call directly: use
/// `safe_print!`/`safe_println!`.
pub fn write_stdout(args: std::fmt::Arguments) {
    if let Err(e) = std::io::stdout().lock().write_fmt(args) {
        if e.kind() != std::io::ErrorKind::BrokenPipe {
            eprintln!("stdout write failed: {e}");
        }
        std::process::exit(BROKEN_PIPE_EXIT);
    }
}

/// `print!`, but exits quietly instead of panicking on a closed stdout.
#[macro_export]
macro_rules! safe_print {
    ($($arg:tt)*) => {
        $crate::io_safe::write_stdout(format_args!($($arg)*))
    };
}

/// `println!`, but exits quietly instead of panicking on a closed stdout.
#[macro_export]
macro_rules! safe_println {
    () => {
        $crate::safe_print!("\n")
    };
    ($($arg:tt)*) => {
        $crate::io_safe::write_stdout(format_args!("{}\n", format_args!($($arg)*)))
    };
}

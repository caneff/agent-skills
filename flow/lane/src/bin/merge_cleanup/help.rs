//! The `--help` text, `help.txt`.

use super::*;

const HELP: &str = include_str!("help.txt");

/// `HELP` with its cache-name list filled from `CACHE_DIRS`, so the help
/// cannot name a set of caches the guard does not use.
pub(super) fn help_text() -> String {
    let (last, rest) = CACHE_DIRS.split_last().expect("CACHE_DIRS is not empty");
    HELP.replace("{cache_names}", &format!("{} or {last}", rest.join(", ")))
}

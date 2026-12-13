//! The command line, parsed, and the `--help` text, `help.txt`.

use super::*;

const HELP: &str = include_str!("help.txt");

/// `HELP` with its cache-name list filled from `CACHE_DIRS`, so the help
/// cannot name a set of caches the guard does not use.
pub(super) fn help_text() -> String {
    let (last, rest) = CACHE_DIRS.split_last().expect("CACHE_DIRS is not empty");
    HELP.replace("{cache_names}", &format!("{} or {last}", rest.join(", ")))
}

#[derive(Default)]
pub(super) struct Args {
    pub(super) repo: String,
    pub(super) branch: String,
    pub(super) pr: String,
    pub(super) sweep: bool,
    pub(super) reap: bool,
    pub(super) root: String,
    pub(super) dry: bool,
    pub(super) force: bool,
    pub(super) discard: bool,
    pub(super) keep_e2e: bool,
    pub(super) unlock_agent: Option<String>,
    pub(super) yes: bool,
    pub(super) quiet: bool,
}

pub(super) enum Parsed {
    Help,
    Args(Args),
    Err(String),
}

/// A flag's value; a flag with nothing after it reads as empty.
fn value(it: &mut impl Iterator<Item = String>) -> String {
    it.next().unwrap_or_default()
}

pub(super) fn parse_args(argv: impl IntoIterator<Item = String>) -> Parsed {
    let mut a = Args::default();
    let mut it = argv.into_iter();
    while let Some(arg) = it.next() {
        match arg.as_str() {
            "--repo" => a.repo = value(&mut it),
            "--pr" => a.pr = value(&mut it),
            "--sweep" => a.sweep = true,
            "--reap" => a.reap = true,
            "--root" => a.root = value(&mut it),
            "--force" => a.force = true,
            "--discard" => a.discard = true,
            "--keep-e2e-artifacts" => a.keep_e2e = true,
            "--unlock-agent" => {
                // A following flag is not an id, and a missing one must not
                // read as the flag left off.
                let id = value(&mut it);
                if id.is_empty() || id.starts_with('-') {
                    return Parsed::Err("--unlock-agent needs an agent id".into());
                }
                a.unlock_agent = Some(id);
            }
            "--yes" => a.yes = true,
            "--dry-run" => a.dry = true,
            "--quiet" => a.quiet = true,
            "-h" | "--help" => return Parsed::Help,
            f if f.starts_with('-') => return Parsed::Err(format!("unknown flag: {f}")),
            _ => {
                if !a.branch.is_empty() || !a.pr.is_empty() {
                    return Parsed::Err("one branch at a time".into());
                }
                // A bare number or a PR URL is a PR; anything else is a branch.
                if arg.starts_with(|c: char| c.is_ascii_digit()) {
                    if arg.chars().all(|c| c.is_ascii_digit()) {
                        a.pr = arg;
                    } else {
                        a.branch = arg;
                    }
                } else if let Some(tail) = pr_url_tail(&arg) {
                    a.pr = tail.chars().take_while(char::is_ascii_digit).collect();
                } else {
                    a.branch = arg;
                }
            }
        }
    }
    Parsed::Args(a)
}

/// The text after the last `/pull/` of a URL.
fn pr_url_tail(arg: &str) -> Option<&str> {
    let scheme = arg.find("://")?;
    let after = &arg[scheme + 3..];
    let i = after.rfind("/pull/")?;
    Some(&after[i + "/pull/".len()..])
}

//! The claim on a ticket: its lock, its release and the clump notes.

use super::*;

/// What a clump's worker is told beyond `/implement`'s own text. One
/// line, because the brief is one herdr prompt. The per-ticket `Closes #n`
/// wording lives in `implement/SKILL.md` and is not repeated here.
pub(crate) const CLUMP_NOTE: &str = " -- Clump: a blocker that is another ticket of this clump is ignored, so build them in dependency order and do not park; \
per-ticket shas do not survive the squash merge, so pin nothing to a sha of yours; \
the PR-up report is one report for the clump, not one per ticket.";

/// The report's notes on how the claim treated each ticket's label: a
/// documentation label stripped because the body names code, and a body that
/// could not be read, dispatched heavy. Empty when neither applies.
pub(crate) fn ticket_notes(tickets: &[Ticket]) -> String {
    let stripped: Vec<String> =
        tickets.iter().filter_map(|t| t.stripped_for.as_ref().map(|p| format!("#{} names {p}", t.n))).collect();
    let mut note = if stripped.is_empty() { String::new() } else { format!(", documentation label stripped: {}", stripped.join("; ")) };
    let unread: Vec<String> = tickets.iter().filter(|t| t.body_unreadable).map(|t| format!("#{}", t.n)).collect();
    if !unread.is_empty() {
        note.push_str(&format!(", body unreadable, dispatched heavy: {}", unread.join(" ")));
    }
    note
}

/// The per-repository claim lock: held from the first read of a clump's
/// tickets to the last claim edit, so two dispatches naming one ticket
/// serialize and the second reads the first's claim. An OS `flock` on the
/// file, so a run that dies — killed, crashed — drops it and never leaves a
/// lock behind to wedge later dispatches; the file's text is only the note
/// a refused run prints to say who holds it.
pub(crate) struct ClaimLock {
    pub(crate) _file: std::fs::File,
}

impl ClaimLock {
    pub(crate) fn acquire(path: &str, note: &str) -> Result<ClaimLock, String> {
        use std::io::Write;
        let file = std::fs::OpenOptions::new()
            .create(true)
            .truncate(false)
            .read(true)
            .write(true)
            .open(path)
            .map_err(|e| format!("cannot open the claim lock {path}: {e}"))?;
        let deadline = std::time::Instant::now() + claim_lock_wait();
        loop {
            match file.try_lock() {
                Ok(()) => break,
                Err(std::fs::TryLockError::WouldBlock) if std::time::Instant::now() < deadline => {
                    std::thread::sleep(std::time::Duration::from_millis(50));
                }
                Err(std::fs::TryLockError::WouldBlock) => {
                    let holder = std::fs::read_to_string(path).unwrap_or_default();
                    let holder = if holder.trim().is_empty() { "holder's note not written" } else { holder.trim() };
                    return Err(format!("another dispatch holds the claim lock {path} ({holder}); it releases when that run exits"));
                }
                Err(std::fs::TryLockError::Error(e)) => return Err(format!("cannot lock {path}: {e}")),
            }
        }
        let mut f = &file;
        let _ = file.set_len(0);
        let _ = writeln!(f, "{note}");
        Ok(ClaimLock { _file: file })
    }
}

pub(crate) fn valid_slug(s: &str) -> bool {
    let mut parts = s.splitn(2, '/');
    let (Some(a), Some(b)) = (parts.next(), parts.next()) else { return false };
    !a.is_empty() && !b.is_empty() && !a.contains(':') && !b.contains(':') && !b.contains('/')
}

/// One ticket of the clump, as the refusal pass read it: which ready label
/// its claim swaps (a `ready-for-human` one keeps its own), and whether its
/// label makes this a docs-only build.
pub(crate) struct Ticket {
    pub(crate) n: String,
    pub(crate) ready: &'static str,
    pub(crate) chris_merges: bool,
    pub(crate) documentation: bool,
    /// The code path the body names on a ticket that carries `documentation`:
    /// the label is stripped at claim and the tier goes heavy.
    pub(crate) stripped_for: Option<String>,
    /// The body could not be read on a `documentation` ticket: heavy, but the
    /// label stays, since a failed `gh` call is no evidence it was wrong.
    pub(crate) body_unreadable: bool,
}

/// The `gh issue edit` that undoes one ticket's claim: in-progress off, the
/// ready label back on for a `ready-for-agent` ticket — a `ready-for-human`
/// one never lost it — and the assignee the claim added removed. Both the
/// automatic rollback of a half-made claim and the release line a failure
/// past the claim prints are this, so the two can never drift.
pub(crate) fn release_args<'a>(t: &'a Ticket, slug: &'a str) -> Vec<&'a str> {
    let mut args = vec!["issue", "edit", &t.n, "--repo", slug, "--remove-label", "in-progress"];
    if !t.chris_merges {
        args.extend(["--add-label", t.ready]);
    }
    args.extend(["--remove-assignee", "@me"]);
    args
}

/// Undoes the claims this run made, one `gh issue edit` per ticket, saying
/// how to re-run any release that fails. Only tickets in `claimed` — never
/// one this run did not set.
/// Whether every release succeeded.
pub(crate) fn release_claimed(claimed: &[&Ticket], slug: &str) -> bool {
    let mut all = true;
    for done in claimed {
        let release = release_args(done, slug);
        if !matches!(run_timeout("gh", &release, gh_mutation_timeout()), Ok(o) if o.success) {
            eprintln!("implement-dispatch: could not release #{}; re-run: gh {}", done.n, release.join(" "));
            all = false;
        }
    }
    all
}

/// The claimed clump: what a failure past the claim needs to say how to
/// release it, and where the workspace would be if it exists.
pub(crate) struct Claim<'a> {
    pub(crate) tickets: &'a [Ticket],
    pub(crate) slug: &'a str,
    pub(crate) wt: &'a Path,
}

impl Claim<'_> {
    pub(crate) fn fail(&self, what: &str, out: &str) -> ExitCode {
        eprintln!("implement-dispatch: {what} failed: {out}");
        if self.wt.exists() {
            eprintln!("workspace left in place at {}", self.wt.display());
        }
        // One line per ticket: the whole clump was claimed, so the whole
        // clump has to be released.
        for t in self.tickets {
            eprintln!("release the ticket: gh {}", release_args(t, self.slug).join(" "));
        }
        ExitCode::FAILURE
    }

    /// Runs one post-claim step: on success, the combined output; on
    /// failure, prints via `fail` and returns it as the process exit code.
    /// A `flock` timeout exits non-zero with nothing on either stream —
    /// bash's own subshell said so explicitly, so an empty failure here
    /// gets the same wording instead of a silent trailing colon.
    pub(crate) fn step(&self, what: &str, res: std::io::Result<CommandOutput>, empty_timeout: Option<&str>) -> Result<String, ExitCode> {
        match res {
            Ok(o) if o.success => Ok(o.combined),
            Ok(o) if o.combined.is_empty() => {
                Err(self.fail(what, empty_timeout.unwrap_or("(no output)")))
            }
            Ok(o) => Err(self.fail(what, &o.combined)),
            Err(e) => Err(self.fail(what, &e.to_string())),
        }
    }
}

/// What a refusal on a held `in-progress` label adds for a `--spec` dispatch:
/// the spec's open integration PR, when a spec run has already got that far.
/// Empty for a plain dispatch. A failed lookup says so, never reads as "no PR".
pub(crate) fn claimed_pr_note(slug: &str, n: &str, mode: Mode) -> String {
    if !matches!(mode, Mode::Spec { .. }) {
        return String::new();
    }
    let branch = format!("spec-{n}");
    let listed = quiet_stdout_bounded(
        "gh",
        &["pr", "list", "--repo", slug, "--head", &branch, "--state", "open", "--json", "number,state", "--jq", r#".[] | "\(.number) \(.state)""#],
        gh_query_timeout(),
    );
    match listed {
        Ok(Some(out)) => match out.split_whitespace().next() {
            Some(pr) => format!("; a spec run has claimed it and its integration PR #{pr} is open"),
            None => "; a spec run has claimed it (no open integration PR)".to_string(),
        },
        Ok(None) => "; its integration PR could not be looked up (gh pr list failed)".to_string(),
        Err(e) => format!("; its integration PR could not be looked up ({e})"),
    }
}


use super::*;

/// What proved a branch merged. `pr` matters past display: a branch name can
/// carry several merged PRs over its life, and only the one whose head is this
/// tip says which tickets this landing closed.
pub(super) struct Merged {
    pub(super) at: String,
    pub(super) by: String,
    pub(super) pr: Option<String>,
    /// A slice that landed on its spec's integration branch rather than the
    /// default branch.
    pub(super) slice: bool,
    /// The branch it landed on. Read while the branch's `base` config still
    /// exists: deleting the branch removes it.
    pub(super) into: String,
}

impl Cleanup {
    /// Step 2: is this branch merged? The tracker is the authority: a squash
    /// merge leaves none of the branch's commits in the default branch, so an
    /// ancestor test alone calls every squashed branch unmerged. A merged PR
    /// proves only the sha it merged at, so the tip must equal a merged PR's
    /// head. (A sweep once took "a PR from this branch once merged" as merged
    /// and deleted 87 unlanded commits.) Without gh, falls back to the
    /// ancestor test, fetching first: a stale origin/<default> deletes a
    /// branch that is not merged.
    ///
    /// A slice's recorded base `spec-<p>` counts as a landing alongside the
    /// default branch; a PR into any other base does not.
    pub(super) fn is_merged(&self, path: &str, b: &str) -> Option<Merged> {
        let default = default_branch(Path::new(path));
        let slice_of = recorded_spec_base(path, b);
        if on_path("gh")
            && let Some(slug) = origin_slug(Path::new(path))
        {
            let tip = quiet_stdout("git", &["-C", path, "rev-parse", "--verify", "-q", &format!("refs/heads/{b}")])
                .unwrap_or_default();
            let prs = quiet_stdout(
                "gh",
                &[
                    "pr", "list", "--repo", &slug, "--head", b, "--state", "merged", "--json", "number,headRefOid,baseRefName", "--jq",
                    r#".[] | "\(.number) \(.headRefOid) \(.baseRefName)""#,
                ],
            )
            .unwrap_or_default();
            let mut own_work: Option<bool> = None;
            for line in prs.lines() {
                let mut f = line.split_whitespace();
                let (n, h, into) = (f.next().unwrap_or(""), f.next().unwrap_or(""), f.next().unwrap_or(""));
                if h.is_empty() {
                    continue;
                }
                // A PR head the local tip is behind (`gh pr update-branch`
                // moved the remote) holds every commit of the tip, so it is
                // the tip's landing. `h` may be a commit only origin holds, so
                // fetch first, once; a fresh branch is an ancestor of
                // everything, so it needs work of its own.
                if h != tip {
                    let own = *own_work.get_or_insert_with(|| {
                        quiet_ok("git", &["-C", path, "fetch", "-q", "origin"]);
                        !tip.is_empty() && has_own_work(path, b)
                    });
                    if !(own && quiet_ok("git", &["-C", path, "merge-base", "--is-ancestor", &tip, h])) {
                        continue;
                    }
                }
                let slice = slice_of.as_deref() == Some(into);
                if into == default || slice {
                    return Some(Merged { at: h.to_string(), by: format!("PR #{n}"), pr: Some(n.to_string()), slice, into: into.to_string() });
                }
                let landing = slice_of.as_deref().map_or(format!("which is not {default}, and {b} has no recorded spec base"), |s| format!("which is neither {default} nor its recorded base {s}"));
                eprintln!("merge-cleanup: PR #{n} merged {b} into {into}, {landing}");
            }
        }
        quiet_ok("git", &["-C", path, "fetch", "-q", "origin"]);
        if !has_own_work(path, b) {
            return None;
        }
        let landings = std::iter::once((default, false)).chain(slice_of.map(|s| (s, true)));
        for (into, slice) in landings {
            let base = format!("origin/{into}");
            if quiet_ok("git", &["-C", path, "merge-base", "--is-ancestor", b, &base]) {
                let at = quiet_stdout("git", &["-C", path, "rev-parse", &base]).unwrap_or_default();
                return Some(Merged { at, by: base, pr: None, slice, into });
            }
        }
        None
    }

    /// A branch `is_merged` refused that has nothing to lose: its
    /// `implement-<n>` ticket is closed, and neither `refs/heads/<b>` nor a
    /// fetched `origin/<b>` holds a commit past `origin/<base>`. The remote
    /// tip counts because step 5 deletes it and only the local tip is recorded
    /// under `refs/deleted`. Returns the sentence naming those facts, or
    /// `None` when any does not read as true: an unreadable ticket, count or
    /// ref is never "moot".
    pub(super) fn moot_without_commits(&self, path: &str, b: &str) -> Option<String> {
        let n = ticket_number(b)?;
        if !on_path("gh") {
            return None;
        }
        let slug = origin_slug(Path::new(path))?;
        if lane::issue_state::read(&slug, n)?.state != "CLOSED" {
            return None;
        }
        let base = recorded_spec_base(path, b).unwrap_or_else(|| default_branch(Path::new(path)));
        let none_ahead = |tip: &str| {
            quiet_stdout("git", &["-C", path, "rev-list", "--count", &format!("origin/{base}..{tip}")]).is_some_and(|c| c.trim() == "0")
        };
        if !none_ahead(&format!("refs/heads/{b}")) {
            return None;
        }
        let remote = format!("refs/remotes/origin/{b}");
        if quiet_ok("git", &["-C", path, "rev-parse", "--verify", "-q", &remote]) && !none_ahead(&remote) {
            return None;
        }
        Some(format!("#{n} is closed and {b} has no commits ahead of {base}"))
    }
}

fn has_own_work(path: &str, b: &str) -> bool {
    let tip = quiet_stdout("git", &["-C", path, "rev-parse", "--verify", "-q", &format!("refs/heads/{b}")]).unwrap_or_default();
    match fork_point(path, b) {
        Some(fork) if !tip.is_empty() && tip != fork => {}
        Some(_) if !tip.is_empty() => {
            eprintln!("merge-cleanup: {b} is still at its fork point, so no ancestor test can show it landed");
            return false;
        }
        _ => {
            eprintln!("merge-cleanup: no fork point or tip could be read for {b}, so no ancestor test can show it landed");
            return false;
        }
    }
    if !has_own_commit(path, b) {
        eprintln!("merge-cleanup: no commit entry could be read in the reflog of {b}, so no ancestor test can show it landed");
        return false;
    }
    true
}

/// The spec integration branch `implement-dispatch` recorded `b` as a slice
/// of: `branch.<b>.base` when it reads `spec-<digits>`. Any other value was
/// set by hand and is no slice. `implement/fix_check.py`'s `SPEC_BASE` reads
/// the same key and shape: change both together.
pub(super) fn recorded_spec_base(path: &str, b: &str) -> Option<String> {
    let base = quiet_stdout("git", &["-C", path, "config", "--get", &format!("branch.{b}.base")])?;
    digits_after("spec-", &base)?;
    Some(base)
}

/// What follows `prefix` in `s`, when it is a non-empty run of digits.
pub(super) fn digits_after<'a>(prefix: &str, s: &'a str) -> Option<&'a str> {
    let n = s.strip_prefix(prefix)?;
    (!n.is_empty() && n.chars().all(|c| c.is_ascii_digit())).then_some(n)
}

/// Where `b` started: the sha `implement-dispatch` recorded in
/// `branch.<b>.forkpoint`, else the oldest entry of the branch's own reflog
/// for one dispatched before the key existed. `None` when neither reads.
fn fork_point(path: &str, b: &str) -> Option<String> {
    let sha = |s: String| (s.len() == 40 && s.chars().all(|c| c.is_ascii_hexdigit())).then_some(s);
    // A key that is set but is no sha is a malformed answer: not merged, not
    // a fall-through to the reflog.
    match quiet_stdout("git", &["-C", path, "config", "--get", &format!("branch.{b}.forkpoint")]) {
        Some(key) => sha(key),
        None => quiet_stdout("git", &["-C", path, "reflog", "show", "--format=%H", &format!("refs/heads/{b}")]).and_then(|log| log.lines().last().map(str::to_string)).and_then(sha),
    }
}

/// Whether `b`'s reflog holds a `commit` entry: a fast-forward or rebase sync
/// writes `merge`/`rebase` entries, never `commit`. `false` when the reflog
/// cannot be read.
fn has_own_commit(path: &str, b: &str) -> bool {
    quiet_stdout("git", &["-C", path, "reflog", "show", "--format=%gs", &format!("refs/heads/{b}")]).is_some_and(|log| log.lines().any(|l| l.starts_with("commit")))
}

/// The digits after `implement-`. `implement-spec-<n>` and any other name have
/// no ticket to clear.
pub(super) fn ticket_number(b: &str) -> Option<&str> {
    digits_after("implement-", b)
}

//! The claim: every ticket of the clump, or none.

use super::*;

pub(super) fn take(claim_set: &[Ticket], slug: &str) -> Result<(), ExitCode> {
    // Past here the clump is claimed; a failure says how to release it. A
    // ready-for-human ticket keeps its ready label through the build, so the
    // live labels stay a Chris-merges signal that outlives this session; a
    // ready-for-agent ticket still swaps its ready label for in-progress.
    // A claim is one gh call per ticket, so a call that fails after its
    // siblings succeeded rolls them back: the clump is claimed whole or not
    // at all, and a half-claimed clump is the state nobody can dispatch
    // from and nobody thinks to clear.
    let mut claimed: Vec<&Ticket> = Vec::new();
    for t in claim_set {
        // Read again right before the edit: the lock keeps other dispatches
        // out, not a hand claim or a run that predates the lock, and a
        // ticket taken since the refusal pass must not be claimed over —
        // or released by our rollback, which removes labels and an
        // assignee this run would then never have set.
        let reread = match lane::issue_state::read_timeout(&slug, &t.n, gh_query_timeout()) {
            Ok(v) => v,
            Err(e) => {
                release_claimed(&claimed, &slug);
                return Err(die_read_failed(e));
            }
        };
        let refusal = match reread {
            Some(i) if i.state != "OPEN" || i.has_label("in-progress") => {
                Some(Refusal::answer(format!("#{} is labelled in-progress or no longer open; another dispatch took it", t.n)))
            }
            Some(_) => None,
            None => Some(Refusal::read(format!("could not re-read #{} before claiming it (gh failed)", t.n))),
        };
        if let Some(refusal) = refusal {
            release_claimed(&claimed, &slug);
            return Err(die_refusal(refusal));
        }
        let mut claim_args: Vec<&str> = vec!["issue", "edit", &t.n, "--repo", &slug];
        if !t.chris_merges {
            claim_args.extend(["--remove-label", t.ready]);
        }
        if t.stripped_for.is_some() {
            claim_args.extend(["--remove-label", "documentation"]);
        }
        claim_args.extend(["--add-label", "in-progress", "--add-assignee", "@me"]);
        match run_timeout("gh", &claim_args, gh_mutation_timeout()) {
            Ok(c) if c.success => claimed.push(t),
            other => {
                // An edit that errored (a 502, a timeout) may still have
                // applied server-side: read the ticket back and release this
                // one too only when its claim is on (#1980). A read that
                // fails proves nothing, so the ticket is left as it is and
                // the message below says to check GitHub.
                let mut to_release = claimed.clone();
                let read_back = lane::issue_state::read_timeout(&slug, &t.n, gh_query_timeout());
                let applied = matches!(&read_back, Ok(Some(i)) if i.has_label("in-progress"));
                let verdict = match &read_back {
                    Ok(Some(_)) if applied => "the edit had applied and its claim was released",
                    Ok(Some(_)) => "read back: the claim is not on",
                    _ => "the read-back failed, so whether the edit applied is unknown: check GitHub before retrying",
                };
                if applied {
                    to_release.push(t);
                }
                release_claimed(&to_release, &slug);
                // Names the underlying gh output so a timeout here reads as
                // a timeout an operator should check GitHub over, not a
                // bare "could not claim" that looks like an ordinary gh
                // failure.
                let why = match other {
                    Ok(c) => c.combined,
                    Err(e) => e.to_string(),
                };
                return Err(die(format!("could not claim #{} (gh issue edit): {why} — {verdict}", t.n)));
            }
        }
    }
    Ok(())
}

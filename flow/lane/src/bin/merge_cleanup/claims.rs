//! Clearing the claims a landing closed.

use super::*;

impl Cleanup {
    /// Clear `in-progress` and the assignee from every ticket this branch's
    /// merge landed. A clump is one worker, one branch, one PR closing
    /// several tickets, so the PR's `closingIssuesReferences` is the list —
    /// the branch's own ticket alone left the rest of a clump showing a
    /// stale claim, hand-cleared six times on one trial clump. The branch
    /// must still be a plain `implement-<n>` or a spec's `spec-<p>`: a branch the lane did not cut
    /// is not a claim this command owns. No gh or no origin: nothing to do,
    /// and `true`. A failed edit is different: git cleanup already
    /// succeeded by then, so this returns `false` — `cleanup_branch` reads
    /// that into `self.claim_clear_failed`, which is what actually fails
    /// the run's exit code — with the exact re-run command on stderr, since
    /// that command is the only record of the edit that still needs to
    /// happen.
    ///
    /// A slice landing on its spec's integration branch (`slice`) clears
    /// the branch's own ticket while it is still open: the integration PR
    /// into the default branch closes it later, and GitHub fills
    /// `closingIssuesReferences` only for a PR into the default branch, so
    /// the ticket stays open until then.
    pub(super) fn clear_landed_claims(&self, path: &str, b: &str, pr: Option<&str>, slice: bool) -> bool {
        let Some(n) = claim_number(b) else { return true };
        let what = format!("clearing #{n}'s in-progress label and assignee");
        if !on_path("gh") {
            skip(&what, "gh is not on PATH");
            return true;
        }
        let Some(slug) = origin_slug(Path::new(path)) else {
            skip(&what, "no GitHub origin remote");
            return true;
        };
        // The union, ascending and each once: the tickets the merged PR
        // closes, plus the branch's own. The PR's closingIssuesReferences is
        // the clump's list and needs no bookkeeping of its own; keeping the
        // branch's ticket in the set whatever the PR says is what makes a PR
        // whose closing keyword never registered, and a --force run with no
        // merged PR to read, clear exactly what they cleared before clumps
        // existed. Sorted by length then text rather than by parsed number:
        // these are digit strings straight from a branch name, and a number
        // too long for u64 must not silently drop out of the set.
        let mut tickets: Vec<String> = vec![n.to_string()];
        let mut ok = true;
        match pr_closed_tickets(&slug, pr) {
            Ok(closed) => tickets.extend(closed.iter().map(u64::to_string)),
            // A lookup that failed is not a PR that closed nothing. Read as
            // one, it clears the branch's ticket, prints success and leaves
            // the rest of the clump claimed — the exact stale state clump
            // clearing exists to end. So the run fails, and the message
            // names the read to redo, because by now the branch is gone and
            // re-running merge-cleanup cannot repeat it.
            Err(why) => {
                ok = false;
                let pr = pr.unwrap_or("?");
                eprintln!(
                    "merge-cleanup: could not read which tickets PR #{pr} closes ({why}); any other ticket in \
                     its clump is still claimed — re-run: gh pr view {pr} --repo {slug} --json closingIssuesReferences"
                );
            }
        }
        tickets.sort_by(|a, b| a.len().cmp(&b.len()).then_with(|| a.cmp(b)));
        tickets.dedup();

        let mut cleared: Vec<String> = Vec::new();
        for t in &tickets {
            let open_ok = slice && t == n;
            match self.clear_one(&slug, t, open_ok) {
                Cleared::Done => cleared.push(format!("#{t}")),
                Cleared::Failed => ok = false,
                Cleared::Nothing => {}
            }
        }
        // Only a clump gets the summary: on a one-ticket PR the per-ticket
        // line above is already the whole report, and it is the line the
        // callers and tests read.
        if tickets.len() > 1 && !cleared.is_empty() {
            safe_println!("cleared {}", cleared.join(", "));
        }
        ok
    }

    /// One ticket's claim. A `gh issue view` that fails is reported, not
    /// treated as an open issue — an outage must not silently reproduce the
    /// stale claim this command exists to clear — but is still `Nothing`,
    /// since there was never a known edit to lose. `open_ok` clears an open
    /// issue too: a slice's own ticket, which its integration PR closes
    /// later.
    fn clear_one(&self, slug: &str, n: &str, open_ok: bool) -> Cleared {
        let what = format!("clearing #{n}'s in-progress label and assignee");
        let Some(issue) = lane::issue_state::read(slug, n) else {
            skip(&what, "gh issue view failed");
            return Cleared::Nothing;
        };
        if !(issue.state == "CLOSED" || open_ok) || !issue.has_label("in-progress") {
            return Cleared::Nothing;
        }
        let mut edit = vec!["issue", "edit", n, "--repo", slug, "--remove-label", "in-progress"];
        if !issue.assignees_csv.is_empty() {
            edit.push("--remove-assignee");
            edit.push(&issue.assignees_csv);
        }
        if !self.step(&what, "gh", &edit) {
            // "git cleanup completed" is only true when step 5 also
            // succeeded — said unconditionally, it would tell an operator
            // the branch was gone from origin when it wasn't.
            let cleanup_status =
                if self.remote_delete_failed { "git cleanup did not fully complete (the remote branch delete also failed)" } else { "git cleanup completed" };
            eprintln!(
                "merge-cleanup: {cleanup_status}, but could not clear #{n}'s in-progress label and assignee; re-run: gh {}",
                edit.join(" ")
            );
            return Cleared::Failed;
        }
        Cleared::Done
    }
}

enum Cleared {
    /// Nothing to do: the issue is still open (part of a bigger ticket, or
    /// reopened), it no longer carries `in-progress` (already cleared, and
    /// `gh issue edit` errors on a label a repo never defines), or it could
    /// not be read.
    Nothing,
    /// The label and the issue's assignees came off.
    Done,
    /// The edit failed. The caller folds this into the run's exit code; the
    /// re-run command is already on stderr.
    Failed,
}

/// The issues the merged PR `pr` closes, restricted to `slug`'s own repo. A
/// reference elsewhere is dropped and named on its own skip line: every edit
/// here goes out with `--repo <slug>`, so acting on that number would edit
/// an unrelated issue that happens to share it — and a claim this run is
/// leaving alone has to say so, or a cross-repo clump reads as cleared when
/// it is not.
///
/// One PR, named by the caller, not every merged PR the branch name ever
/// carried: a name is reused, and an earlier landing's tickets are not this
/// one's to unclaim. `is_merged` already picked the PR whose head is this
/// tip; this reads that one.
///
/// `Ok(vec![])` is GitHub's own answer that the PR closes nothing, and
/// `pr: None` — a `--force` run, or a merge proved by the ancestor test with
/// no PR to name — is the same: the caller falls back to the branch's own
/// ticket, as it did before clumps. `Err` is not that. The call failed, the
/// answer is not JSON, or it is JSON of the wrong shape: a
/// `closingIssuesReferences` that is not an array, or a reference with no
/// number. Those must not collapse into the empty answer — a cleanup that
/// cannot read the clump's list must not report success.
fn pr_closed_tickets(slug: &str, pr: Option<&str>) -> Result<Vec<u64>, String> {
    let Some(pr) = pr else { return Ok(Vec::new()) };
    // No owner/name to compare against means the same-repo filter below
    // cannot run, and every reference would be dropped in silence — the
    // same failure as an unreadable answer, so it is reported the same way.
    let Some((owner, name)) = slug.rsplit_once('/') else {
        return Err(format!("origin slug {slug} names no owner/name"));
    };
    let Some(out) = quiet_stdout("gh", &["pr", "view", pr, "--repo", slug, "--json", "closingIssuesReferences"]) else {
        return Err("gh pr view failed".into());
    };
    let Ok(body) = serde_json::from_str::<serde_json::Value>(&out) else {
        return Err("gh pr view answered something that is not JSON".into());
    };
    let Some(refs) = body.get("closingIssuesReferences").and_then(serde_json::Value::as_array) else {
        return Err("gh pr view answered no closingIssuesReferences array".into());
    };
    let mut tickets = Vec::new();
    for r in refs {
        let repo = r.get("repository");
        let r_name = repo.and_then(|v| v.get("name")).and_then(serde_json::Value::as_str).unwrap_or("");
        let r_owner = repo.and_then(|v| v.get("owner")).and_then(|v| v.get("login")).and_then(serde_json::Value::as_str).unwrap_or("");
        let Some(number) = r.get("number").and_then(serde_json::Value::as_u64) else {
            return Err("a closing reference has no issue number".into());
        };
        if (r_owner, r_name) != (owner, name) {
            skip(&format!("clearing {r_owner}/{r_name}#{number}"), &format!("another repo; this run only edits {slug}"));
            continue;
        }
        tickets.push(number);
    }
    Ok(tickets)
}

/// The ticket whose claim a landed branch clears: `ticket_number`'s, or the
/// spec issue behind an integration branch `spec-<p>` (#1814). Only the claim
/// clear reads it: `moot_without_commits` keeps `ticket_number`, since a spec
/// branch is never a slice's moot ticket.
fn claim_number(b: &str) -> Option<&str> {
    ticket_number(b).or_else(|| digits_after("spec-", b))
}

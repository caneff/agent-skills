
use super::*;

impl Cleanup {
    /// Clears `in-progress` and the assignee from every ticket this branch's
    /// merge landed: the PR's `closingIssuesReferences` plus the branch's own.
    /// Only an `implement-<n>` or `spec-<p>` branch: one the lane did not cut
    /// is not a claim this command owns. No gh or no origin is `true`. A
    /// failed edit is `false`, with the re-run command on stderr as the only
    /// record of the edit still owed.
    ///
    /// A slice landing on its spec's integration branch (`slice`) clears its
    /// own ticket while it is still open: GitHub fills
    /// `closingIssuesReferences` only for a PR into the default branch.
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
        // The branch's own ticket stays in the set whatever the PR says, for a
        // PR whose closing keyword never registered and a --force run with no
        // PR. Sorted by length then text, not parsed: a number too long for
        // u64 must not drop out of the set.
        let mut tickets: Vec<String> = vec![n.to_string()];
        let mut ok = true;
        match pr_closed_tickets(&slug, pr) {
            Ok(closed) => tickets.extend(closed.iter().map(u64::to_string)),
            // A failed lookup is not a PR that closed nothing: read as one, it
            // clears the branch's ticket and leaves the rest of the clump
            // claimed. The message names the read to redo, since the branch is
            // gone and a re-run cannot repeat it.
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
        if tickets.len() > 1 && !cleared.is_empty() {
            safe_println!("cleared {}", cleared.join(", "));
        }
        ok
    }

    /// A failed `gh issue view` is reported, never treated as an open issue,
    /// but is still `Nothing`: there was no known edit to lose. `open_ok`
    /// clears an open issue too: a slice's own ticket, which its integration
    /// PR closes later.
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
    /// Nothing to do: the issue is still open, no longer carries `in-progress`
    /// (`gh issue edit` errors on a label a repo never defines), or could not
    /// be read.
    Nothing,
    Done,
    Failed,
}

/// The issues the merged PR `pr` closes, in `slug`'s own repo only: every edit
/// goes out with `--repo <slug>`, so a reference elsewhere would edit an
/// unrelated issue sharing the number. It is dropped and named on a skip line.
///
/// One PR, named by the caller: a branch name is reused, and an earlier
/// landing's tickets are not this one's to unclaim.
///
/// `Ok(vec![])`, like `pr: None`, means the PR closes nothing. `Err` (a failed
/// call, or an answer of the wrong shape) must not collapse into that: a
/// cleanup that cannot read the clump's list must not report success.
fn pr_closed_tickets(slug: &str, pr: Option<&str>) -> Result<Vec<u64>, String> {
    let Some(pr) = pr else { return Ok(Vec::new()) };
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

/// `ticket_number`'s ticket, or the spec issue behind an integration branch
/// `spec-<p>`. Only the claim clear reads it: a spec branch is never a slice's
/// moot ticket, so `moot_without_commits` keeps `ticket_number`.
fn claim_number(b: &str) -> Option<&str> {
    ticket_number(b).or_else(|| digits_after("spec-", b))
}


use super::*;

pub(super) struct Site {
    pub(super) listing: worktree::Worktrees,
    pub(super) primary: String,
    pub(super) slug: String,
    pub(super) branch: String,
    pub(super) wt: PathBuf,
}

/// Takes the claim lock, which the caller holds until the last claim edit, and
/// installs the identity guard under it.
pub(super) fn site(args: &Args, request: &Request) -> Result<(Site, ClaimLock), ExitCode> {
    let Request { n, ns, .. } = request;
    let repo = args.repo.clone().unwrap_or_else(|| env::current_dir().map(|p| p.display().to_string()).unwrap_or_default());
    let listing = worktree::list_timeout(&repo, git_query_timeout()).map_err(die)?;
    let primary = listing.primary().to_string();
    let slug = github_slug(&primary)?;
    let branch = format!("implement-{n}");
    let wt = PathBuf::from(&primary).join(".claude/worktrees").join(&branch);

    // One dispatch per repo from first read to last claim edit: else two runs
    // both read a ticket free and claim it, and a rollback strips the other
    // run's label and assignee.
    let claim_lock_path = format!("{}/.implement-dispatch-claim-{}.lock", env::var("HOME").unwrap_or_default(), slug.replace('/', "__"));
    let claim_lock = ClaimLock::acquire(
        &claim_lock_path,
        &format!("pid {} claiming {}", std::process::id(), ns.iter().map(|n| format!("#{n}")).collect::<Vec<_>>().join(" ")),
    )
    .map_err(die)?;

    // Under the claim lock: two racing dispatches would rename the first's
    // wrapper over the user's real pre-commit hook.
    if let Err(e) = absolutize_hooks_path(&primary).and_then(|()| install_identity_guard(&primary)) {
        return Err(die(e));
    }

    Ok((Site { listing, primary, slug, branch, wt }, claim_lock))
}

/// Each ticket's number and its body, where the body could be read.
pub(super) type Bodies = Vec<(String, Option<String>)>;

/// Every ticket's refusals, and each ticket's body as it was read once.
pub(super) fn tickets(request: &Request, site: &Site) -> Result<(Vec<Ticket>, Bodies), ExitCode> {
    let Request { ns, .. } = request;
    let slug = site.slug.clone();
    // Every ticket is read and checked before any is claimed: a refused run
    // leaves nothing claimed, and the claim is all-or-nothing.
    let mut tickets: Vec<Ticket> = Vec::new();
    let mut bodies: Vec<(String, Option<String>)> = Vec::new();
    for n in ns {
        let issue = match lane::issue_state::read_timeout(&slug, n, gh_query_timeout()) {
            Ok(Some(issue)) => issue,
            Ok(None) => return Err(die_ticket(format!("#{n} is not an open issue"))),
            Err(e) => return Err(die_read_failed(e)),
        };
        if issue.state != "OPEN" {
            return Err(die_ticket(format!("#{n} is not an open issue")));
        }
        // in-progress first: a claimed ticket may have lost its ready label,
        // and "not labelled ready" would hide that someone is on it.
        if issue.has_label("in-progress") {
            return Err(die_ticket(format!("#{n} is labelled in-progress")));
        }
        let (ready, chris_merges) = match (issue.has_label("ready-for-agent"), issue.has_label("ready-for-human")) {
            (true, false) => ("ready-for-agent", false),
            (false, true) => ("ready-for-human", true),
            (true, true) => return Err(die_ticket(format!("#{n} is labelled both ready-for-agent and ready-for-human"))),
            (false, false) => return Err(die_ticket(format!("#{n} is not labelled ready-for-agent or ready-for-human"))),
        };
        if issue.has_label("needs-info") {
            return Err(die_ticket(format!("#{n} is labelled needs-info")));
        }
        if issue.has_label("spec") {
            return Err(die_ticket(format!("#{n} is labelled spec; run it with `drain --repo <checkout> --anchor {n}`")));
        }
        let labelled = issue.has_label("documentation");
        let (body, body_why) = match body_retrying(&slug, n) {
            Ok(b) => (Some(b), String::new()),
            Err(e) => (None, e),
        };
        // Only a documentation ticket tolerates an unreadable body (heavy,
        // label kept); any other cannot say what blocks it, so it is refused,
        // never read as unblocked.
        if body.is_none() && !labelled {
            return Err(die_read_failed(format!("could not read #{n}'s body to check its blockers: {body_why}")));
        }
        bodies.push((n.clone(), body.clone()));
        let body_unreadable = labelled && body.is_none();
        let stripped_for = if labelled { body.as_deref().and_then(lane::targets::first_code_target) } else { None };
        tickets.push(Ticket {
            n: n.clone(),
            ready,
            chris_merges,
            documentation: labelled && stripped_for.is_none() && !body_unreadable,
            stripped_for,
            body_unreadable,
        });
    }
    Ok((tickets, bodies))
}

//! The repository and workspace a dispatch is about, and the tickets it may
//! claim.

use super::*;

pub(super) struct Site {
    pub(super) listing: worktree::Worktrees,
    pub(super) primary: String,
    pub(super) slug: String,
    pub(super) branch: String,
    pub(super) wt: PathBuf,
    pub(super) agent: String,
}

/// Names the site, then takes the claim lock the caller holds until the last
/// claim edit, and installs the identity guard under it.
pub(super) fn site(args: &Args, request: &Request) -> Result<(Site, ClaimLock), ExitCode> {
    let Request { n, ns, mode, .. } = request;
    let mode = *mode;
    let repo = args.repo.clone().unwrap_or_else(|| env::current_dir().map(|p| p.display().to_string()).unwrap_or_default());
    // The one listing a dispatch takes: it names the primary checkout and,
    // after the fetch, answers whether the workspace path is already
    // registered. A listing that failed is an error, never "not registered".
    let listing = worktree::list_timeout(&repo, git_query_timeout()).map_err(die)?;
    let primary = listing.primary().to_string();
    let slug = github_slug(&primary)?;
    let branch = format!("{}-{n}", mode.branch_prefix());
    let wt = PathBuf::from(&primary).join(".claude/worktrees").join(&branch);
    let suffix = match mode {
        Mode::Plain => format!("-{n}"),
        Mode::Spec { .. } => format!("-spec-{n}"),
    };
    let repo_name = Path::new(&primary).file_name().and_then(|f| f.to_str()).unwrap_or("");
    let agent = agent_name(repo_name, &suffix);

    // One dispatch at a time per repository from the first read to the last
    // claim edit: without it, two runs naming one ticket both read it free
    // and both claim it, and a rollback would then remove the other run's
    // label and assignee.
    let claim_lock_path = format!("{}/.implement-dispatch-claim-{}.lock", env::var("HOME").unwrap_or_default(), slug.replace('/', "__"));
    let claim_lock = ClaimLock::acquire(
        &claim_lock_path,
        &format!("pid {} claiming {}", std::process::id(), ns.iter().map(|n| format!("#{n}")).collect::<Vec<_>>().join(" ")),
    )
    .map_err(die)?;

    // Inside the claim lock: two dispatches of the same repo can both find
    // a foreign pre-commit and both try to take ownership of it —
    // serialized here, the second sees the first's wrapper already in place
    // and does nothing, instead of renaming the first dispatch's own install
    // over the user's real hook.
    if let Err(e) = install_identity_guard(&primary) {
        return Err(die(e));
    }

    Ok((Site { listing, primary, slug, branch, wt, agent }, claim_lock))
}

/// Each ticket's number and its body, where the body could be read.
pub(super) type Bodies = Vec<(String, Option<String>)>;

/// Every ticket's refusals, and each ticket's body as it was read once.
pub(super) fn tickets(args: &Args, request: &Request, site: &Site) -> Result<(Vec<Ticket>, Bodies), ExitCode> {
    let Request { ns, mode, .. } = request;
    let mode = *mode;
    let slug = site.slug.clone();
    // Refusals first, so a refused run leaves nothing claimed or created —
    // and every ticket of the clump is read before any of them is claimed,
    // which is what makes the claim all-or-nothing.
    let mut tickets: Vec<Ticket> = Vec::new();
    // Each ticket's body, read once: the blocker check below reads them.
    let mut bodies: Vec<(String, Option<String>)> = Vec::new();
    for n in ns {
        let issue = match lane::issue_state::read_timeout(&slug, n, gh_query_timeout()) {
            Ok(Some(issue)) => issue,
            Ok(None) => return Err(die(format!("#{n} is not an open issue"))),
            Err(e) => return Err(die_read_failed(e)),
        };
        if issue.state != "OPEN" {
            return Err(die(format!("#{n} is not an open issue")));
        }
        // The held label first: a ticket a run has claimed carries
        // in-progress beside (or instead of) its ready label, and "not
        // labelled ready" would hide that someone is already on it (#2142).
        if args.resume {
            // A resumed spec is the one a run already claimed: in-progress
            // is the precondition, and nothing here claims or releases it.
            if !issue.has_label("in-progress") || !issue.has_label("spec") {
                return Err(die(format!("#{n} is not a claimed spec (labels in-progress and spec); nothing to resume, dispatch it without --resume")));
            }
            if issue.has_label("needs-info") {
                return Err(die(format!("#{n} is labelled needs-info")));
            }
            tickets.push(Ticket { n: n.clone(), ready: "ready-for-agent", chris_merges: false, documentation: false, stripped_for: None, body_unreadable: false });
            continue;
        }
        if issue.has_label("in-progress") {
            return Err(die(format!("#{n} is labelled in-progress{}", claimed_pr_note(&slug, n, mode))));
        }
        // The ready label the claim swaps for in-progress. A ready-for-human
        // ticket is built the same way, but its brief says Chris merges it.
        let (ready, chris_merges) = match (issue.has_label("ready-for-agent"), issue.has_label("ready-for-human")) {
            (true, false) => ("ready-for-agent", false),
            (false, true) => ("ready-for-human", true),
            (true, true) => return Err(die(format!("#{n} is labelled both ready-for-agent and ready-for-human"))),
            (false, false) => return Err(die(format!("#{n} is not labelled ready-for-agent or ready-for-human"))),
        };
        if issue.has_label("needs-info") {
            return Err(die(format!("#{n} is labelled needs-info")));
        }
        match (mode, issue.has_label("spec")) {
            (Mode::Spec { .. }, false) => return Err(die(format!("#{n} is not labelled spec"))),
            (Mode::Plain, true) => return Err(die(format!("#{n} is labelled spec; dispatch it with --spec {n} --slots <k>"))),
            (Mode::Spec { .. }, true) if chris_merges => {
                return Err(die(format!("#{n} is labelled ready-for-human; a spec run has no Chris-merges brief")));
            }
            _ => {}
        }
        // A `documentation` label is a filer's claim; the body's targets are
        // the evidence. An unreadable body cannot show the ticket is prose, so
        // it goes heavy — but nothing shows the label wrong, so it is kept.
        let labelled = issue.has_label("documentation");
        // Read for every ticket: its `Blocked by` section is checked below.
        let (body, body_why) = match body_retrying(&slug, n) {
            Ok(b) => (Some(b), String::new()),
            Err(e) => (None, e),
        };
        // A ticket labelled documentation keeps its old reading of an
        // unreadable body (heavy, label kept); any other ticket cannot say
        // what blocks it, so it is refused, never read as unblocked. The
        // refusal says why and exits as a failed read (#2133).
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

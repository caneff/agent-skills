//! `run()`, cut into its stages in the order a dispatch takes them: the
//! request, the site and its tickets, the gate before the claim, the claim
//! and the report.

mod claim;
mod gate;
mod preflight;
mod report;
mod request;

use super::*;
use gate::Facts;
use preflight::Site;
use request::Request;

pub(crate) fn run() -> Result<(), ExitCode> {
    let mut raw_args: Vec<String> = env::args().skip(1).collect();
    let args = match parse_args(std::mem::take(&mut raw_args)) {
        Parsed::Help => {
            safe_print!("{HELP}");
            return Ok(());
        }
        Parsed::Err(e) => return Err(die(e)),
        Parsed::Args(a) => a,
    };

    if args.branch_only {
        let numbered = args.spec && args.ns.len() == 1 && is_number(&args.ns[0]);
        let extra = args.backend.is_some() || args.model.is_some() || args.run.is_some() || args.clump || args.subagent || args.await_slot;
        if !numbered || extra {
            return Err(die("--branch-only takes only --repo <path> and --spec <issue number>"));
        }
        let repo = args.repo.clone().unwrap_or_else(|| env::current_dir().map(|p| p.display().to_string()).unwrap_or_default());
        return branch_step(&repo, &args.ns[0]);
    }
    if args.await_slot {
        // `--spec <n>` asks about a spec run's room. Anything that only means
        // something to a dispatch is refused, never silently dropped.
        let numbered = if args.spec {
            args.ns.len() == 1 && is_number(&args.ns[0])
        } else {
            args.ns.is_empty()
        };
        let extra = args.backend.is_some() || args.model.is_some() || args.run.is_some() || args.clump || args.subagent;
        if !numbered || extra {
            return Err(die("--await-slot takes only --repo <path> and --spec <issue number>"));
        }
        let mode = if args.spec { Mode::Spec } else { Mode::Plain };
        let repo = args.repo.clone().unwrap_or_else(|| env::current_dir().map(|p| p.display().to_string()).unwrap_or_default());
        return await_slot(&repo, mode);
    }
    let request = request::read(&args)?;
    if request.backend == Backend::Agy {
        gate::check_gemini_quota()?;
    }
    let (site, claim_lock) = preflight::site(&args, &request)?;
    let (tickets, bodies) = preflight::tickets(&request, &site)?;
    let gate::Gate { base, facts } = gate::check(&args, &request, &site, &tickets, &bodies)?;

    claim::take(&tickets, &site.slug)?;
    drop(claim_lock);
    let claim = Claim { tickets: &tickets, slug: &site.slug, wt: &site.wt };
    let dispatch = Dispatch { args: &args, request: &request, site: &site, tickets: &tickets, base: &base, facts: &facts };

    // The session's own `Agent` call makes the worker's workspace and branch,
    // so the claim and, for a slice, the base key are all there is to prepare.
    report::subagent(&dispatch, &claim)
}

/// What the report stage reads.
struct Dispatch<'a> {
    args: &'a Args,
    request: &'a Request,
    site: &'a Site,
    tickets: &'a [Ticket],
    base: &'a Base,
    facts: &'a Facts,
}

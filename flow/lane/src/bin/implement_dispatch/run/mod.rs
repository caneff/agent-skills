//! `run()`, cut into its stages in the order a dispatch takes them: the
//! request, the site and its tickets, the controller, the gate before the
//! claim, the claim, the workspace, the brief and the report.

mod brief;
mod claim;
mod controller;
mod gate;
mod preflight;
mod report;
mod request;
mod workspace;

use super::*;
use controller::Controller;
use gate::Facts;
use preflight::Site;
use request::Request;

pub(crate) fn run() -> Result<(), ExitCode> {
    let mut raw_args: Vec<String> = env::args().skip(1).collect();
    // Hidden critical-section entry point run under `flock`; never reached
    // through normal flag parsing.
    if raw_args.first().map(String::as_str) == Some("--seed-trust") {
        if raw_args.len() != 3 {
            eprintln!("implement-dispatch: --seed-trust needs a claude.json path and a workspace path");
            return Err(ExitCode::FAILURE);
        }
        let code = seed_trust(&raw_args[1], &raw_args[2]);
        return if code == ExitCode::SUCCESS { Ok(()) } else { Err(code) };
    }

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
        let extra = args.backend.is_some() || args.model.is_some() || args.controller.is_some() || args.run.is_some() || args.slots.is_some() || args.clump || args.resume || args.subagent || args.await_slot;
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
        let extra = args.backend.is_some() || args.model.is_some() || args.controller.is_some() || args.run.is_some() || args.slots.is_some() || args.clump || args.resume || args.subagent;
        if !numbered || extra {
            return Err(die("--await-slot takes only --repo <path> and --spec <issue number>"));
        }
        let mode = if args.spec { Mode::Spec { slots: DEFAULT_SPEC_SLOTS } } else { Mode::Plain };
        let repo = args.repo.clone().unwrap_or_else(|| env::current_dir().map(|p| p.display().to_string()).unwrap_or_default());
        return await_slot(&repo, mode);
    }
    let request = request::read(&args)?;
    if request.backend == Backend::Agy {
        gate::check_gemini_quota()?;
    }
    let (site, claim_lock) = preflight::site(&args, &request)?;
    let (tickets, bodies) = preflight::tickets(&args, &request, &site)?;
    let controller = controller::resolve(&args, &site)?;
    let gate::Gate { slot, base, facts } = gate::check(&args, &request, &site, &tickets, &bodies)?;

    // A resumed spec is already claimed by the run that was stopped: nothing
    // is claimed again, so nothing is rolled back or released if this fails.
    let claim_set: &[Ticket] = if args.resume { &[] } else { &tickets };
    claim::take(claim_set, &site.slug)?;
    drop(claim_lock);
    let claim = Claim { tickets: claim_set, slug: &site.slug, wt: &site.wt };
    let dispatch = Dispatch { args: &args, request: &request, site: &site, tickets: &tickets, controller: &controller, base: &base, facts: &facts };

    // The subagent's own harness makes its workspace and branch, so the claim
    // and, for a slice, the base key are all there is to prepare.
    if args.subagent {
        return report::subagent(&dispatch, &claim);
    }

    // A resumed spec has its workspace, fork point and integration branch.
    if !args.resume {
        workspace::create(&site, &facts.default, &base, &controller.home, &claim)?;
    }
    workspace::prepare(&site, &controller, &claim)?;
    let pane = workspace::start_agent(&request.model, &site, &controller.home, &claim)?;

    drop(slot);
    let described = brief::deliver(&dispatch, &claim, &pane)?;
    report::dispatched(&dispatch, &described);
    Ok(())
}

/// What the brief and report stages read.
struct Dispatch<'a> {
    args: &'a Args,
    request: &'a Request,
    site: &'a Site,
    tickets: &'a [Ticket],
    controller: &'a Controller,
    base: &'a Base,
    facts: &'a Facts,
}

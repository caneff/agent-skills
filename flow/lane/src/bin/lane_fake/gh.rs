//! The `gh` role: `issue view`/`edit` and the `api` reads.

use std::env;
use std::process::ExitCode;
use crate::barrier::view_barrier;
use crate::gh_pr::{gh_pr_closes, gh_pr_list};
use crate::proc::{hang_forever, hangs_on};

/// A spec's slice count: GH_SUBISSUES_<n>, else GH_SUBISSUES, else 0.
fn subissue_total(n: &str) -> String {
    env::var(format!("GH_SUBISSUES_{n}")).or_else(|_| env::var("GH_SUBISSUES")).unwrap_or_else(|_| "0".into())
}

pub(crate) fn run_gh(args: &[String]) -> ExitCode {
    if hangs_on("GH_HANG", args) {
        hang_forever();
    }
    let a0 = args.first().map(String::as_str).unwrap_or("");
    let a1 = args.get(1).map(String::as_str).unwrap_or("");
    if (a0, a1) == ("issue", "view") {
        // A clump's tickets differ from each other, so GH_ISSUE_<n> gives
        // one ticket its own `<state>\t<labels>\t<assignees>` row; an empty
        // one is the fake's "no issue" failure for that ticket alone. The
        // GH_STATE/GH_LABELS/GH_ASSIGNEES trio still answers every ticket
        // with no row of its own.
        let n = args.get(2).map(String::as_str).unwrap_or("");
        // `--json body` is the body read: GH_BODY_<n>, else GH_BODY.
        if args.iter().any(|a| a == "body") {
            if env::var(format!("GH_BODY_FAIL_{n}")).is_ok() {
                eprintln!("body read failed");
                return ExitCode::FAILURE;
            }
            // `GH_BODY_FLAKY_<n>=<k>` fails the first k body reads of ticket
            // n and answers the rest, counted in a file beside the call log.
            if let Some(k) = env::var(format!("GH_BODY_FLAKY_{n}")).ok().and_then(|v| v.parse::<u32>().ok()) {
                let counter = format!("{}.flaky-{n}", env::var("CALL_LOG").unwrap_or_default());
                let seen: u32 = std::fs::read_to_string(&counter).ok().and_then(|v| v.trim().parse().ok()).unwrap_or(0);
                let _ = std::fs::write(&counter, (seen + 1).to_string());
                if seen < k {
                    eprintln!("gh: Post \"https://api.github.com/graphql\": net/http: TLS handshake timeout");
                    return ExitCode::FAILURE;
                }
            }
            let body = env::var(format!("GH_BODY_{n}")).or_else(|_| env::var("GH_BODY")).unwrap_or_default();
            println!("{body}");
            return ExitCode::SUCCESS;
        }
        // `--json subIssuesSummary` is a spec's slice count:
        // GH_SUBISSUES_<n>, else GH_SUBISSUES, else 0, as gh answers an
        // issue with none; GH_SUBISSUES_FAIL_<n> fails the read.
        if args.iter().any(|a| a == "subIssuesSummary") {
            if env::var(format!("GH_SUBISSUES_FAIL_{n}")).is_ok() {
                eprintln!("sub-issue read failed");
                return ExitCode::FAILURE;
            }
            println!("{}", subissue_total(n));
            return ExitCode::SUCCESS;
        }
        let row = match env::var(format!("GH_ISSUE_{n}")) {
            Ok(row) => row,
            Err(_) => {
                let state = env::var("GH_STATE").unwrap_or_default();
                let labels = env::var("GH_LABELS").unwrap_or_default();
                let assignees = env::var("GH_ASSIGNEES").unwrap_or_default();
                format!("{state}\t{labels}\t{assignees}")
            }
        };
        if row.starts_with('\t') || row.is_empty() {
            eprintln!("no issue");
            return ExitCode::FAILURE;
        }
        // `GH_CLAIM_DIR` makes a claim stick: an edit adding in-progress
        // leaves `<dir>/<n>`, and a later view of that ticket carries the
        // label — what lets a test see two dispatches claim one ticket.
        // `GH_CLAIM_HIDE_UNTIL_EDIT=<n>` hides that ticket's claim from its
        // first view only, so the ticket reads free once and held after.
        let mut claimed = env::var("GH_CLAIM_DIR").is_ok_and(|d| std::path::Path::new(&d).join(n).exists());
        if let (Ok(dir), Ok(hide)) = (env::var("GH_CLAIM_DIR"), env::var("GH_CLAIM_HIDE_UNTIL_EDIT")) {
            let seen = std::path::Path::new(&dir).join(format!("{n}.viewed"));
            if hide == n && !seen.exists() {
                let _ = std::fs::write(&seen, "");
                claimed = false;
            }
        }
        let row = if claimed {
            let mut f: Vec<&str> = row.splitn(3, '\t').collect();
            f.resize(3, "");
            let labels = if f[1].is_empty() { "in-progress".to_string() } else { format!("{},in-progress", f[1]) };
            format!("{}\t{labels}\t{}", f[0], f[2])
        } else {
            row
        };
        // The claim decision above is captured before the barrier, not
        // after: releasing the barrier only unblocks the *return* of this
        // call, so both dispatches decide from state that existed before
        // either could possibly have edited — deciding after release left
        // a real (if narrow) gap where one process could read, decide,
        // spawn its edit and finish before the other's own post-release
        // read even ran.
        view_barrier(n);
        // Tab-delimited, matching lane::issue_state::read's `-q` query: a
        // label or login can hold a space but never a tab.
        println!("{row}");
    }
    // `api --paginate --slurp repos/<o>/<r>/issues/<n>/dependencies/blocked_by?per_page=100`:
    // one row per space-separated entry of GH_BLOCKED_BY_<n>, a number for this
    // repo or `owner/repo#<n>` for another, open unless it ends in `:closed`;
    // GH_BLOCKED_BY_FAIL_<n> fails the read, and so does a call that would not
    // get every page as one JSON answer.
    let api_path = args.iter().skip(1).find(|a| a.starts_with("repos/")).map(String::as_str).unwrap_or("");
    let blockers_of = if a0 == "api" { api_path.strip_suffix("/dependencies/blocked_by?per_page=100").and_then(|p| p.rsplit('/').next()) } else { None };
    if let Some(n) = blockers_of {
        if env::var(format!("GH_BLOCKED_BY_FAIL_{n}")).is_ok() {
            eprintln!("gh: Server Error (HTTP 502)");
            return ExitCode::FAILURE;
        }
        if !["--paginate", "--slurp"].iter().all(|f| args.iter().any(|a| a == f)) {
            eprintln!("lane-fake: the blocker list is read without --paginate --slurp");
            return ExitCode::FAILURE;
        }
        let here = api_path.trim_start_matches("repos/").split("/issues/").next().unwrap_or("");
        let rows: Vec<String> = env::var(format!("GH_BLOCKED_BY_{n}"))
            .unwrap_or_default()
            .split_whitespace()
            .map(|b| {
                let (name, state) = b.split_once(':').unwrap_or((b, "open"));
                let (repo, number) = name.split_once('#').unwrap_or((here, name));
                format!(r#"{{"number":{number},"state":"{state}","repository_url":"https://api.github.com/repos/{repo}"}}"#)
            })
            .collect();
        println!("[[{}]]", rows.join(","));
        return ExitCode::SUCCESS;
    }
    // `api --paginate --slurp repos/<o>/<r>/issues/<n>/sub_issues`:
    // GH_SUBISSUE_LIST_<n> is the pages verbatim, unset is as many open
    // unlabelled rows as the slice count below; GH_SUBISSUE_LIST_FAIL_<n>
    // fails the read.
    let listed = if a0 == "api" { api_path.strip_suffix("/sub_issues").and_then(|p| p.rsplit('/').next()) } else { None };
    if let Some(n) = listed {
        if env::var(format!("GH_SUBISSUE_LIST_FAIL_{n}")).is_ok() {
            eprintln!("gh: Server Error (HTTP 502)");
            return ExitCode::FAILURE;
        }
        let unlisted = || {
            let rows: Vec<String> = (0..subissue_total(n).parse().unwrap_or(0))
                .map(|i: u32| format!("{{\"number\":{},\"state\":\"open\",\"labels\":[]}}", 9000 + i))
                .collect();
            format!("[[{}]]", rows.join(","))
        };
        println!("{}", env::var(format!("GH_SUBISSUE_LIST_{n}")).unwrap_or_else(|_| unlisted()));
        return ExitCode::SUCCESS;
    }
    // `api --paginate --slurp repos/<o>/<r>/issues?…labels=needs-info`:
    // GH_NEEDS_INFO_LIST is the pages verbatim, unset is none;
    // GH_NEEDS_INFO_LIST_FAIL fails the read.
    if a0 == "api" && api_path.contains("/issues?") && api_path.contains("labels=needs-info") {
        if env::var("GH_NEEDS_INFO_LIST_FAIL").is_ok() {
            eprintln!("gh: Server Error (HTTP 502)");
            return ExitCode::FAILURE;
        }
        println!("{}", env::var("GH_NEEDS_INFO_LIST").unwrap_or_else(|_| "[[]]".into()));
        return ExitCode::SUCCESS;
    }
    // `api repos/<o>/<r>/issues/<n>/parent`: GH_PARENT_<n> is the parent's
    // number; unset is gh's own 404 for a ticket with no parent, and
    // GH_PARENT_FAIL_<n> any other failure.
    let parent_of = if a0 == "api" { a1.strip_suffix("/parent").and_then(|p| p.rsplit('/').next()) } else { None };
    if let Some(n) = parent_of {
        if env::var(format!("GH_PARENT_FAIL_{n}")).is_ok() {
            eprintln!("gh: Server Error (HTTP 502)");
            return ExitCode::FAILURE;
        }
        return match env::var(format!("GH_PARENT_{n}")) {
            Ok(p) => {
                println!("{p}");
                ExitCode::SUCCESS
            }
            Err(_) => {
                eprintln!("gh: No parent issue found (HTTP 404)");
                ExitCode::FAILURE
            }
        };
    }
    if (a0, a1) == ("issue", "edit") {
        // A comma-separated list of the ticket numbers whose edit fails, so
        // a clump test can fail one ticket's edit among several.
        let which = env::var("GH_ISSUE_EDIT_FAIL").unwrap_or_default();
        let n = args.get(2).map(String::as_str).unwrap_or("");
        if which.split(',').any(|t| !t.is_empty() && t == n) {
            eprintln!("gh: issue edit failed");
            return ExitCode::FAILURE;
        }
        if let Ok(dir) = env::var("GH_CLAIM_DIR") {
            let claim = std::path::Path::new(&dir).join(n);
            if args.windows(2).any(|w| w[0] == "--add-label" && w[1] == "in-progress") {
                let _ = std::fs::write(&claim, "");
            }
            if args.windows(2).any(|w| w[0] == "--remove-label" && w[1] == "in-progress") {
                let _ = std::fs::remove_file(&claim);
            }
        }
        // `GH_ISSUE_EDIT_APPLIED_FAIL` names the tickets whose claim edit is
        // applied server-side and then reports an error (a 502 on the reply).
        let applied = env::var("GH_ISSUE_EDIT_APPLIED_FAIL").unwrap_or_default();
        if applied.split(',').any(|t| !t.is_empty() && t == n) && args.windows(2).any(|w| w[0] == "--add-label" && w[1] == "in-progress") {
            eprintln!("gh: HTTP 502");
            return ExitCode::FAILURE;
        }
    }
    if (a0, a1) == ("pr", "list") {
        return gh_pr_list(args);
    }
    if (a0, a1) == ("pr", "view") {
        let pr = args.get(2).map(String::as_str).unwrap_or("");
        if args.windows(2).any(|w| w[0] == "--json" && w[1].contains("closingIssuesReferences")) {
            let repo = args.windows(2).find(|w| w[0] == "--repo").map(|w| w[1].as_str()).unwrap_or("");
            return gh_pr_closes(pr, repo);
        }
        // PR 7 is caneff/merged-one, the bash stub's one resolvable PR.
        if pr != "7" {
            return ExitCode::FAILURE;
        }
        println!("caneff/merged-one");
    }
    ExitCode::SUCCESS
}

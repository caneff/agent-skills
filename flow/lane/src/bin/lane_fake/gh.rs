
use std::env;
use std::process::ExitCode;
use crate::barrier::view_barrier;
use crate::gh_pr::{gh_pr_closes, gh_pr_list};
use crate::proc::{hang_forever, hangs_on};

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
        let n = args.get(2).map(String::as_str).unwrap_or("");
        if args.iter().any(|a| a == "body") {
            if env::var(format!("GH_BODY_FAIL_{n}")).is_ok() {
                eprintln!("body read failed");
                return ExitCode::FAILURE;
            }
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
        // `GH_CLAIM_DIR` makes a claim stick, so a test can see two dispatches
        // claim one ticket; `GH_CLAIM_HIDE_UNTIL_EDIT=<n>` hides it from that
        // ticket's first view only.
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
        // Decided before the barrier, not after: release only unblocks this
        // call's return, so both dispatches answer from state neither could
        // yet have edited.
        view_barrier(n);
        println!("{row}");
    }
    // A GH_BLOCKED_BY_<n> entry is a number for this repo or `owner/repo#<n>` for
    // another, open unless it ends in `:closed`.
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
    if a0 == "api" && api_path.contains("/issues?") && api_path.contains("labels=needs-info") {
        if env::var("GH_NEEDS_INFO_LIST_FAIL").is_ok() {
            eprintln!("gh: Server Error (HTTP 502)");
            return ExitCode::FAILURE;
        }
        println!("{}", env::var("GH_NEEDS_INFO_LIST").unwrap_or_else(|_| "[[]]".into()));
        return ExitCode::SUCCESS;
    }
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
        // The claim edit is applied server-side, then the reply is a 502.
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
        if pr != "7" {
            return ExitCode::FAILURE;
        }
        println!("caneff/merged-one");
    }
    ExitCode::SUCCESS
}

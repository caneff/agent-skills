//! The `gh pr list`/`pr view` answers.

use std::env;
use std::path::Path;
use std::process::ExitCode;
use crate::env_flag;

/// `pr list --head <b> --state merged --json ... --jq ...`: a merged PR #7
/// for each branch with a file under `$GH_PR_HEADS` (`/` spelled `__`)
/// holding the sha that PR merged at, and the base it merged into; nothing
/// for any other branch.
/// The `closingIssuesReferences` form is answered separately, from
/// `$GH_PR_CLOSES`.
pub(crate) fn gh_pr_list(args: &[String]) -> ExitCode {
    // `--base spec-<p> --state merged --json body`: the merged PRs' bodies
    // into an integration branch, from GH_MERGED_BODIES (GH_MERGED_FAIL
    // fails the read).
    if args.iter().any(|a| a == "--base") && !args.iter().any(|a| a == "--head") {
        if env_flag("GH_MERGED_FAIL") {
            eprintln!("gh: Server Error (HTTP 502)");
            return ExitCode::FAILURE;
        }
        println!("{}", env::var("GH_MERGED_BODIES").unwrap_or_default());
        return ExitCode::SUCCESS;
    }
    let head = args.windows(2).find(|w| w[0] == "--head").map(|w| w[1].as_str()).unwrap_or("");
    let jq = args.iter().any(|a| a == "--jq");
    let dir = env::var("GH_PR_HEADS").unwrap_or_default();
    let Ok(body) = std::fs::read_to_string(Path::new(&dir).join(head.replace('/', "__"))) else {
        if !jq {
            println!("[]");
        }
        return ExitCode::SUCCESS;
    };
    // One merged PR per line, `<number> <oid> [<base>]`, the base `main`
    // when the line names none. A line holding an oid alone is PR 7 into
    // main, the one-PR shape every fixture but the branch-name-reuse and
    // slice ones records.
    let prs: Vec<(String, String, String)> = body
        .lines()
        .filter(|l| !l.trim().is_empty())
        .map(|l| match l.split_whitespace().collect::<Vec<_>>()[..] {
            [n, oid, base] => (n.to_string(), oid.to_string(), base.to_string()),
            [n, oid] => (n.to_string(), oid.to_string(), "main".to_string()),
            _ => ("7".to_string(), l.trim().to_string(), "main".to_string()),
        })
        .collect();
    if jq {
        for (n, oid, base) in &prs {
            println!("{n} {oid} {base}");
        }
    } else {
        let items: Vec<String> = prs
            .iter()
            .map(|(n, oid, base)| format!("{{\"number\":{n},\"headRefOid\":\"{oid}\",\"baseRefName\":\"{base}\"}}"))
            .collect();
        println!("[{}]", items.join(","));
    }
    ExitCode::SUCCESS
}

/// `pr view <n> --json closingIssuesReferences`: PR `<n>` closes the tickets
/// listed in `$GH_PR_CLOSES/<n>`, one per line, each either `<number>` for a
/// ticket in the PR's own repo or `<owner>/<name>#<number>` for one
/// elsewhere. Keyed by PR number, not by branch: a branch name can carry
/// several merged PRs over its life, and only the one matching the landing
/// says what that landing closed. No file for the PR means it closes
/// nothing. A bare number's repository is `--repo`'s own slug, so the
/// caller's same-repo filter sees a match whatever the scratch origin is
/// named.
pub(crate) fn gh_pr_closes(pr: &str, repo: &str) -> ExitCode {
    // The ways the real call stops being an authoritative answer: it fails
    // outright, answers something that is not JSON, or answers JSON of the
    // wrong shape.
    match env::var("GH_PR_CLOSES_FAIL").unwrap_or_default().as_str() {
        "fail" => {
            eprintln!("gh: could not read the pull request");
            return ExitCode::FAILURE;
        }
        "garbage" => {
            println!("not json at all");
            return ExitCode::SUCCESS;
        }
        "wrong-shape" => {
            println!(r#"{{"closingIssuesReferences":"nope"}}"#);
            return ExitCode::SUCCESS;
        }
        "no-number" => {
            println!(r#"{{"closingIssuesReferences":[{{"repository":{{"name":"x","owner":{{"login":"y"}}}}}}]}}"#);
            return ExitCode::SUCCESS;
        }
        _ => {}
    }
    let dir = env::var("GH_PR_CLOSES").unwrap_or_default();
    let body = std::fs::read_to_string(Path::new(&dir).join(pr)).unwrap_or_default();
    let refs: Vec<String> = body
        .lines()
        .filter(|l| !l.trim().is_empty())
        .map(|line| {
            let (slug, n) = match line.trim().split_once('#') {
                Some((slug, n)) => (slug, n),
                None => (repo, line.trim()),
            };
            let (owner, name) = slug.rsplit_once('/').unwrap_or(("", slug));
            format!(r#"{{"number":{n},"repository":{{"name":"{name}","owner":{{"login":"{owner}"}}}}}}"#)
        })
        .collect();
    println!(r#"{{"closingIssuesReferences":[{}]}}"#, refs.join(","));
    ExitCode::SUCCESS
}

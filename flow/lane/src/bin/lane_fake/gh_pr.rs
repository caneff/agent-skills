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
    let json_fields = args.windows(2).find(|w| w[0] == "--json").map(|w| w[1].as_str()).unwrap_or("");
    // `controller-restore` asks `--json number,state`, a different shape from
    // merge-cleanup's `--json number,headRefOid` below — routed on the field
    // list rather than a new flag, so the two fakes can never be confused for
    // each other by a caller that forgets to set the right env var.
    if is_status_json_shape(json_fields) {
        return gh_pr_list_status(head, jq);
    }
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

/// Whether `--json`'s field list is exactly `controller-restore`'s
/// `number,state` shape — not merely a list that happens to mention
/// `state`: a future `--json number,headRefOid,state` would otherwise
/// route here by accident and get the wrong fake's answer instead of
/// failing loud. Test-only code: panic rather than silently fall through
/// to `gh_pr_list`'s own `GH_PR_HEADS` shape, which would answer a
/// `state`-bearing request with `headRefOid` data no caller asked for.
fn is_status_json_shape(json_fields: &str) -> bool {
    if json_fields == "number,state" {
        return true;
    }
    if json_fields.split(',').any(|f| f == "state") {
        panic!("lane-fake: gh pr list --json {json_fields:?} mentions state but is not the exact number,state shape controller-restore uses");
    }
    false
}

/// `pr list --head <b> --state all --json number,state --jq '...'`:
/// `controller-restore`'s shape — the branch's most recent PR as
/// `<number> <STATE>` (`OPEN`/`MERGED`/`CLOSED`), from the first non-empty
/// line of `$GH_PR_STATUS/<branch-with-/-as-__>`; a missing file, an empty
/// file, or `GH_PR_STATUS` unset all mean no PR for that branch — the same
/// "nothing recorded, nothing to report" shape `gh_pr_list`'s own
/// `GH_PR_HEADS` uses above.
fn gh_pr_list_status(head: &str, jq: bool) -> ExitCode {
    let dir = env::var("GH_PR_STATUS").unwrap_or_default();
    let line = std::fs::read_to_string(Path::new(&dir).join(head.replace('/', "__")))
        .ok()
        .and_then(|body| body.lines().find(|l| !l.trim().is_empty()).map(str::to_string));
    let Some(line) = line else {
        if !jq {
            println!("[]");
        }
        return ExitCode::SUCCESS;
    };
    let (number, state) = parse_status_row(&line, head);
    if jq {
        println!("{number} {state}");
    } else {
        println!("[{{\"number\":{number},\"state\":\"{state}\"}}]");
    }
    ExitCode::SUCCESS
}

/// Parses one `$GH_PR_STATUS` fixture line as exactly `<number> <STATE>`.
/// Test-only code: panics rather than swallowing a malformed line — a
/// one-field line silently read as "no PR" (defect-classes class 1)
/// instead of failing the fixture that wrote it — and panics on a third
/// field too: a row like `152 OPEN extra` must fail the fixture that wrote
/// it, not silently drop the extra field.
fn parse_status_row(line: &str, head: &str) -> (String, String) {
    let mut fields = line.split_whitespace();
    let number = fields.next().unwrap_or_else(|| panic!("GH_PR_STATUS: {line:?} for {head:?} has no number field"));
    let state = fields.next().unwrap_or_else(|| panic!("GH_PR_STATUS: {line:?} for {head:?} has no state field"));
    if let Some(extra) = fields.next() {
        panic!("GH_PR_STATUS: {line:?} for {head:?} has a third field {extra:?} — expected exactly <number> <STATE>");
    }
    (number.to_string(), state.to_string())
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

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn is_status_json_shape_is_true_only_for_the_exact_field_list() {
        assert!(is_status_json_shape("number,state"));
        assert!(!is_status_json_shape("number,headRefOid"));
    }

    #[test]
    #[should_panic(expected = "mentions state but is not the exact number,state shape")]
    fn a_json_field_list_that_mentions_state_but_is_not_exactly_that_shape_panics() {
        is_status_json_shape("number,headRefOid,state");
    }

    #[test]
    fn parse_status_row_reads_exactly_two_fields() {
        assert_eq!(parse_status_row("152 OPEN", "b"), ("152".to_string(), "OPEN".to_string()));
    }

    #[test]
    #[should_panic(expected = "has a third field")]
    fn parse_status_row_panics_on_a_third_field() {
        parse_status_row("152 OPEN extra", "b");
    }

    #[test]
    #[should_panic(expected = "has no state field")]
    fn parse_status_row_panics_on_a_missing_state_field() {
        parse_status_row("152", "b");
    }
}

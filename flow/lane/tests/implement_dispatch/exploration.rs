//! A slice's brief and report: the spec run's exploration summary.

use super::*;

/// `gh issue view --json comments` for a spec: one row per comment, as
/// (author association, minimized, url, body).
fn comments_json(rows: &[(&str, bool, &str, &str)]) -> String {
    let rows: Vec<serde_json::Value> = rows
        .iter()
        .map(|(who, hidden, url, body)| serde_json::json!({"authorAssociation": who, "isMinimized": hidden, "url": url, "body": body}))
        .collect();
    serde_json::json!({ "comments": rows }).to_string()
}

fn summary_comment(sha: &str) -> String {
    format!("## Exploration summary\n\n<!-- exploration-summary {sha} -->\n<!-- agent-status -->")
}

/// Dispatches slice #395 of spec #500 with `extra` in the scenario.
fn dispatch_slice_of_500(extra: &[(&str, &str)]) -> (String, String) {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    push_integration_branch(&repo, "spec-500");
    let mut vars = vec![("GH_PARENT_395", "500")];
    vars.extend_from_slice(extra);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &with(&default_scenario(), &vars));
    assert!(out.status.success(), "{}", out_text(&out));
    (printed_prompt(&out), out_text(&out))
}

#[test]
fn a_slice_brief_links_the_specs_newest_exploration_summary_and_says_the_code_wins() {
    let old = summary_comment(&"a".repeat(40));
    let new = summary_comment(&"b".repeat(40));
    // Newer, but not the summary: a stranger's, a hidden one, and a quote of
    // the marker inside a line.
    let forged = summary_comment(&"c".repeat(40));
    // A whole marker ending its line, so only the line-start rule rejects it.
    let quoted = format!("see <!-- exploration-summary {} -->", "d".repeat(40));
    let unstamped = summary_comment("main");
    let short = summary_comment(&"e".repeat(12));
    let comments = comments_json(&[
        ("OWNER", false, "https://x/c/1", &old),
        ("OWNER", false, "https://x/c/2", &new),
        ("NONE", false, "https://x/c/3", &forged),
        ("OWNER", true, "https://x/c/4", &forged),
        ("OWNER", false, "https://x/c/5", &quoted),
        ("OWNER", false, "https://x/c/6", &unstamped),
        ("OWNER", false, "https://x/c/7", &short),
    ]);
    let (prompt, report) = dispatch_slice_of_500(&[("GH_COMMENTS_500", &comments)]);
    let want = format!("Exploration summary of spec #500, as of commit {}: https://x/c/2", "b".repeat(40));
    assert!(prompt.contains(&want), "{prompt}");
    assert!(prompt.contains("the code wins over the summary"), "{prompt}");
    assert!(report.contains("exploration summary: https://x/c/2"), "{report}");
}

#[test]
fn a_slice_of_a_spec_with_no_exploration_summary_says_so_and_links_none() {
    let (prompt, report) = dispatch_slice_of_500(&[]);
    assert!(!prompt.to_lowercase().contains("exploration"), "{prompt}");
    assert!(report.contains("exploration summary: none on #500"), "{report}");
}

#[test]
fn a_summary_that_cannot_be_read_is_reported_as_unread_never_as_none() {
    for (key, value) in [("GH_COMMENTS_FAIL_500", "1"), ("GH_COMMENTS_500", ""), ("GH_COMMENTS_500", "{}")] {
        let (prompt, report) = dispatch_slice_of_500(&[(key, value)]);
        assert!(!prompt.to_lowercase().contains("exploration"), "{prompt}");
        assert!(report.contains("exploration summary: not read from #500"), "{key}={value}: {report}");
        assert!(!report.contains("exploration summary: none"), "{key}={value}: {report}");
    }
}

#[test]
fn a_subagent_slice_prompt_and_report_carry_the_exploration_summary() {
    let comments = comments_json(&[("OWNER", false, "https://x/c/1", &summary_comment(&"a".repeat(40)))]);
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    push_integration_branch(&repo, "spec-500");
    seed_run_file(&f, None, "run-1");
    let scenario = with(&default_scenario(), &[("GH_PARENT_395", "500"), ("GH_COMMENTS_500", &comments)]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--subagent", "--run", "run-1", "395"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    let prompt = printed_prompt(&out);
    assert!(prompt.contains("Exploration summary of spec #500, as of commit"), "{prompt}");
    assert!(prompt.contains("https://x/c/1"), "{prompt}");
    assert!(out_text(&out).contains("exploration summary: https://x/c/1"), "{}", out_text(&out));
}

/// A spec run's dispatch of #395 where its spec has no integration branch.
fn dispatch_one_slice(extra: &[(&str, &str)]) -> (String, String) {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    seed_run_file(&f, None, "run-1");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--run", "run-1", "395"], &with(&default_scenario(), extra));
    assert!(out.status.success(), "{}", out_text(&out));
    (printed_prompt(&out), out_text(&out))
}

#[test]
fn a_one_slice_specs_worker_gets_the_exploration_summary_too() {
    let comments = comments_json(&[("OWNER", false, "https://x/c/1", &summary_comment(&"a".repeat(40)))]);
    let (prompt, report) = dispatch_one_slice(&[("GH_PARENT_395", "500"), ("GH_COMMENTS_500", &comments)]);
    assert!(prompt.contains("Exploration summary of spec #500, as of commit"), "{prompt}");
    assert!(report.contains("exploration summary: https://x/c/1"), "{report}");

    let (prompt, report) = dispatch_one_slice(&[("GH_PARENT_FAIL_395", "1")]);
    assert!(!prompt.contains("Exploration"), "{prompt}");
    assert!(report.contains("exploration summary: not read"), "{report}");

    // A ticket with no parent has no spec to summarize.
    let (_, report) = dispatch_one_slice(&[]);
    assert!(!report.contains("exploration summary"), "{report}");
}

#[test]
fn a_slice_is_heavy_even_when_it_carries_the_documentation_label() {
    // Light tier pushes to the default branch with no PR, the wrong shape
    // for a slice whatever its label says.
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    push_integration_branch(&repo, "spec-500");
    let scenario = with(&default_scenario(), &[("GH_PARENT_395", "500"), ("GH_LABELS", "documentation,ready-for-agent")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    let prompt = printed_prompt(&out);
    assert!(prompt.contains("/implement 395 --tier heavy "), "{prompt}");
    assert!(!prompt.contains("--tier light"), "{prompt}");
    assert!(out_text(&out).contains("heavy tier"), "{}", out_text(&out));
}

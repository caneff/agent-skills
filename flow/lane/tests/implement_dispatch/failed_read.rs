//! A failed read exits 75, an answer about the ticket exits 65.

use super::*;

fn with_fast_retry<'a>(base: &[(&'a str, &'a str)]) -> Vec<(&'a str, &'a str)> {
    with(base, &[("LANE_READ_RETRY_PAUSE_MS", "10")])
}

#[test]
fn a_body_read_that_fails_once_is_retried_and_the_dispatch_goes_ahead_2133() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with_fast_retry(&with(&default_scenario(), &[("GH_BODY_FLAKY_395", "2")]));
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    let reads = f.calls().lines().filter(|l| l.starts_with("gh issue view 395") && l.contains("--json body")).count();
    assert_eq!(reads, 3, "{}", f.calls());
}

#[test]
fn a_body_read_that_keeps_failing_refuses_with_its_reason_and_the_failed_read_exit_2133() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with_fast_retry(&with(&default_scenario(), &[("GH_BODY_FLAKY_395", "9")]));
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    let text = out_text(&out);
    assert_eq!(out.status.code(), Some(75), "{text}");
    assert!(text.contains("could not read #395's body to check its blockers: "), "{text}");
    assert!(text.contains("TLS handshake timeout"), "the refusal does not say why: {text}");
    assert!(text.contains("after 3 tries"), "{text}");
    assert!(!f.calls().contains("issue edit"), "{}", f.calls());
}

#[test]
fn an_answer_refusal_exits_65_not_the_failed_read_exit_3210() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", "in-progress")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert_eq!(out.status.code(), Some(65), "{}", out_text(&out));
}

#[test]
fn a_native_blocker_read_that_fails_exits_as_a_failed_read_2133() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_BLOCKED_BY_FAIL_395", "1")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "could not read #395's blockers"), "{}", out_text(&out));
    assert_eq!(out.status.code(), Some(75), "{}", out_text(&out));
}

#[test]
fn a_named_blocker_that_cannot_be_read_exits_as_a_failed_read_2133() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_BODY_395", "## Blocked by\n\n- #500\n"), ("GH_ISSUE_500", "")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "blocker #500, which could not be read"), "{}", out_text(&out));
    assert_eq!(out.status.code(), Some(75), "{}", out_text(&out));
}

#[test]
fn a_blocked_ticket_is_an_answer_and_exits_65_3210() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_BLOCKED_BY_395", "500")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "blocked by open #500"), "{}", out_text(&out));
    assert_eq!(out.status.code(), Some(65), "{}", out_text(&out));
}

// #2152: one shared cap on live implement sessions, spec runs and workers alike.

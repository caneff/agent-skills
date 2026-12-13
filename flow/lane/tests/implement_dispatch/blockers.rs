//! Open blockers and their waiver.

use super::*;

const BLOCKED_BODY: &str = "Do the thing.\n\n## Blocked by\n\n- #77\n";

fn seed_waiver(f: &Fixture, id: &str, waivers: &str) {
    let dir = f.home().join(".cache/spec-run");
    std::fs::create_dir_all(&dir).unwrap();
    std::fs::write(dir.join(format!("{id}.json")), format!(r#"{{"waivers":{waivers}}}"#)).unwrap();
}

fn blocked_dispatch(waivers: &str, run: bool) -> (Fixture, std::process::Output, std::path::PathBuf) {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    seed_waiver(&f, "run-w", waivers);
    let scenario = with(&default_scenario(), &[("GH_BODY_395", BLOCKED_BODY), ("GH_ISSUE_77", "OPEN\tenhancement\t")]);
    let mut args = vec!["--repo", repo.to_str().unwrap()];
    if run {
        args.extend(["--run", "run-w"]);
    }
    args.push("395");
    let out = f.dispatch(&args, &scenario);
    (f, out, repo)
}

#[test]
fn a_ticket_whose_blocked_by_section_names_an_open_issue_is_refused() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_BODY_395", BLOCKED_BODY), ("GH_ISSUE_77", "OPEN\tenhancement\t")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "#77"), "{}", out_text(&out));
    assert!(out_text(&out).contains("blocked"), "{}", out_text(&out));
}

#[test]
fn a_blocked_by_section_naming_only_closed_issues_dispatches() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_BODY_395", BLOCKED_BODY), ("GH_ISSUE_77", "CLOSED\tenhancement\t")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
}

#[test]
fn a_blocker_that_is_another_ticket_of_the_clump_is_not_a_refusal() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_BODY_396", "x\n\n## Blocked by\n\n- #395\n"), ("GH_BLOCKED_BY_396", "395")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--clump", "395", "396"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
}

#[test]
fn an_open_native_blocker_is_refused() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_BLOCKED_BY_395", "88")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "#88"), "{}", out_text(&out));
}

#[test]
fn a_native_blocker_read_that_fails_is_a_refusal_not_no_blockers() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_BLOCKED_BY_FAIL_395", "1")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "blockers"), "{}", out_text(&out));
}

#[test]
fn a_blocker_that_cannot_be_read_is_a_refusal() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    // No GH_ISSUE_77 row and the default trio would answer it: an empty row is the fake's "no issue".
    let scenario = with(&default_scenario(), &[("GH_BODY_395", BLOCKED_BODY), ("GH_ISSUE_77", "")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "#77"), "{}", out_text(&out));
}

#[test]
fn a_brief_that_never_reached_the_pane_fails_the_dispatch_without_release_commands() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("HERDR_READ_EMPTY", "1"), ("LANE_BRIEF_POLL_MS", "5")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    let text = out_text(&out);
    assert!(!out.status.success(), "{text}");
    assert!(text.contains("did not arrive"), "{text}");
    // The agent is already working: a release line would unclaim a live worker.
    assert!(!text.contains("release the ticket"), "{text}");
    assert!(text.contains("may be running"), "{text}");
    assert_eq!(f.calls().lines().filter(|l| l.starts_with("herdr agent read")).count(), 5, "{}", f.calls());
}

#[test]
fn a_pane_read_that_fails_is_reported_as_unread_not_as_a_brief_that_did_not_arrive() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    // The fake prints the brief on a failing read too: only the exit status says it failed.
    let scenario = with(&default_scenario(), &[("HERDR_READ_FAIL", "1"), ("LANE_BRIEF_POLL_MS", "5")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    let text = out_text(&out);
    assert!(!out.status.success(), "{text}");
    assert!(text.contains("could not read"), "{text}");
    assert!(!text.contains("did not arrive"), "{text}");
    assert!(!text.contains("release the ticket"), "{text}");
}

#[test]
fn a_confirmed_brief_reports_the_dispatch() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(f.calls().lines().any(|l| l.starts_with("herdr agent read")), "{}", f.calls());
}

#[test]
fn an_open_blocker_waiver_in_the_run_file_dispatches_past_the_blocker() {
    let (f, out, _) = blocked_dispatch(r#"[{"ticket":395,"hold":"open-blocker","reason":"build on the stub"}]"#, true);
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(out_text(&out).contains("waived: #395 dispatched past open #77 (build on the stub)"), "{}", out_text(&out));
    assert!(prompt_line(&f).contains("#395 is dispatched ahead of open #77 by ruling: build on the stub."), "{}", prompt_line(&f));
}

#[test]
fn a_waiver_for_another_ticket_hold_or_no_run_leaves_the_blocker_refusal() {
    for (waivers, run) in [
        (r#"[{"ticket":396,"hold":"open-blocker","reason":"x"}]"#, true),
        (r#"[{"ticket":395,"hold":"shared-file","reason":"x"}]"#, true),
        (r#"[{"ticket":395,"hold":"open-blocker","reason":"x"}]"#, false),
        ("[]", true),
    ] {
        let (f, out, repo) = blocked_dispatch(waivers, run);
        assert!(refused(&out, &f.calls(), &repo, "395", "blocked by open #77"), "{waivers} {run}: {}", out_text(&out));
    }
}

#[test]
fn a_waiver_list_that_cannot_be_read_is_a_refusal_that_says_so() {
    for waivers in [
        r#"{"ticket":395}"#,
        r#"[{"ticket":"395","hold":"open-blocker","reason":"x"}]"#,
        r#"[{"ticket":395,"hold":"open-blocker","reason":"a\nb"}]"#,
    ] {
        let (f, out, repo) = blocked_dispatch(waivers, true);
        assert!(refused(&out, &f.calls(), &repo, "395", "waivers"), "{waivers}: {}", out_text(&out));
    }
}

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
fn an_open_blocker_waiver_in_the_run_file_dispatches_past_the_blocker() {
    let (_f, out, _) = blocked_dispatch(r#"[{"ticket":395,"hold":"open-blocker","reason":"build on the stub"}]"#, true);
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(out_text(&out).contains("waived: #395 dispatched past open #77 (build on the stub)"), "{}", out_text(&out));
    assert!(printed_prompt(&out).contains("#395 is dispatched ahead of open #77 by ruling: build on the stub."), "{}", out_text(&out));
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

fn body_dispatch(body: &str) -> (Fixture, std::process::Output, std::path::PathBuf) {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_BODY_395", body), ("GH_ISSUE_77", "OPEN\tenhancement\t")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    (f, out, repo)
}

#[test]
fn a_tbd_blocked_by_section_is_refused_as_unresolved_not_none() {
    let (f, out, repo) = body_dispatch("x\n\n## Blocked by\n\nTBD\n");
    assert!(refused(&out, &f.calls(), &repo, "395", "unresolved"), "{}", out_text(&out));
}

#[test]
fn a_cross_repo_blocked_by_ref_is_refused_as_unresolved() {
    let (f, out, repo) = body_dispatch("x\n\n## Blocked by\n\n- other/repo#77\n");
    assert!(refused(&out, &f.calls(), &repo, "395", "unresolved"), "{}", out_text(&out));
}

/// `implement-spec/foreign_blocker_cases.json`, the table `frontier.py`'s
/// `frontier_foreign_test.py` runs too: one rule, two readers.
#[test]
fn a_cross_repo_ref_is_answered_by_its_native_edge() {
    let table: serde_json::Value =
        serde_json::from_str(include_str!(concat!(env!("CARGO_MANIFEST_DIR"), "/../../implement-spec/foreign_blocker_cases.json"))).unwrap();
    for case in table.as_array().unwrap() {
        let name = case["name"].as_str().unwrap();
        let f = Fixture::new();
        f.reset_home(true);
        let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
        let body = format!("x\n\n## Blocked by\n\n{}\n", case["body"].as_str().unwrap().replace("{repo}", "caneff/sudokumaker-custom-constraints"));
        let edges: Vec<String> = case["edges"].as_object().unwrap().iter().map(|(b, s)| format!("{b}:{}", s.as_str().unwrap())).collect();
        let edges = edges.join(" ");
        let local = format!("{}\tenhancement\t", case["local"].as_str().unwrap_or("").to_uppercase());
        let scenario = with(&default_scenario(), &[("GH_BODY_395", &body), ("GH_BLOCKED_BY_395", &edges), ("GH_ISSUE_77", &local)]);
        let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
        let text = out_text(&out);
        match case["want"].as_str().unwrap() {
            "unblocked" => assert!(out.status.success(), "{name}: {text}"),
            "blocked" => assert!(refused(&out, &f.calls(), &repo, "395", "blocked by open"), "{name}: {text}"),
            "unresolved" => assert!(refused(&out, &f.calls(), &repo, "395", "unresolved"), "{name}: {text}"),
            want => panic!("{name}: no such answer {want}"),
        }
    }
}

#[test]
fn a_native_blocker_row_that_cannot_be_read_is_a_refusal() {
    // No state GitHub has, no `owner/repo`, no number.
    for row in ["other/repo#7:unheard", "88:unheard", "elsewhere#7", "other/repo#null"] {
        let f = Fixture::new();
        f.reset_home(true);
        let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
        let scenario = with(&default_scenario(), &[("GH_BLOCKED_BY_395", row)]);
        let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
        assert!(refused(&out, &f.calls(), &repo, "395", "blockers"), "{row}: {}", out_text(&out));
    }
}

#[test]
fn a_closed_native_blocker_whose_repo_cannot_be_read_is_met() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_BLOCKED_BY_395", "elsewhere#7:closed")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
}

#[test]
fn a_none_blocked_by_section_dispatches() {
    let (_f, out, _repo) = body_dispatch("x\n\n## Blocked by\n\n- None, can start immediately.\n");
    assert!(out.status.success(), "{}", out_text(&out));
}

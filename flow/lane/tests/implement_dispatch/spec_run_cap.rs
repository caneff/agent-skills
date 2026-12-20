//! The live spec-run cap.

use super::*;

#[test]
fn a_spec_dispatch_past_the_live_spec_run_cap_is_refused() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    f.set_agents(&spec_agents(8));
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395"], &spec_scenario());
    assert!(refused(&out, &f.calls(), &repo, "395", "spec runs"), "{}", out_text(&out));
    assert_eq!(out.status.code(), Some(69), "{}", out_text(&out));
}

#[test]
fn a_spec_dispatch_under_the_cap_goes_through() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    f.set_agents(&spec_agents(7));
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395"], &spec_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
}

#[test]
fn a_done_spec_run_does_not_count_against_the_cap() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let rows: Vec<String> = (0..8).map(|i| format!(r#"{{"name":"repo-spec-{}","agent_status":"done"}}"#, 900 + i)).collect();
    f.set_agents(&format!("[{}]", rows.join(",")));
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395"], &spec_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
}

#[test]
fn an_idle_spec_run_counts_against_the_cap() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let rows: Vec<String> = (0..8).map(|i| format!(r#"{{"name":"repo-spec-{}","agent_status":"idle"}}"#, 900 + i)).collect();
    f.set_agents(&format!("[{}]", rows.join(",")));
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395"], &spec_scenario());
    assert!(refused(&out, &f.calls(), &repo, "395", "spec runs"), "{}", out_text(&out));
}

#[test]
fn a_plain_dispatch_ignores_the_spec_run_cap() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    f.set_agents(&spec_agents(20));
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
}

#[test]
fn an_agent_listing_that_fails_refuses_a_spec_dispatch() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&spec_scenario(), &[("HERDR_LIST_FAIL", "1")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--controller", "skills-ctl", "--spec", "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "agent list"), "{}", out_text(&out));
}

// C8: a ticket whose body cannot be read cannot say what blocks it.
#[test]
fn a_non_documentation_ticket_whose_body_cannot_be_read_is_refused() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_BODY_FAIL_395", "1")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "body to check its blockers"), "{}", out_text(&out));
}

// The blocked-by grammar is body_grammar.py's: each form it reads is a blocker here too.
#[test]
fn an_inline_blocked_by_line_names_a_blocker() {
    for body in ["Blocked by: #77\n\nDo it.\n", "**Blocked by:** #77\n\nDo it.\n"] {
        let f = Fixture::new();
        f.reset_home(true);
        let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
        let scenario = with(&default_scenario(), &[("GH_BODY_395", body), ("GH_ISSUE_77", "OPEN\tenhancement\t")]);
        let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
        assert!(refused(&out, &f.calls(), &repo, "395", "#77"), "{body:?}: {}", out_text(&out));
    }
}

#[test]
fn a_fenced_or_quoted_blocked_by_is_not_a_declaration() {
    for body in ["```\n## Blocked by\n\n- #77\n```\n", "> ## Blocked by\n> - #77\n", "    ## Blocked by\n    - #77\n"] {
        let f = Fixture::new();
        f.reset_home(true);
        let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
        let scenario = with(&default_scenario(), &[("GH_BODY_395", body), ("GH_ISSUE_77", "OPEN\tenhancement\t")]);
        let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
        assert!(out.status.success(), "{body:?}: {}", out_text(&out));
    }
}

#[test]
fn a_hash_line_inside_a_fence_does_not_end_the_blocked_by_section() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let body = "## Blocked by\n\n```\n# a comment\n```\n\n- #77\n";
    let scenario = with(&default_scenario(), &[("GH_BODY_395", body), ("GH_ISSUE_77", "OPEN\tenhancement\t")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "#77"), "{}", out_text(&out));
}

#[test]
fn a_ticket_declaring_its_blockers_twice_is_refused() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let body = "Blocked by: #77\n\n## Blocked by\n\n- None\n";
    let scenario = with(&default_scenario(), &[("GH_BODY_395", body), ("GH_ISSUE_77", "CLOSED\tenhancement\t")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "more than once"), "{}", out_text(&out));
}

#[test]
fn an_open_blocker_in_another_repo_is_refused_by_its_full_name() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_BLOCKED_BY_395", "caneff/elsewhere#395")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "caneff/elsewhere#395"), "{}", out_text(&out));
}

#[test]
fn the_native_blocker_read_pages_through_every_page() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    let api = f.calls().lines().find(|l| l.starts_with("gh api")).unwrap_or_default().to_string();
    assert!(api.contains("--paginate"), "{api}");
}

// C2: a blocker that landed on the slice's integration branch is met though its issue stays open.
#[test]
fn a_slice_whose_blocker_landed_on_its_integration_branch_dispatches() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    push_integration_branch(&repo, "spec-500");
    let scenario = with(
        &default_scenario(),
        &[
            ("GH_PARENT_396", "500"),
            ("GH_BODY_396", "## Blocked by\n\n- #395\n"),
            ("GH_ISSUE_395", "OPEN\tenhancement\t"),
            ("GH_BLOCKED_BY_396", "395"),
            ("GH_MERGED_BODIES", "What changed\n\nCloses #395\n"),
        ],
    );
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "396"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
}

#[test]
fn a_slice_whose_blocker_has_not_landed_is_refused() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    push_integration_branch(&repo, "spec-500");
    let scenario = with(
        &default_scenario(),
        &[
            ("GH_PARENT_396", "500"),
            ("GH_BODY_396", "## Blocked by\n\n- #395\n"),
            ("GH_ISSUE_395", "OPEN\tenhancement\t"),
            ("GH_MERGED_BODIES", "Closes #12\n"),
        ],
    );
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "396"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "396", "#395"), "{}", out_text(&out));
}

#[test]
fn a_landed_list_that_cannot_be_read_refuses_a_slice() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    push_integration_branch(&repo, "spec-500");
    let scenario = with(&default_scenario(), &[("GH_PARENT_396", "500"), ("GH_MERGED_FAIL", "1")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "396"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "396", "landed"), "{}", out_text(&out));
    assert_eq!(out.status.code(), Some(75), "{}", out_text(&out));
}

#[test]
fn a_landed_blocker_is_read_from_a_closing_line_with_text_after_the_number_3035() {
    for body in [
        "Closes #395. Slice of #500.\n",
        "Fixes #395\n",
        "resolved: #395 (see #12)\n",
        "Closes #12, closes #395.\n",
        "Closes #12, #13 and #395\n",
    ] {
        let f = Fixture::new();
        f.reset_home(true);
        let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
        push_integration_branch(&repo, "spec-500");
        let scenario = with(
            &default_scenario(),
            &[
                ("GH_PARENT_396", "500"),
                ("GH_BODY_396", "## Blocked by\n\n- #395\n"),
                ("GH_ISSUE_395", "OPEN\tenhancement\t"),
                ("GH_MERGED_BODIES", body),
            ],
        );
        let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "396"], &scenario);
        assert!(out.status.success(), "{body:?}: {}", out_text(&out));
    }
}

#[test]
fn a_number_that_no_closing_keyword_names_does_not_land_a_blocker_3035() {
    for body in ["Closes #12. Slice of #395.\n", "Closes #395abc\n", "This closes #395\n", "Closes #12, then #395\n"] {
        let f = Fixture::new();
        f.reset_home(true);
        let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
        push_integration_branch(&repo, "spec-500");
        let scenario = with(
            &default_scenario(),
            &[
                ("GH_PARENT_396", "500"),
                ("GH_BODY_396", "## Blocked by\n\n- #395\n"),
                ("GH_ISSUE_395", "OPEN\tenhancement\t"),
                ("GH_MERGED_BODIES", body),
            ],
        );
        let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "396"], &scenario);
        assert!(refused(&out, &f.calls(), &repo, "396", "#395"), "{body:?}: {}", out_text(&out));
    }
}

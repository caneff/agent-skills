//! A spec with a `needs-info` slice.

use super::*;

/// One page of `issues/<n>/sub_issues`, as `gh api --paginate --slurp` prints it.
fn sub_issues(rows: &[(u32, &str, &str)]) -> String {
    let rows: Vec<String> = rows
        .iter()
        .map(|(n, state, label)| format!("{{\"number\":{n},\"state\":\"{state}\",\"labels\":[{{\"name\":\"{label}\"}}]}}"))
        .collect();
    format!("[[{}]]", rows.join(","))
}

/// One page of the open needs-info listing, as `gh api --paginate --slurp` prints it.
fn needs_info_list(rows: &[(u32, &str)]) -> String {
    let rows: Vec<String> = rows.iter().map(|(n, body)| format!("{{\"number\":{n},\"body\":{}}}", serde_json::to_string(body).unwrap())).collect();
    format!("[[{}]]", rows.join(","))
}

#[test]
fn spec_mode_refuses_a_spec_with_an_open_needs_info_slice_naming_it_2333() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let rows = sub_issues(&[(396, "open", "ready-for-agent"), (397, "open", "needs-info"), (398, "open", "needs-info")]);
    let scenario = with(&default_scenario(), &[("GH_LABELS", SPEC), ("GH_SUBISSUES_395", "3"), ("GH_SUBISSUE_LIST_395", &rows)]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "#395 has open slices labelled needs-info: #397, #398"), "{}", out_text(&out));
}

#[test]
fn spec_mode_refuses_a_spec_whose_one_open_slice_is_needs_info_2333() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let rows = sub_issues(&[(397, "open", "needs-info")]);
    let scenario = with(&default_scenario(), &[("GH_LABELS", SPEC), ("GH_SUBISSUES_395", "1"), ("GH_SUBISSUE_LIST_395", &rows)]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "#395 has open slices labelled needs-info: #397"), "{}", out_text(&out));
}

#[test]
fn resume_does_not_check_for_a_needs_info_slice_2333() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    keep_spec_workspace(&repo);
    let rows = sub_issues(&[(397, "open", "needs-info")]);
    let scenario = with(&default_scenario(), &[("GH_LABELS", "spec,in-progress"), ("GH_SUBISSUE_LIST_395", &rows)]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395", "--resume"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
}

#[test]
fn spec_mode_dispatches_when_no_open_slice_is_needs_info_2333() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    // A closed slice keeps its old label and holds nothing.
    let rows = sub_issues(&[(396, "open", "ready-for-agent"), (397, "closed", "needs-info")]);
    let scenario = with(&default_scenario(), &[("GH_LABELS", SPEC), ("GH_SUBISSUES_395", "2"), ("GH_SUBISSUE_LIST_395", &rows)]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(f.calls().contains("issues/395/sub_issues"), "the slices were never read: {}", f.calls());
}

#[test]
fn spec_mode_refuses_when_its_slices_labels_cannot_be_read_2333() {
    for (key, value) in [("GH_SUBISSUE_LIST_FAIL_395", "1"), ("GH_SUBISSUE_LIST_395", ""), ("GH_SUBISSUE_LIST_395", "[[{\"number\":396},{\"number\":397}]]"), ("GH_SUBISSUE_LIST_395", "[[]]")] {
        let f = Fixture::new();
        f.reset_home(true);
        let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
        let scenario = with(&default_scenario(), &[("GH_LABELS", SPEC), ("GH_SUBISSUES_395", "2"), (key, value)]);
        let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395"], &scenario);
        assert!(refused(&out, &f.calls(), &repo, "395", "cannot read the slices' labels of #395"), "{key}={value}: {}", out_text(&out));
        assert_eq!(out.status.code(), Some(75), "{key}={value}: a failed read must exit as one: {}", out_text(&out));
    }
}

#[test]
fn spec_mode_refuses_a_needs_info_slice_tied_only_by_its_body_line_2335() {
    for body in [
        "Part of #395\n",
        "## Parent\n\n#395\n",
        "Part of [Spec: x](https://github.com/caneff/sudokumaker-custom-constraints/issues/395).\n",
        "## Parent\n\n- https://github.com/Caneff/SudokuMaker-Custom-Constraints/issues/395\n",
    ] {
        let f = Fixture::new();
        f.reset_home(true);
        let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
        let rows = needs_info_list(&[(397, body)]);
        let scenario = with(&default_scenario(), &[("GH_LABELS", SPEC), ("GH_NEEDS_INFO_LIST", &rows)]);
        let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395"], &scenario);
        assert!(refused(&out, &f.calls(), &repo, "395", "#395 has open slices labelled needs-info: #397"), "{body:?}: {}", out_text(&out));
    }
}

#[test]
fn spec_mode_names_linked_and_body_only_needs_info_slices_once_each_2335() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let linked = sub_issues(&[(398, "open", "needs-info")]);
    let listed = needs_info_list(&[(398, "Part of #395"), (397, "Part of #395")]);
    let scenario = with(&default_scenario(), &[("GH_LABELS", SPEC), ("GH_SUBISSUE_LIST_395", &linked), ("GH_NEEDS_INFO_LIST", &listed)]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "#395 has open slices labelled needs-info: #397, #398\n"), "{}", out_text(&out));
}

#[test]
fn spec_mode_dispatches_past_needs_info_issues_that_are_not_its_slices_2335() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let others = needs_info_list(&[
        (397, "Part of #500"),
        (398, "Part of #3950"),
        (399, "```\nPart of #395\n```\n"),
        (400, "## Parent\n\nhttps://github.com/caneff/other/issues/395\n"),
        (401, "## Parent\n\nsee other/repo#395\n"),
        (402, "see #395\n"),
        (405, "Part of #395abc\n"),
        (406, "Part of#395\n"),
        (407, "## Parent\n\n[#395](https://example.com/x)\n"),
        (408, "> Part of #395\n"),
        // The sub-issue link outranks the body line, as frontier.py reads it.
        (403, "Part of #395"),
    ]);
    let mut pages: Vec<Vec<serde_json::Value>> = serde_json::from_str(&others).unwrap();
    pages[0].push(serde_json::json!({"number": 404, "body": "Part of #395", "pull_request": {}}));
    let listed = serde_json::to_string(&pages).unwrap();
    let scenario = with(&default_scenario(), &[("GH_LABELS", SPEC), ("GH_NEEDS_INFO_LIST", &listed), ("GH_PARENT_403", "500")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395"], &scenario);
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(f.calls().contains("labels=needs-info"), "the listing was never read: {}", f.calls());
}

#[test]
fn spec_mode_refuses_when_the_needs_info_listing_cannot_be_read_2335() {
    let matching = needs_info_list(&[(397, "Part of #395")]);
    for extra in [
        vec![("GH_NEEDS_INFO_LIST_FAIL", "1")],
        vec![("GH_NEEDS_INFO_LIST", "")],
        vec![("GH_NEEDS_INFO_LIST", "[]")],
        vec![("GH_NEEDS_INFO_LIST", "[[{\"body\":\"Part of #395\"}]]")],
        vec![("GH_NEEDS_INFO_LIST", "[[{\"number\":397}]]")],
        vec![("GH_NEEDS_INFO_LIST", matching.as_str()), ("GH_PARENT_FAIL_397", "1")],
    ] {
        let f = Fixture::new();
        f.reset_home(true);
        let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
        let scenario = with(&with(&default_scenario(), &[("GH_LABELS", SPEC)]), &extra);
        let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395"], &scenario);
        assert!(refused(&out, &f.calls(), &repo, "395", "cannot read the slices' labels of #395"), "{extra:?}: {}", out_text(&out));
        assert_eq!(out.status.code(), Some(75), "{extra:?}: {}", out_text(&out));
    }
}

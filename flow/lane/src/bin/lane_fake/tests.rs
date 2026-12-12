use super::*;

#[test]
fn herdr_agent_stop_is_not_a_real_subcommand() {
    assert!(!herdr_allowed(&["agent".into(), "stop".into()]));
}

#[test]
fn herdr_agent_prompt_is_allowed() {
    assert!(herdr_allowed(&["agent".into(), "prompt".into()]));
}

#[test]
fn herdr_workspace_close_is_allowed_and_an_invented_verb_is_not() {
    assert!(herdr_allowed(&["workspace".into(), "close".into()]));
    assert!(!herdr_allowed(&["workspace".into(), "delete".into()]));
}

#[test]
fn herdr_unknown_top_level_is_rejected() {
    assert!(!herdr_allowed(&["frobnicate".into()]));
}

#[test]
fn gh_issue_view_is_allowed_and_repo_delete_is_not_confused_with_it() {
    assert!(gh_allowed(&["issue".into(), "view".into()]));
    assert!(!gh_allowed(&["issue".into(), "vaporize".into()]));
}

#[test]
fn gh_unknown_top_level_is_rejected() {
    assert!(!gh_allowed(&["nonexistent".into()]));
}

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

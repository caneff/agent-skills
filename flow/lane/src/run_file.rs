//! A spec run's file, read once and typed: the one reader behind
//! `implement-dispatch`'s worker cap and `merge-cleanup`'s removal guard.
//! It fails closed where `implement-spec/run_schema.py`'s `validate_run`
//! does: a `landed` or `closed` that is neither a string nor null, or an
//! unknown `kind`, is an `Err`, never read as a benign value.

use serde_json::Value;
use std::path::Path;

/// One clump of a run, as the Rust commands need it.
#[derive(Debug, Clone, PartialEq)]
pub struct Clump {
    /// The lowest ticket number of the clump.
    pub lowest: u64,
    pub agent: String,
    pub workspace: String,
    /// `kind` is `subagent`; a clump with no `kind` (a run file older than the
    /// field) is a subagent when its workspace is `agent-<agent>`.
    pub subagent: bool,
    /// Landed or closed.
    pub settled: bool,
    pub pr_up: bool,
    /// The raw `subagent_branch` (string or null), unvalidated.
    pub subagent_branch: Option<String>,
}

#[derive(Debug, Clone, PartialEq)]
pub struct Run {
    pub run_id: String,
    /// The `repo` field's value when it is a string, else empty.
    pub repo: String,
    pub clumps: Vec<Clump>,
}

/// A string or null field: `Some` for a string, `None` for null or absent;
/// anything else is an `Err`.
fn string_or_null(c: &Value, key: &str) -> Result<Option<String>, String> {
    match c.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(s)) => Ok(Some(s.clone())),
        Some(other) => Err(format!("`{key}` is neither a string nor null: {other}")),
    }
}

fn clump(c: &Value) -> Result<Clump, String> {
    let not_clump = || format!("not a clump: {c}");
    let lowest = c["tickets"]
        .as_array()
        .and_then(|t| t.iter().map(Value::as_u64).collect::<Option<Vec<u64>>>())
        .and_then(|v| v.into_iter().min())
        .ok_or_else(not_clump)?;
    let (Some(agent), Some(workspace)) = (c["agent"].as_str(), c["workspace"].as_str()) else {
        return Err(not_clump());
    };
    let settled = string_or_null(c, "landed")?.is_some() | string_or_null(c, "closed")?.is_some();
    let subagent = match c.get("kind") {
        None | Some(Value::Null) => Path::new(workspace).file_name().and_then(|f| f.to_str()) == Some(&format!("agent-{agent}")),
        Some(Value::String(k)) if k == "subagent" => true,
        Some(Value::String(k)) if k == "pane" => false,
        Some(other) => return Err(format!("a clump of no known kind: {other}")),
    };
    Ok(Clump {
        lowest,
        agent: agent.to_string(),
        workspace: workspace.to_string(),
        subagent,
        settled,
        pr_up: c["pr_up"].as_u64().is_some_and(|n| n > 0),
        subagent_branch: string_or_null(c, "subagent_branch").map_err(|_| format!("invalid `subagent_branch` in clump: {}", c["subagent_branch"]))?,
    })
}

/// Reads `text` as a run file. `Ok(None)` is other JSON (an object with no
/// `run_id`, such as a candidates list), no run file. Anything that claims to
/// be a run and cannot be read as one is an `Err` naming why.
pub fn parse(text: &str) -> Result<Option<Run>, String> {
    let run: Value = serde_json::from_str(text).map_err(|e| e.to_string())?;
    let Some(id) = run.get("run_id") else { return Ok(None) };
    let run_id = id.as_str().ok_or_else(|| format!("`run_id` is not a string: {id}"))?.to_string();
    let clumps = run["clumps"].as_array().ok_or("`clumps` is not a list")?;
    Ok(Some(Run {
        run_id,
        repo: run["repo"].as_str().unwrap_or("").to_string(),
        clumps: clumps.iter().map(clump).collect::<Result<_, _>>()?,
    }))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn run(clump: &str) -> String {
        format!(r#"{{"run_id":"r","repo":"/x/y","clumps":[{clump}]}}"#)
    }
    const BASE: &str = r#""tickets":[5,3],"agent":"a1","workspace":"/w/agent-a1""#;

    #[test]
    fn reads_a_clump_and_derives_a_missing_kind_from_the_workspace() {
        let r = parse(&run(&format!("{{{BASE},\"landed\":null}}"))).unwrap().unwrap();
        assert_eq!((r.clumps[0].lowest, r.clumps[0].subagent, r.clumps[0].settled), (3, true, false));
        let other = run(r#"{"tickets":[3],"agent":"a1","workspace":"/w/other","landed":null}"#);
        assert!(!parse(&other).unwrap().unwrap().clumps[0].subagent);
    }

    #[test]
    fn other_json_is_no_run() {
        assert_eq!(parse(r#"{"candidates":[]}"#), Ok(None));
    }

    #[test]
    fn landed_false_is_refused() {
        let err = parse(&run(&format!("{{{BASE},\"landed\":false}}"))).unwrap_err();
        assert!(err.contains("`landed` is neither a string nor null"), "{err}");
    }

    #[test]
    fn closed_of_the_wrong_type_is_refused() {
        let err = parse(&run(&format!("{{{BASE},\"closed\":0}}"))).unwrap_err();
        assert!(err.contains("`closed` is neither a string nor null"), "{err}");
    }

    #[test]
    fn a_misspelled_kind_is_refused() {
        let err = parse(&run(&format!("{{{BASE},\"landed\":null,\"kind\":\"Subagent\"}}"))).unwrap_err();
        assert!(err.contains("no known kind"), "{err}");
    }

    #[test]
    fn a_settled_clump_is_settled() {
        let r = parse(&run(&format!("{{{BASE},\"landed\":\"abc\"}}"))).unwrap().unwrap();
        assert!(r.clumps[0].settled);
    }
}

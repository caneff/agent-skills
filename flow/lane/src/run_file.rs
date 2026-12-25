//! A spec run's file, read once and typed: the one reader behind
//! `implement-dispatch`'s worker cap and `merge-cleanup`'s removal guard.
//! It fails closed where `implement-spec/run_schema.py`'s `validate_run`
//! does: a `landed` or `closed` that is neither a non-blank string nor null, or an
//! unknown `kind`, is an `Err`, never read as a benign value.

use serde_json::Value;
use std::env;
use std::path::{Path, PathBuf};

/// Where `implement-spec/runfile.py` keeps its run files: `$SPEC_RUN_CACHE_DIR`
/// when set and non-empty, with a leading `~` expanded to `home`, else
/// `<home>/.cache/spec-run`.
pub fn run_dir(home: &str) -> PathBuf {
    match env::var("SPEC_RUN_CACHE_DIR") {
        Ok(d) if d == "~" => PathBuf::from(home),
        Ok(d) if d.starts_with("~/") => PathBuf::from(format!("{home}{}", &d[1..])),
        Ok(d) if !d.is_empty() => PathBuf::from(d),
        _ => PathBuf::from(format!("{home}/.cache/spec-run")),
    }
}

/// One clump of a run, as the Rust commands need it.
#[derive(Debug, Clone, PartialEq)]
pub struct Clump {
    /// The lowest ticket number of the clump.
    pub lowest: u64,
    pub workspace: String,
    /// `kind` is `subagent`; a clump with no `kind` (a run file older than the
    /// field) is a subagent when its workspace is `agent-<agent>`.
    pub subagent: bool,
    /// Landed or closed.
    pub settled: bool,
    pub pr_up: bool,
    /// The `subagent_branch`, `subagent-<name>` when set.
    pub subagent_branch: Option<String>,
}

#[derive(Debug, Clone, PartialEq)]
pub struct Run {
    pub run_id: String,
    /// The `repo` field's value; empty when null or absent.
    pub repo: String,
    pub clumps: Vec<Clump>,
}

/// A string or null field: `Some` for a non-blank string, `None` for null or
/// absent; anything else, a blank string included, is an `Err`.
fn string_or_null(c: &Value, key: &str) -> Result<Option<String>, String> {
    match c.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(s)) if !s.trim().is_empty() => Ok(Some(s.clone())),
        Some(other) => Err(format!("`{key}` is neither a non-blank string nor null: {other}")),
    }
}

fn clump(c: &Value) -> Result<Clump, String> {
    let lowest = c["tickets"]
        .as_array()
        .and_then(|t| t.iter().map(Value::as_u64).collect::<Option<Vec<u64>>>())
        .and_then(|v| v.into_iter().min())
        .ok_or_else(|| format!("not a clump: `tickets` is not a list of numbers: {c}"))?;
    let field = |key: &str| c[key].as_str().ok_or_else(|| format!("not a clump: `{key}` is not a string: {c}"));
    let (agent, workspace) = (field("agent")?, field("workspace")?);
    // Both fields are read, not short-circuited: `|` makes a bad `closed` on a
    // landed clump an `Err` too.
    let settled = string_or_null(c, "landed")?.is_some() | string_or_null(c, "closed")?.is_some();
    let subagent = match c.get("kind") {
        None | Some(Value::Null) => Path::new(workspace).file_name().and_then(|f| f.to_str()) == Some(&format!("agent-{agent}")),
        Some(Value::String(k)) if k == "subagent" => true,
        Some(Value::String(k)) if k == "pane" => false,
        Some(other) => return Err(format!("a clump of no known kind: {other}")),
    };
    Ok(Clump {
        lowest,
        workspace: workspace.to_string(),
        subagent,
        settled,
        pr_up: c["pr_up"].as_u64().is_some_and(|n| n > 0),
        subagent_branch: match string_or_null(c, "subagent_branch") {
            Ok(Some(b)) if !valid_subagent_branch(&b) => return Err(format!("invalid `subagent_branch` in clump: {b:?}")),
            Ok(b) => b,
            Err(_) => return Err(format!("invalid `subagent_branch` in clump: {}", c["subagent_branch"])),
        },
    })
}

fn valid_subagent_branch(s: &str) -> bool {
    let Some(rest) = s.strip_prefix("subagent-") else { return false };
    !rest.is_empty() && !rest.chars().any(|c| c.is_whitespace() || c.is_control())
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
        run_id: run_id.clone(),
        repo: string_or_null(&run, "repo").map_err(|e| format!("run {run_id}: {e}"))?.unwrap_or_default(),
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
        assert!(err.contains("`landed` is neither a non-blank string nor null"), "{err}");
    }

    #[test]
    fn closed_of_the_wrong_type_is_refused() {
        let err = parse(&run(&format!("{{{BASE},\"closed\":0}}"))).unwrap_err();
        assert!(err.contains("`closed` is neither a non-blank string nor null"), "{err}");
    }

    #[test]
    fn a_misspelled_kind_is_refused() {
        let err = parse(&run(&format!("{{{BASE},\"landed\":null,\"kind\":\"Subagent\"}}"))).unwrap_err();
        assert!(err.contains("no known kind"), "{err}");
    }

    #[test]
    fn a_blank_landed_or_a_non_string_repo_is_refused() {
        assert!(parse(&run(&format!("{{{BASE},\"landed\":\"\"}}"))).is_err());
        assert!(parse(r#"{"run_id":"r","repo":7,"clumps":[]}"#).is_err());
    }

    #[test]
    fn a_settled_clump_is_settled() {
        let r = parse(&run(&format!("{{{BASE},\"landed\":\"abc\"}}"))).unwrap().unwrap();
        assert!(r.clumps[0].settled);
    }
}

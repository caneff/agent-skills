//! The spec run's exploration summary (`implement-spec/SKILL.md` § The
//! exploration pass), as a slice's dispatch reads it off the spec issue.

use crate::runner::stdout_bounded;
use serde_json::Value;
use std::time::Duration;

/// The dispatch report's line and the brief's note for `spec`, the spec whose
/// summary applies (`Err`: it could not be told). The summary is an aid, so a
/// failed read never refuses the dispatch; the line says which of the three
/// answers it got.
pub fn lines(slug: &str, spec: Result<Option<String>, String>, timeout: Duration) -> (Option<String>, String) {
    let spec = match spec {
        Ok(Some(spec)) => spec,
        Ok(None) => return (None, String::new()),
        Err(why) => return (Some(format!("exploration summary: not read ({why})")), String::new()),
    };
    match newest(slug, &spec, timeout) {
        Ok(Some((sha, url))) => (
            Some(format!("exploration summary: {url} (as of commit {sha})")),
            format!(" -- Exploration summary of spec #{spec}, as of commit {sha}: {url} -- read it before you explore; the code wins over the summary."),
        ),
        Ok(None) => (Some(format!("exploration summary: none on #{spec}")), String::new()),
        Err(why) => (Some(format!("exploration summary: not read from #{spec} ({why})")), String::new()),
    }
}

/// The newest exploration summary posted on spec `#<spec>`, as (commit sha,
/// comment url): a comment by a trusted author, not minimized, holding the
/// `<!-- exploration-summary <sha> -->` line `contradictions.py --comment`
/// writes. The trusted authors are those of the ticket render in
/// `implement/SKILL.md` § The brief: a change to one is a change to both.
/// `Ok(None)` is a spec read and found without one.
fn newest(slug: &str, spec: &str, timeout: Duration) -> Result<Option<(String, String)>, String> {
    let raw = stdout_bounded("gh", &["issue", "view", spec, "--repo", slug, "--json", "comments"], timeout)?;
    let json: Value = serde_json::from_str(&raw).map_err(|_| format!("gh answered {raw:?}, not JSON"))?;
    let comments = json.get("comments").and_then(Value::as_array).ok_or_else(|| "gh answered no comments list".to_string())?;
    Ok(comments.iter().rev().find_map(|c| {
        let text = |key: &str| c.get(key).and_then(Value::as_str);
        let trusted = matches!(text("authorAssociation"), Some("OWNER" | "MEMBER" | "COLLABORATOR"));
        if !trusted || c.get("isMinimized").and_then(Value::as_bool) == Some(true) {
            return None;
        }
        let sha = text("body")?.lines().find_map(|l| {
            let sha = l.trim_end().strip_prefix("<!-- exploration-summary ")?.strip_suffix(" -->")?;
            (sha.len() == 40 && sha.chars().all(|c| c.is_ascii_hexdigit())).then(|| sha.to_string())
        })?;
        Some((sha, text("url")?.to_string()))
    }))
}

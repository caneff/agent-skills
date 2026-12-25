//! Which paths a ticket body names, and whether one of them is code.
//!
//! A `documentation` label is a filer's claim, not evidence about the diff, so
//! the body's own targets are read too. This is the dispatcher's reading of
//! `flow/claude/WORKFLOW.md` § Gate 2. A wrong heavy tier costs one review and
//! a wrong light tier lands code unreviewed, so it errs toward code. A token
//! with a `/` is code unless its extension is prose: a whitelist. A bare token
//! is code only by a listed extension, because prose is full of dotted words
//! that are not files (`i.e`, `v1.2`, `user.email`).

const CODE_EXTENSIONS: &[&str] = &[
    "py", "ts", "tsx", "js", "jsx", "mjs", "cjs", "sh", "bash", "rs", "yml", "yaml", "toml", "json", "go", "zsh",
    "fish", "ps1", "psm1", "bat", "cmd", "lua", "ini", "cfg", "conf", "rb", "pl", "php", "java", "kt", "swift",
    "c", "h", "cpp", "hpp", "mk",
];
/// Directories whose extensionless entries are scripts.
const CODE_DIRS: &[&str] = &["bin", "sbin", "hooks", ".githooks", ".husky"];
const PROSE_EXTENSIONS: &[&str] = &["md", "markdown", "txt", "rst"];
/// Product names that end in a code extension but are prose. Only the one
/// the tests exercise; an unlisted one reads as code, the cheap error.
const PROSE_TOKENS: &[&str] = &["node.js"];
/// Basenames that are code wherever they sit, whatever their extension: a
/// skill's body changes what every later session does, and the rest are
/// extensionless build and run files.
const CODE_BASENAMES: &[&str] = &["skill.md", "makefile", "dockerfile", "justfile", "rakefile", "gemfile", "procfile", "build.gradle"];

/// The first path-shaped token in `body` that is code, if any. A token is
/// path-shaped when it holds only `/ - _ .` besides letters and digits;
/// trailing sentence punctuation is dropped.
pub fn first_code_target(body: &str) -> Option<String> {
    body.replace('\\', "/")
        .split(|c: char| !(c.is_alphanumeric() || "/-_.".contains(c)))
        .map(|t| t.trim_end_matches('.'))
        .find(|t| is_code_path(t))
        .map(str::to_string)
}

fn is_code_path(token: &str) -> bool {
    let name = token.rsplit('/').next().unwrap_or(token).to_ascii_lowercase();
    if CODE_BASENAMES.contains(&name.as_str()) {
        return true;
    }
    if !token.contains('/') && PROSE_TOKENS.contains(&name.as_str()) {
        return false;
    }
    match name.rsplit_once('.') {
        Some((stem, ext)) => {
            // On a path, a dotfile's name is its extension (`config/.env`).
            (!stem.is_empty() && CODE_EXTENSIONS.contains(&ext))
                || (token.contains('/') && ext.chars().any(|c| c.is_alphabetic()) && !PROSE_EXTENSIONS.contains(&ext))
        }
        None => token.contains('/') && token.split('/').rev().skip(1).any(|d| CODE_DIRS.contains(&d.to_ascii_lowercase().as_str())),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_body_target_fixture_cases_hold() {
        let path = concat!(env!("CARGO_MANIFEST_DIR"), "/tests/fixtures/body_targets.json");
        let cases: Vec<serde_json::Value> = serde_json::from_str(&std::fs::read_to_string(path).unwrap()).unwrap();
        assert!(cases.len() >= 20, "fixture holds only {} cases", cases.len());
        assert!(cases.iter().any(|c| c.get("target").is_some_and(|t| t.is_null())), "fixture has no prose case");
        assert!(cases.iter().any(|c| c.get("target").is_some_and(|t| t.is_string())), "fixture has no code case");
        for c in &cases {
            let body = c["body"].as_str().expect("case body is a string");
            let why = c.get("why").and_then(|w| w.as_str()).unwrap_or_default();
            assert!(!why.trim().is_empty(), "case {body:?} has no `why` naming the rule it pins");
            let want = match c.get("target") {
                Some(serde_json::Value::Null) => None,
                Some(serde_json::Value::String(t)) => Some(t.as_str()),
                other => panic!("case {body:?} has a bad target: {other:?}"),
            };
            assert_eq!(first_code_target(body).as_deref(), want, "{body:?}");
        }
    }
}

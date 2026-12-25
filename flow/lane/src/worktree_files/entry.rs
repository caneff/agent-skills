
use std::path::Path;

/// One `!!` or `??` porcelain entry, decoded once in `WorktreeFiles::read`:
/// the path git means, with a directory's trailing `/` taken off and recorded
/// as `is_dir`. Never re-derive either from the string's shape: a quoted
/// directory ends in `"` on the wire, so a slash test on the raw text reads it
/// as a file.
pub(super) struct IgnoredEntry {
    pub(super) path: String,
    pub(super) is_dir: bool,
}

impl IgnoredEntry {
    /// `raw` is the text after the status code, quoted or not.
    pub(super) fn parse(raw: &str) -> Self {
        let decoded = unquote(raw);
        match decoded.strip_suffix('/') {
            Some(dir) => Self { path: dir.to_string(), is_dir: true },
            None => Self { path: decoded, is_dir: false },
        }
    }

    /// The name as printed: a directory keeps its trailing slash.
    pub(super) fn shown(&self) -> String {
        if self.is_dir { format!("{}/", self.path) } else { self.path.clone() }
    }
}

/// The ignored directory names a removal may discard unasked. Deny by
/// default: an unknown ignored name is kept, because a wrongly kept cache
/// costs a --discard and a wrongly discarded note cannot be undone.
pub const CACHE_DIRS: &[&str] = &["node_modules", "__pycache__", "target", ".venv", ".pytest_cache", ".ruff_cache", ".mypy_cache", ".hypothesis", ".pants.d"];

/// A cache is an ignored entry named in `CACHE_DIRS` (a directory, or a
/// symlink git lists with no trailing slash), or one inside a directory so
/// named that ignores itself with a `*` .gitignore, as pytest, ruff, mypy and
/// venv write, so git lists its contents. A file under a directory merely
/// named `target/` is not a cache.
pub(super) fn is_cache(wt: &str, entry: &IgnoredEntry) -> bool {
    let parts: Vec<&str> = entry.path.split('/').collect();
    let last = parts.len() - 1;
    parts.iter().enumerate().any(|(i, name)| {
        CACHE_DIRS.contains(name) && (i == last || ignores_all(&Path::new(wt).join(parts[..=i].join("/"))))
    })
}

/// Git wraps a path with a non-ASCII byte, `"`, backslash or control character
/// in `"` and C-escapes it (`core.quotePath`), so a quoted directory ends with
/// `"`, not `/`, and reads as a file to a slash test. Decoded once here so
/// `is_cache`, the walk and every printed name see the path git means. Bytes
/// that are not UTF-8 decode lossily: the replacement character names no file,
/// so the walk cannot open it and the entry stays `ignored`, failing closed.
/// An unquoted string is returned untouched.
pub(super) fn unquote(entry: &str) -> String {
    let Some(inner) = entry.strip_prefix('"').and_then(|s| s.strip_suffix('"')) else {
        return entry.to_string();
    };
    let mut out: Vec<u8> = Vec::with_capacity(inner.len());
    let mut bytes = inner.bytes().peekable();
    while let Some(b) = bytes.next() {
        if b != b'\\' {
            out.push(b);
            continue;
        }
        match bytes.next() {
            Some(b'n') => out.push(b'\n'),
            Some(b't') => out.push(b'\t'),
            Some(b'r') => out.push(b'\r'),
            Some(b'b') => out.push(0x08),
            Some(b'f') => out.push(0x0c),
            Some(b'v') => out.push(0x0b),
            Some(b'a') => out.push(0x07),
            // Git writes each escaped byte as up to three octal digits, one
            // escape per byte of a multi-byte character.
            Some(d @ b'0'..=b'7') => {
                let mut v = u32::from(d - b'0');
                for _ in 0..2 {
                    let Some(n @ b'0'..=b'7') = bytes.peek().copied() else { break };
                    bytes.next();
                    v = v * 8 + u32::from(n - b'0');
                }
                out.push(v as u8);
            }
            Some(c) => out.push(c),
            None => out.push(b'\\'),
        }
    }
    String::from_utf8_lossy(&out).into_owned()
}

fn ignores_all(dir: &Path) -> bool {
    std::fs::read_to_string(dir.join(".gitignore")).is_ok_and(|s| s.lines().any(|l| l.trim() == "*"))
}

/// The names on the `**Discardable**:` line of `primary`'s AGENTS.md: its
/// backtick spans, a trailing `/` dropped. One path component each, with at
/// most a leading or trailing `*`. `.git`, `.scratch` and a bare `*` are never
/// honoured: they would discard the evidence this guard keeps. An unreadable
/// file or a missing line declares nothing.
pub(super) fn declared_discardable(primary: &str) -> Vec<String> {
    let Ok(text) = std::fs::read_to_string(Path::new(primary).join("AGENTS.md")) else { return Vec::new() };
    let Some(line) = text.lines().find_map(|l| l.strip_prefix("**Discardable**:")) else { return Vec::new() };
    line.split('`')
        .skip(1)
        .step_by(2)
        .map(|n| n.trim_end_matches('/').to_string())
        .filter(|n| !n.is_empty() && !n.contains('/') && !matches!(n.as_str(), ".git" | ".scratch" | "*" | "." | ".."))
        .collect()
}

/// A path component of `entry` matches a declared name, which covers
/// everything beneath it. Unlike a cache, no `.gitignore` is required: the
/// repo's own word is the approval.
pub(super) fn is_declared(names: &[String], entry: &IgnoredEntry) -> bool {
    // A glob can match a name the parse refused (`.*` matches `.scratch`), so
    // the evidence and git directories are excluded here too, at any depth.
    if entry.path.split('/').any(|c| matches!(c, ".git" | ".scratch")) {
        return false;
    }
    entry.path.split('/').any(|c| {
        names.iter().any(|n| match (n.strip_prefix('*'), n.strip_suffix('*')) {
            (Some(suffix), _) => c.ends_with(suffix),
            (_, Some(prefix)) => c.starts_with(prefix),
            _ => c == n,
        })
    })
}

//! Port of `flow/bin/git-origin.sh`: what both lane commands read from a
//! repo's origin. Shells out to `git`, matching bash exactly rather than
//! parsing `.git` on disk, so behavior tracks the installed git.

use crate::runner::{quiet_ok, quiet_ok_bounded, quiet_stdout, quiet_stdout_bounded};
use std::path::Path;
use std::time::Duration;

/// The branch `refs/remotes/origin/HEAD` names, from `symbolic-ref --short`
/// output; `None` when it printed nothing.
fn head_branch(out: &str) -> Option<String> {
    let d = out.trim();
    (!d.is_empty()).then(|| d.strip_prefix("origin/").unwrap_or(d).to_string())
}

/// `owner/name` out of an origin URL (ssh or https, `.git` or not); `None`
/// for an empty URL or one that is not on github.com.
fn slug_of_url(url: &str) -> Option<String> {
    let url = url.trim();
    if url.is_empty() {
        return None;
    }
    let url = url.strip_suffix(".git").unwrap_or(url);
    let url = match url.find("github.com/") {
        Some(i) => &url[i + "github.com/".len()..],
        None => &url[url.find("github.com:")? + "github.com:".len()..],
    };
    // Whatever follows the host must be `owner/name`: a bare host or a lone
    // owner is no slug for `gh --repo`.
    let (owner, name) = url.split_once('/')?;
    (!owner.is_empty() && !name.is_empty() && !name.contains('/')).then(|| url.to_string())
}

/// The branch `origin/HEAD` names, else `main` or `master` whichever
/// origin has, else `main`.
pub fn default_branch(repo: &Path) -> String {
    let repo_s = repo.to_string_lossy();
    if let Some(d) = quiet_stdout("git", &["-C", &repo_s, "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD"]) {
        if let Some(branch) = head_branch(&d) {
            return branch;
        }
    }
    for d in ["main", "master"] {
        if quiet_ok("git", &["-C", &repo_s, "show-ref", "-q", "--verify", &format!("refs/remotes/origin/{d}")]) {
            return d.to_string();
        }
    }
    "main".to_string()
}

/// `owner/name` for the gh calls. `None` when there is no origin remote or it is not on github.com.
pub fn origin_slug(repo: &Path) -> Option<String> {
    let repo_s = repo.to_string_lossy();
    slug_of_url(&quiet_stdout("git", &["-C", &repo_s, "remote", "get-url", "origin"])?)
}

/// `default_branch`, bounded: `implement-dispatch` is the only caller of
/// this variant, so a hang on any of the underlying `git` calls fails
/// loud — naming the command — rather than falling through to
/// `default_branch`'s own "main"/"master" guess, which is a legitimate
/// answer only when the calls that produced it actually ran.
pub fn default_branch_timeout(repo: &Path, timeout: Duration) -> Result<String, String> {
    let repo_s = repo.to_string_lossy();
    if let Some(d) =
        quiet_stdout_bounded("git", &["-C", &repo_s, "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD"], timeout)?
    {
        if let Some(branch) = head_branch(&d) {
            return Ok(branch);
        }
    }
    for d in ["main", "master"] {
        if quiet_ok_bounded("git", &["-C", &repo_s, "show-ref", "-q", "--verify", &format!("refs/remotes/origin/{d}")], timeout)? {
            return Ok(d.to_string());
        }
    }
    Ok("main".to_string())
}

/// `origin_slug`, bounded — see [`default_branch_timeout`].
pub fn origin_slug_timeout(repo: &Path, timeout: Duration) -> Result<Option<String>, String> {
    let repo_s = repo.to_string_lossy();
    let url = quiet_stdout_bounded("git", &["-C", &repo_s, "remote", "get-url", "origin"], timeout)?;
    Ok(url.and_then(|url| slug_of_url(&url)))
}

#[cfg(test)]
#[path = "../tests/support/identity.rs"]
mod identity;

#[cfg(test)]
mod tests {
    use super::*;
    use std::process::Command;
    use tempfile::TempDir;

    fn git(dir: &Path, args: &[&str]) {
        let status = Command::new("git").arg("-C").arg(dir).args(args).status().unwrap();
        assert!(status.success(), "git {:?} failed in {:?}", args, dir);
    }

    fn init_origin_and_clone(tmp: &Path, name: &str, branch: &str) -> std::path::PathBuf {
        let origin = tmp.join(format!("github.com/caneff/{name}.git"));
        Command::new("git").arg("init").arg("-q").arg("-b").arg(branch).arg("--bare").arg(&origin).status().unwrap();
        let clone = tmp.join(name);
        Command::new("git").arg("clone").arg("-q").arg(&origin).arg(&clone).status().unwrap();
        git(&clone, &["checkout", "-q", "-b", branch]);
        super::identity::fixture_identity(&clone, tmp);
        std::fs::write(clone.join("f"), "one\n").unwrap();
        git(&clone, &["add", "f"]);
        git(&clone, &["commit", "-qm", "one"]);
        git(&clone, &["push", "-q", "-u", "origin", branch]);
        clone
    }

    #[test]
    fn slug_of_url_reads_ssh_https_and_bare_forms() {
        assert_eq!(slug_of_url("git@github.com:caneff/skills.git\n").as_deref(), Some("caneff/skills"));
        assert_eq!(slug_of_url("https://github.com/caneff/skills").as_deref(), Some("caneff/skills"));
        assert_eq!(slug_of_url("/some/where/x.git"), None);
        assert_eq!(slug_of_url("  \n"), None);
    }

    #[test]
    fn slug_of_url_is_none_for_another_host() {
        assert_eq!(slug_of_url("https://gitlab.com/o/r.git"), None);
        assert_eq!(slug_of_url("git@example.com:o/r.git"), None);
        assert_eq!(slug_of_url("https://github.com/"), None);
        assert_eq!(slug_of_url("https://github.com/caneff/"), None);
    }

    #[test]
    fn head_branch_strips_the_remote_and_refuses_empty() {
        assert_eq!(head_branch("origin/trunk\n").as_deref(), Some("trunk"));
        assert_eq!(head_branch("main").as_deref(), Some("main"));
        assert_eq!(head_branch(""), None);
    }

    #[test]
    fn default_branch_is_main_when_origin_head_names_it() {
        let tmp = TempDir::new().unwrap();
        let repo = init_origin_and_clone(tmp.path(), "repo-main", "main");
        assert_eq!(default_branch(&repo), "main");
    }

    #[test]
    fn default_branch_falls_back_to_master_with_no_origin_head() {
        let tmp = TempDir::new().unwrap();
        let repo = init_origin_and_clone(tmp.path(), "repo-master", "master");
        // no origin/HEAD is set on a bare init+push in this fixture
        assert_eq!(default_branch(&repo), "master");
    }

    #[test]
    fn default_branch_is_main_when_origin_has_neither() {
        let tmp = TempDir::new().unwrap();
        let repo = init_origin_and_clone(tmp.path(), "repo-trunk", "trunk");
        assert_eq!(default_branch(&repo), "main");
    }

    #[test]
    fn origin_slug_reads_github_owner_and_name() {
        let tmp = TempDir::new().unwrap();
        let repo = init_origin_and_clone(tmp.path(), "sudokumaker-custom-constraints", "main");
        assert_eq!(origin_slug(&repo).as_deref(), Some("caneff/sudokumaker-custom-constraints"));
    }

    #[test]
    fn origin_slug_is_none_for_a_non_github_remote() {
        let tmp = TempDir::new().unwrap();
        let repo = tmp.path().join("nogh");
        std::fs::create_dir(&repo).unwrap();
        git(&repo, &["init", "-q"]);
        git(&repo, &["remote", "add", "origin", "/some/where/notgithub.git"]);
        assert_eq!(origin_slug(&repo), None);
    }

    // The bounded variants match the unbounded ones on every case that
    // isn't about a hang — that behavior belongs to implement-dispatch's own
    // contract tests, which can make a real "git" hang; a unit test here
    // cannot without shadowing "git" process-wide for every parallel test.
    #[test]
    fn default_branch_timeout_matches_default_branch_when_origin_head_names_it() {
        let tmp = TempDir::new().unwrap();
        let repo = init_origin_and_clone(tmp.path(), "repo-main-b", "main");
        assert_eq!(default_branch_timeout(&repo, Duration::from_secs(5)), Ok("main".to_string()));
    }

    #[test]
    fn default_branch_timeout_falls_back_to_master_with_no_origin_head() {
        let tmp = TempDir::new().unwrap();
        let repo = init_origin_and_clone(tmp.path(), "repo-master-b", "master");
        assert_eq!(default_branch_timeout(&repo, Duration::from_secs(5)), Ok("master".to_string()));
    }

    #[test]
    fn origin_slug_timeout_reads_github_owner_and_name() {
        let tmp = TempDir::new().unwrap();
        let repo = init_origin_and_clone(tmp.path(), "sudokumaker-custom-constraints-b", "main");
        assert_eq!(
            origin_slug_timeout(&repo, Duration::from_secs(5)),
            Ok(Some("caneff/sudokumaker-custom-constraints-b".to_string()))
        );
    }

    #[test]
    fn origin_slug_timeout_is_none_for_no_origin_remote() {
        let tmp = TempDir::new().unwrap();
        let repo = tmp.path().join("norigin");
        std::fs::create_dir(&repo).unwrap();
        git(&repo, &["init", "-q"]);
        assert_eq!(origin_slug_timeout(&repo, Duration::from_secs(5)), Ok(None));
    }
}

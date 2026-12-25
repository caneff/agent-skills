
use super::pre_commit::is_stale_lane_wrapper;

/// What the lane installs as a hook slot (`pre-commit`, `pre-push`). It runs
/// whatever it displaced, then always runs the guard itself, outside the
/// displaced hook's text, so nothing in that text can suppress the guard's
/// exit code. Whether a foreign hook already calls the guard is never read
/// from its text: one that only echoes the guard's name, calls it on an
/// unreachable branch or ends it with `|| true` passes a substring check.
/// Ownership of a slot is identity of code (`is_this_wrapper`), never a
/// marker or substring match on the current file either: a foreign hook
/// carrying the marker in a comment would read as ours, the takeover would
/// be skipped and the guard would never run. An older build's wrapper is
/// therefore foreign and displaced like any hook, harmlessly, except the one
/// `legacy_hook_wrapper` keeps: displaced, it would run `<slot>.foreign`,
/// itself.
/// `buffer_stdin` is for pre-push: its ref list arrives on stdin, so a foreign
/// hook that reads it leaves the guard nothing to check (seen: the guard got
/// 0 refs). The wrapper copies stdin to a temp file and feeds both. pre-commit
/// gets nothing on stdin, and reading it there can hang an interactive
/// `git commit` on the terminal.
pub(crate) fn hook_wrapper(guard_name: &str, foreign_name: &str, buffer_stdin: bool) -> String {
    let run_foreign = RUN_FOREIGN.replace("FOREIGN", foreign_name);
    if buffer_stdin {
        format!(
            "#!/bin/sh\n# lane commit-identity guard wrapper (#934, hardened against a foreign hook that only appears to call the guard — #1009). The ref list this hook receives arrives on stdin (#1006): buffered to a temp file first so a foreign hook that reads it cannot starve the guard of it. Never `exec`s the guard here (unlike the pre-commit branch below) — `exec` replaces the shell image, so the `trap ... EXIT` cleaning up the buffer would never fire on the success path and every push would leak one file in $TMPDIR. The buffering copy's own exit status is checked (#1006 review finding): a copy that fails partway (disk full, an I/O error) after writing one or more complete ref lines would otherwise hand both the foreign hook and the guard a truncated-but-nonempty ref list — the guard's zero-ref refusal never fires on that, and a replayed commit on the ref that got cut off pushes through unchecked. Fail closed instead.\ndir=\"$(dirname \"$0\")\"\nstdin_buf=\"$(mktemp)\" || exit 1\ntrap 'rm -f \"$stdin_buf\"' EXIT\ncat >\"$stdin_buf\" || {{ echo \"commit-identity-guard: could not buffer the pre-push ref list; refusing the push\" >&2; exit 1; }}\n{run_foreign}if [ -e \"$dir/{foreign_name}\" ]; then\n  run_foreign \"$@\" <\"$stdin_buf\" || exit $?\nfi\n\"$dir/{guard_name}\" \"$@\" <\"$stdin_buf\"\n"
        )
    } else {
        format!(
            "#!/bin/sh\n# lane commit-identity guard wrapper (#934, hardened against a foreign hook that only appears to call the guard — #1009)\ndir=\"$(dirname \"$0\")\"\n{run_foreign}if [ -e \"$dir/{foreign_name}\" ]; then\n  run_foreign \"$@\" || exit $?\nfi\nexec \"$dir/{guard_name}\"\n"
        )
    }
}

/// The shell function the wrapper runs a displaced hook through: a
/// shell script is sourced by a shell whose `$0` and arguments are exactly
/// what git gave the slot, so a hook that reads its own name (husky's stub
/// picks `.husky/<basename "$0">`) still finds it. Sourced, not passed to
/// `-c`, so a large hook does not meet the kernel's argument limit. A hook
/// that is not a shell script (another interpreter, a binary, no shebang)
/// runs from its own path as before and sees the foreign name.
const RUN_FOREIGN: &str = r#"run_foreign() {
  [ "$(head -c 2 "$dir/FOREIGN")" = '#!' ] || { "$dir/FOREIGN" "$@"; return $?; }
  shebang=$(sed -n '1s/^#![[:space:]]*//p' "$dir/FOREIGN")
  interp=${shebang%% *}
  rest=
  case "$shebang" in *' '*) rest=${shebang#* } ;; esac
  if [ "${interp##*/}" = env ]; then
    interp=${rest%% *}
    case "$rest" in *' '*) rest=${rest#* } ;; *) rest= ;; esac
  fi
  case "${interp##*/}" in
    sh|bash|dash|ksh|zsh) "$interp" $rest -c 'f=$1; shift; . "$f"' "$0" "$dir/FOREIGN" "$@" ;;
    *) "$dir/FOREIGN" "$@" ;;
  esac
}
"#;

/// The older wrapper, which ran a displaced hook from its own path. Kept only
/// to recognise that code in repos already dispatched.
pub(super) fn legacy_hook_wrapper(guard_name: &str, foreign_name: &str, buffer_stdin: bool) -> String {
    if buffer_stdin {
        format!(
            "#!/bin/sh\n# lane commit-identity guard wrapper (before #2499; recognised, never written)\ndir=\"$(dirname \"$0\")\"\nstdin_buf=\"$(mktemp)\" || exit 1\ntrap 'rm -f \"$stdin_buf\"' EXIT\ncat >\"$stdin_buf\" || {{ echo \"commit-identity-guard: could not buffer the pre-push ref list; refusing the push\" >&2; exit 1; }}\nif [ -e \"$dir/{foreign_name}\" ]; then\n  \"$dir/{foreign_name}\" \"$@\" <\"$stdin_buf\" || exit $?\nfi\n\"$dir/{guard_name}\" \"$@\" <\"$stdin_buf\"\n"
        )
    } else {
        format!(
            "#!/bin/sh\n# lane commit-identity guard wrapper (#934, hardened against a foreign hook that only appears to call the guard — #1009)\ndir=\"$(dirname \"$0\")\"\nif [ -e \"$dir/{foreign_name}\" ]; then\n  \"$dir/{foreign_name}\" \"$@\" || exit $?\nfi\nexec \"$dir/{guard_name}\"\n"
        )
    }
}

/// True when `found` is `wrapper`, or differs from it only in the wording of
/// the lane's comment on line 2: the same code, installed by a build that
/// described it otherwise. Displacing that copy to the foreign name would make
/// it run the foreign name, itself.
pub(crate) fn is_this_wrapper(found: &[u8], wrapper: &str) -> bool {
    let code = |text: &[u8]| text.split(|&b| b == b'\n').skip(2).map(<[u8]>::to_vec).collect::<Vec<_>>();
    is_stale_lane_wrapper(found) && code(found) == code(wrapper.as_bytes())
}

// A subagent's or teammate's Bash call runs in this session, under its id, and
// nothing in the call's environment names the agent (#1902). The mod sees it
// as the call's `agentId`, and passes it to each `job-run` the command starts
// as `--agent <id>`, which job-run records in the run's `launcher` file.
// LAUNCH is `job-run` where a command starts: the start of the line or after
// `;`, `&`, `|` or `(`, past `VAR=x` assignments, `nohup`, `env`, `time`,
// `exec` or `command`, and inside a `bash -c` / `sh -c` string; spelled bare,
// by path, or quoted. It must be followed by an option other than `--status`,
// `--wait`, `--check`, `--stop` or `--agent`, which start no run or name one already. So
// `job-run --name` as text in an argument (`git commit -m "... job-run
// --name"`, `echo`) is left as typed, and a command holding a heredoc (`<<`)
// is left whole, since a body line can start with `job-run`. What it misses —
// a job-run a script runs, a spelling it does not read — records no launcher,
// and that run wakes the lead with no agent named: the old behaviour.
// PLAIN_ID: an id that is not a plain word is not put on a command line at
// all, so that run also wakes the lead. flow/claude/hooks/wrap-background-jobs.sh
// holds the same rule for the calls it wraps.
const LAUNCH =
  /(^|[;&|(\n])([ \t]*(?:(?:[A-Za-z_]\w*=\S*|nohup|env|time|exec|command)[ \t]+)*(?:(?:bash|sh)[ \t]+-c[ \t]+["'])?(?:["']?[\w./~${}-]*\/)?job-run["']?)(?=[ \t]+--(?!(?:status|wait|check|agent|stop)\b)[a-z])/g
const PLAIN_ID = /^[A-Za-z0-9@._-]+$/

// The command as the tool should run it.
export const nameLauncher = (command: string, agentId: string | undefined): string =>
  agentId !== undefined && PLAIN_ID.test(agentId) && !command.includes('<<')
    ? command.replace(LAUNCH, `$1$2 --agent '${agentId}'`)
    : command

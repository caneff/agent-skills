# The usage gate and a rate-limited axis

`multi-axis-code-review/SKILL.md` step 4 sends you here when the usage gate exits
other than 0, or when an axis's completion carries an HTTP 429 or a usage-limit
message.

## A rate-limited axis did not run

**A rate-limited axis did not run** (#1325). An axis whose completion carries an
HTTP 429 or a usage-limit message is `## <Axis> — NOT RUN (rate limit, resets
<time from the message>)`, never "no findings": a limit-killed reviewer leaves
no sidecar and no `.done` marker, and `implement/fix-check.sh` refuses that as a
reviewer that never ran. When every axis fails that way, no round happened:
report the reset time to the controller and stop the lane there, with the work
committed and pushed to its branch — never go idle with an unpushed commit and
no word. Under `drain` nobody reads the report, so the worker's
final line names the reset time. A usage check runs
before the axes spawn (#1436):
`python3 ~/.agents/skills/multi-axis-code-review/claude-usage-gate.py` reads
the `rate_limits` cache the status line writes on each render
(`flow/ccstatusline-table/helpers/claude-usage.py`), since the plan's usage is
readable only from the status line's own session JSON, never from a script, and
reading it through the OAuth endpoint is barred. Exit 0: spawn. Exit 20 (a
window at or above the gate's `BLOCK_PERCENT`): spawn no axis, and treat it as
every axis failing the way above — the line's reset time is the report's, the
work stays pushed, and the lane stops. Exit 30 is unknown, not headroom, and
its line names the cause (no cache, older than the helper's `CACHE_TTL`, a
malformed window; a reset window is not unknown, it reads as 0% used): spawn,
and say in the report that usage was unread; the 429 path above is what covers a limit hit mid-round. The cache is
account-wide, so any live session's status line feeds it.

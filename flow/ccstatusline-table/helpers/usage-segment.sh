#!/usr/bin/env bash
# ccstatusline usage segments from the session JSON Claude Code pipes to a custom-command
# on stdin (the `rate_limits.*` block, present for Pro/Max). No credential read, no
# /api/oauth/usage call: that path violates Anthropic's "ordinary use of native
# applications only" credential clause.
#
# Usage: usage-segment.sh weekly|session|wreset|breset|all   (session JSON on stdin)
# Empty output when the field is absent (non-subscriber, or older Claude Code).
# `all` prints the four fields tab-separated on one line, in the order weekly, wreset,
# session, breset, each blank when absent: one process spawn in place of four.
set -uo pipefail

# ponytail: jq does the epoch math via its `now` builtin — no shell `date`.
compact_countdown='(. - now) as $s | if $s <= 0 then "0m" else
  ($s/86400|floor)        as $d |
  (($s%86400)/3600|floor) as $h |
  (($s%3600)/60|floor)    as $m |
  ([ (if $d>0 then "\($d)d" else "" end),
     (if $h>0 then "\($h)h" else "" end),
     (if $m>0 then "\($m)m" else "" end) ] | join("")) as $o
  | if $o=="" then "0m" else $o end end'

# `all`'s null-safe filters: each takes the raw field (`null` when absent), since a
# `// empty` generator producing nothing would drop that field out of the joined array.
all_filter='
def pct: if . == null then "" else "\(floor)%" end;
def cd: if . == null then "" else ('"$compact_countdown"') end;
[ (.rate_limits.seven_day.used_percentage | pct),
  (.rate_limits.seven_day.resets_at       | cd),
  (.rate_limits.five_hour.used_percentage | pct),
  (.rate_limits.five_hour.resets_at       | cd)
] | join("\t")
'

in=$(cat)
case "${1:-}" in
  weekly)  jq -rj "(.rate_limits.seven_day.used_percentage // empty) | \"\(floor)%\"" <<<"$in" ;;
  session) jq -rj "(.rate_limits.five_hour.used_percentage  // empty) | \"\(floor)%\"" <<<"$in" ;;
  wreset)  jq -rj "(.rate_limits.seven_day.resets_at // empty) | $compact_countdown" <<<"$in" ;;
  breset)  jq -rj "(.rate_limits.five_hour.resets_at // empty) | $compact_countdown" <<<"$in" ;;
  all)     jq -rj "$all_filter" <<<"$in" ;;
  *) exit 0 ;;
esac

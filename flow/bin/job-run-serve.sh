# shellcheck shell=bash
# job-run's serve mode: the tailnet entry and the port's listeners. Sourced
# by job-run, never run.

# Windows Tailscale, which publishes a --serve port to the tailnet (#2150).
TAILSCALE=${JOB_RUN_TAILSCALE:-$(command -v tailscale.exe || echo '/mnt/c/Program Files/Tailscale/tailscale.exe')}
# The timeout bounds a tailnet with Serve switched off, where `serve` waits for
# a click in the admin console.
TS_TIMEOUT=${JOB_RUN_TAILSCALE_TIMEOUT:-30}
ts() { timeout "$TS_TIMEOUT" "$TAILSCALE" "$@" </dev/null | tr -d '\r'; }

# Is $port already an entry of `tailscale serve`, as the https port or as a
# proxy target? 0 yes, 1 no, 2 it could not say (STATE_SAID holds why), so an
# unanswered question is never read as a free port.
published_state() {
  local out jrc
  STATE_SAID=""
  out=$(ts serve status --json 2>&1) || { STATE_SAID=$out; return 2; }
  printf '%s' "$out" | jq -e --arg p "$port" \
    '([.. | objects | .TCP? // empty | keys[]] | index($p)) != null
     or ([.. | .Proxy? // empty] | any(test(":" + $p + "(/|$)")))' >/dev/null 2>&1; jrc=$?
  case "$jrc" in 0|1) return "$jrc" ;; esac
  STATE_SAID=$out
  return 2
}
# The addresses listening on $port, one per line; fails when ss cannot say.
listeners() {
  local out
  out=$(ss -ltnH "sport = :$port" 2>/dev/null) || return 1
  awk '{print $4}' <<< "$out"
}
withdraw() { # withdraw ; removes $port's entry, the run dir's record of it with it
  local out
  if ! out=$(ts serve --https="$port" off 2>&1); then
    published_state
    if [ $? != 1 ]; then
      say "could not withdraw port $port from tailscale serve: $out"
      return 1
    fi
  fi
  rm -f "$dir/published" "$dir/url"
}

unpublished() { # unpublished <what tailscale or job-run said>
  say "publish failed; the server is still on http://127.0.0.1:$port. tailscale said:"
  say "${1:-<nothing>}"
}
publish() {
  local out url asked prc
  published_state; asked=$?
  case "$asked" in
    0) unpublished "port $port is already published by tailscale serve"; return 0 ;;
    2) unpublished "$STATE_SAID"; return 0 ;;
  esac
  : > "$dir/published"
  out=$(ts serve --bg --https="$port" "http://127.0.0.1:$port" 2>&1); prc=$?
  url=$(grep -m1 -oE 'https://[A-Za-z0-9.-]+\.ts\.net(:[0-9]+)?[^[:space:]]*' <<< "$out")
  if [ "$prc" != 0 ] || [ -z "$url" ]; then
    # The port was free a moment ago, so an entry there now is this run's. A
    # status that cannot answer keeps the record, for --stop or the run's end.
    # Cleared before it is reported, so a reader of the report sees the result.
    published_state
    case $? in
      0) withdraw ;;
      1) rm -f "$dir/published" ;;
    esac
    unpublished "(exit $prc) $out"
    return 0
  fi
  [ -e "$dir/stop" ] && { withdraw; return 0; }
  printf '%s\n' "$url" > "$dir/url"
  say "$url"
}
# Publishes once the port answers on 127.0.0.1, and only while the job runs. A
# server that 127.0.0.1 cannot reach is named once, and waited for still.
publish_when_listening() {
  local held said=0
  while kill -0 "$child" 2>/dev/null; do
    if ! held=$(listeners); then
      say "cannot ask ss whether port $port is listening; not published"
      return 0
    fi
    if grep -qE '^(127\.0\.0\.1|0\.0\.0\.0|\*):' <<< "$held"; then
      publish
      return 0
    fi
    if [ -n "$held" ] && [ "$said" = 0 ]; then
      say "port $port is listening on ${held//$'\n'/ }, not on 127.0.0.1; not published"
      said=1
    fi
    sleep 0.2
  done
}

# --- --stop ---------------------------------------------------------------
# Withdraws the serve job's tailnet entry, then asks its wrapper to end it. The
# `stop` file is what tells the wrapper's TERM trap to end the whole tree and
# to record the run as stopped. A run whose wrapper is gone has only its entry
# left.
stop_serve() {
  local pid up argv failed held
  check_name "$stop_name" --stop
  [ "$argc" = 2 ] || die "--stop takes a name and nothing else"
  dir="$jobs_dir/$stop_name"
  [ -d "$dir" ] || die "no run '$stop_name' at $dir"
  port=$(cat "$dir/serve" 2>/dev/null)
  [ -n "$port" ] || die "'$stop_name' is not a serve job; --stop ends only those"
  pid=$(cat "$dir/pid" 2>/dev/null)
  up=0
  if [ ! -e "$dir/exit" ] && alive "$dir"; then
    argv=$(tr '\0' '\n' < "/proc/$pid/cmdline" 2>/dev/null)
    grep -qxF -- --serve <<< "$argv" && grep -qxF -- "$stop_name" <<< "$argv" && up=1
  fi
  [ "$up" = 1 ] && : > "$dir/stop"
  failed=0
  if [ -e "$dir/published" ]; then withdraw || failed=1; fi
  if [ "$up" = 1 ]; then
    kill -TERM "$pid" 2>/dev/null
    # The wrapper writes `exit` last. Before that it may wait out its grace, a
    # publish in flight and its own withdraw.
    timeout $((KILL_GRACE + 3 * TS_TIMEOUT + 10)) tail --pid="$pid" -f /dev/null
    [ -e "$dir/exit" ] || die "'$stop_name' (pid $pid) has not ended"
  fi
  verdict "$stop_name"
  if ! held=$(listeners); then
    echo "job-run: cannot ask ss whether port $port is still listening" >&2
  elif [ -n "$held" ]; then
    echo "job-run: port $port is still listening" >&2
  fi
  exit "$failed"
}

#!/usr/bin/env bash
# Contract test for job-run: serve mode.
# Run: bash flow/bin/job-run-serve.test.sh
set -uo pipefail
# shellcheck source=flow/bin/job-run-testlib.sh
source "$(dirname "${BASH_SOURCE[0]}")/job-run-testlib.sh" || exit 1

# --- serve mode (#2150) -------------------------------------------------------
# Every case runs against a stub tailscale.exe first on PATH: the real one would
# publish on this box's tailnet. The stub logs its arguments and keeps its
# serve entries in $TS_STATE, one https port per file.
stub="$tmp/ts"; mkdir -p "$stub"; export TS_STATE="$tmp/ts-state"; mkdir -p "$TS_STATE"
cat > "$stub/tailscale.exe" <<'STUB'
#!/usr/bin/env bash
echo "$*" >> "$TS_STATE/log"
if [ "$*" = "serve status --json" ]; then
  [ -e "$TS_STATE/status-fails" ] && { echo "status broke"; exit 1; }
  printf '{"TCP":{'
  sep=""; for f in "$TS_STATE"/port-*; do [ -e "$f" ] && { printf '%s"%s":{"HTTPS":true}' "$sep" "${f##*-}"; sep=,; }; done
  printf '}}\r\n'
  exit 0
fi
https=""; for a in "$@"; do case "$a" in --https=*) https=${a#--https=} ;; esac; done
if [ "${*: -1}" = off ]; then
  [ -n "$(ss -ltnH "sport = :$https")" ] && echo "off-while-listening $https" >> "$TS_STATE/log"
  [ -e "$TS_STATE/port-$https" ] || { echo "error: handler does not exist"; exit 1; }
  rm -f "$TS_STATE/port-$https"; exit 0
fi
[ -e "$TS_STATE/slow" ] && { echo publishing > "$TS_STATE/publishing"; sleep 2; }
[ -e "$TS_STATE/fail" ] && { echo "Serve is not enabled on your tailnet."; exit 1; }
: > "$TS_STATE/port-$https"
: > "$TS_STATE/serve-returned"
[ -e "$TS_STATE/no-url" ] && { echo "Serve started."; exit 0; }
printf 'Available within your tailnet:\r\n\r\nhttps://stub.tail0.ts.net:%s/\r\n|-- proxy http://127.0.0.1:%s\r\n' "$https" "$https"
STUB
chmod +x "$stub/tailscale.exe"
export PATH="$stub:$PATH"
free_port() { python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])'; }
server() { echo python3 -u -m http.server "$1" --bind 127.0.0.1; }
listening() { [ -n "$(ss -ltnH "sport = :$1")" ]; }
await_line() { # await_line <file> <fixed string> — up to ~15s
  local i; for i in $(seq 1 300); do grep -qsF -- "$2" "$1" && return 0; sleep 0.05; done; return 1
}

port=$(free_port)
JOB_RUN_TIMEOUT=1 "$job_run" --serve "$port" --name served -- $(server "$port") >"$tmp/served.out" 2>&1 &
spid=$!
await_line "$tmp/served.out" "ts.net"
grep -qxF "https://stub.tail0.ts.net:$port/" "$tmp/served.out" \
  && ok "--serve prints the tailnet URL on its own line" \
  || no "--serve prints the tailnet URL on its own line" "$(cat "$tmp/served.out")"
grep -qxF "serve --bg --https=$port http://127.0.0.1:$port" "$TS_STATE/log" \
  && ok "--serve publishes its own port on that https port" \
  || no "--serve publishes its own port on that https port" "$(cat "$TS_STATE/log" 2>&1)"
sleep 2.5
kill -0 "$spid" 2>/dev/null && listening "$port" \
  && ok "a serve job outlives JOB_RUN_TIMEOUT" \
  || no "a serve job outlives JOB_RUN_TIMEOUT" "$("$job_run" --status served)"
[[ "$("$job_run" --status served)" == "alive served "*" url=https://stub.tail0.ts.net:$port/" ]] \
  && ok "--status of a live serve job names its URL" \
  || no "--status of a live serve job names its URL" "$("$job_run" --status served)"

# A second serve on the same port, and a port held by something else, are
# refused before the command starts.
out=$("$job_run" --serve "$port" --name twice -- touch "$tmp/started" 2>&1); rc=$?
[ "$rc" = 1 ] && [[ "$out" == *"port $port is already listening"* ]] && [ ! -e "$tmp/started" ] && [ ! -d "$jobs_dir/twice" ] \
  && ok "a port already listening is refused before the command starts" \
  || no "a port already listening is refused before the command starts" "rc=$rc out=$out"
taken=$(free_port); : > "$TS_STATE/port-$taken"
out=$("$job_run" --serve "$taken" --name published -- touch "$tmp/started" 2>&1); rc=$?
[ "$rc" = 1 ] && [[ "$out" == *"port $taken is already published by tailscale serve"* ]] && [ ! -e "$tmp/started" ] \
  && ok "a port already published by tailscale serve is refused" \
  || no "a port already published by tailscale serve is refused" "rc=$rc out=$out"
rm -f "$TS_STATE/port-$taken"

out=$("$job_run" --serve "$taken" --timeout 5 --name timed -- true 2>&1); rc=$?
[ "$rc" = 1 ] && [[ "$out" == *"--timeout"* ]] \
  && ok "--serve takes no --timeout" || no "--serve takes no --timeout" "rc=$rc out=$out"

# A failed publish leaves the server running, says why, and prints no URL.
for how in fails missing; do
  p=$(free_port)
  if [ "$how" = fails ]; then : > "$TS_STATE/fail"; said="Serve is not enabled on your tailnet."; ts_bin="$stub/tailscale.exe"
  else said="No such file or directory"; ts_bin="$tmp/no-such/tailscale.exe"; fi
  JOB_RUN_TAILSCALE="$ts_bin" "$job_run" --serve "$p" --name "pub-$how" -- $(server "$p") >"$tmp/$how.out" 2>&1 &
  hpid=$!
  await_line "$tmp/$how.out" "$said"
  grep -q "publish failed" "$tmp/$how.out" && grep -qF "$said" "$tmp/$how.out" && ! grep -q 'ts\.net' "$tmp/$how.out" \
    && listening "$p" && kill -0 "$hpid" 2>/dev/null \
    && ok "a tailscale.exe that $how leaves the server running and prints no URL" \
    || no "a tailscale.exe that $how leaves the server running and prints no URL" "$(cat "$tmp/$how.out")"
  pkill -P "$hpid" -f http.server 2>/dev/null; wait "$hpid" 2>/dev/null
  rm -f "$TS_STATE/fail"
done

# A server that exits on its own takes its tailnet entry with it and keeps its rc.
p=$(free_port)
"$job_run" --serve "$p" --name crashes -- python3 -c 'import socket,sys,time; s=socket.socket(); s.bind(("127.0.0.1",int(sys.argv[1]))); s.listen(); time.sleep(2); sys.exit(3)' "$p" >"$tmp/crash.out" 2>&1; rc=$?
[ "$rc" = 3 ] && grep -q ts.net "$tmp/crash.out" && [ ! -e "$TS_STATE/port-$p" ] \
  && [[ "$("$job_run" --status crashes)" == "finished crashes rc=3 cause=exit"* ]] \
  && ok "a server that exits on its own is withdrawn and keeps its rc" \
  || no "a server that exits on its own is withdrawn and keeps its rc" "rc=$rc $(cat "$tmp/crash.out") $(ls "$TS_STATE")"

# --stop withdraws the entry, ends the job and records it stopped, not failed.
out=$("$job_run" --stop served 2>&1); rc=$?
wait "$spid" 2>/dev/null
[ "$rc" = 0 ] && grep -qxF "serve --https=$port off" "$TS_STATE/log" && [ ! -e "$TS_STATE/port-$port" ] \
  && ok "--stop withdraws the port's tailnet entry" \
  || no "--stop withdraws the port's tailnet entry" "rc=$rc out=$out $(cat "$TS_STATE/log")"
grep -qxF "off-while-listening $port" "$TS_STATE/log" \
  && ok "--stop withdraws the entry before it ends the server" \
  || no "--stop withdraws the entry before it ends the server" "$(cat "$TS_STATE/log")"
! listening "$port" && ok "--stop ends the server" || no "--stop ends the server" "$out"
line=$("$job_run" --status served); rc=$?
[ "$rc" = 0 ] && [[ "$line" == "stopped served rc="*" cause=stopped "* ]] \
  && ok "--status reads a stopped serve job as stopped" \
  || no "--status reads a stopped serve job as stopped" "rc=$rc $line"

# A server that ignores TERM, under a shell that does too, is KILLed after the grace.
p=$(free_port)
JOB_RUN_KILL_GRACE=1 "$job_run" --serve "$p" --name stubborn -- sh -c 'trap "" TERM; '"$(server "$p")"'; true' >"$tmp/stubborn.out" 2>&1 &
hpid=$!
await_line "$tmp/stubborn.out" ts.net
JOB_RUN_KILL_GRACE=1 timeout 30 "$job_run" --stop stubborn >/dev/null 2>&1; rc=$?
# Bounded: a server nothing KILLs would otherwise hang the suite, not fail it.
timeout 10 tail --pid="$hpid" -f /dev/null
[ "$rc" = 0 ] && ! listening "$p" && [[ "$("$job_run" --status stubborn)" == stopped* ]] \
  && ok "--stop KILLs a server that ignores TERM" \
  || no "--stop KILLs a server that ignores TERM" "rc=$rc $("$job_run" --status stubborn)"

# A SIGKILLed wrapper leaves its entry published; --stop still withdraws it,
# and until it has, the name is not reused.
p=$(free_port)
"$job_run" --serve "$p" --name orphaned -- sh -c 'echo started; sleep 4' >/dev/null 2>&1 &
hpid=$!
await_started orphaned
kill -9 "$hpid"; wait "$hpid" 2>/dev/null
: > "$jobs_dir/orphaned/published"; : > "$TS_STATE/port-$p"
out=$("$job_run" --name orphaned -- true 2>&1); rc=$?
[ "$rc" = 1 ] && [[ "$out" == *"--stop orphaned"* ]] \
  && ok "a name with an entry still published is not reused" \
  || no "a name with an entry still published is not reused" "rc=$rc out=$out"
out=$("$job_run" --stop orphaned 2>&1); rc=$?
[ "$rc" = 0 ] && [ ! -e "$TS_STATE/port-$p" ] && [ ! -e "$jobs_dir/orphaned/published" ] \
  && ok "--stop withdraws the entry of a killed serve job" \
  || no "--stop withdraws the entry of a killed serve job" "rc=$rc out=$out"

# A --stop that arrives while `serve` is still running leaves no entry behind.
p=$(free_port); : > "$TS_STATE/slow"; rm -f "$TS_STATE/publishing"
rm -f "$TS_STATE/serve-returned"
"$job_run" --serve "$p" --name midway -- $(server "$p") >"$tmp/midway.out" 2>&1 &
hpid=$!
await_line "$TS_STATE/publishing" publishing
timeout 30 "$job_run" --stop midway >/dev/null 2>&1; rc=$?
# --stop returns only once the publish in flight has finished.
done_in_time=$([ -e "$TS_STATE/serve-returned" ] && echo yes || echo no)
wait "$hpid" 2>/dev/null; rm -f "$TS_STATE/slow"
[ "$rc" = 0 ] && [ "$done_in_time" = yes ] && [ ! -e "$TS_STATE/port-$p" ] && ! grep -q ts.net "$tmp/midway.out" \
  && ok "a --stop during a publish leaves no entry and prints no URL" \
  || no "a --stop during a publish leaves no entry and prints no URL" "rc=$rc $(cat "$tmp/midway.out") $(ls "$TS_STATE")"

out=$("$job_run" --stop hello-none 2>&1); rc=$?
[ "$rc" = 1 ] && [[ "$out" == *"no run"* ]] && ok "--stop of an unknown name is refused" || no "--stop of an unknown name is refused" "rc=$rc out=$out"
"$job_run" --name plain -- true >/dev/null 2>&1
out=$("$job_run" --stop plain 2>&1); rc=$?
[ "$rc" = 1 ] && [[ "$out" == *"not a serve job"* ]] && ok "--stop of an ordinary job is refused" || no "--stop of an ordinary job is refused" "rc=$rc out=$out"

# Values and combinations --serve and --stop refuse, before anything runs.
refuse "--serve needs a port" --serve ""
for bad in abc 0 0808 70000; do refuse "port number" --serve "$bad" --name badport -- true; done
refuse "--group" --serve 8 --group g --name grouped -- true
refuse "--stop needs a value" --stop ""
for extra in "--timeout 5" "--group g" "--memory 1G" "--stdin" "--check" "--name x" "--status x"; do
  refuse "takes a name and nothing else" --stop served $extra
done

# A serve job holds its port from the start, before anything listens on it.
p=$(free_port)
"$job_run" --serve "$p" --name slow-bind -- sh -c 'echo started; sleep 5' >/dev/null 2>&1 &
hpid=$!
await_started slow-bind
out=$("$job_run" --serve "$p" --name second -- true 2>&1); rc=$?
[ "$rc" = 1 ] && [[ "$out" == *"live serve job 'slow-bind'"* ]] \
  && ok "a port another live serve job holds is refused" \
  || no "a port another live serve job holds is refused" "rc=$rc out=$out"
"$job_run" --stop slow-bind >/dev/null 2>&1; wait "$hpid" 2>/dev/null

# A server 127.0.0.1 cannot reach is never published, and that is said.
p=$(free_port)
"$job_run" --serve "$p" --name six -- python3 -u -m http.server "$p" --bind ::1 >"$tmp/six.out" 2>&1 &
hpid=$!
await_line "$tmp/six.out" "not published"
grep -qF "port $p is listening on [::1]:$p, not on 127.0.0.1; not published" "$tmp/six.out" && ! grep -q ts.net "$tmp/six.out" \
  && ok "a server only on ::1 is reported as not published" \
  || no "a server only on ::1 is reported as not published" "$(cat "$tmp/six.out")"
"$job_run" --stop six >/dev/null 2>&1; wait "$hpid" 2>/dev/null

# An entry whose URL never came back is withdrawn, not forgotten; one whose
# state cannot be read stays on record.
p=$(free_port); : > "$TS_STATE/no-url"
"$job_run" --serve "$p" --name no-url -- $(server "$p") >"$tmp/nourl.out" 2>&1 &
hpid=$!
await_line "$tmp/nourl.out" "publish failed"
grep -qF "publish failed" "$tmp/nourl.out" && [ ! -e "$TS_STATE/port-$p" ] && [ ! -e "$jobs_dir/no-url/published" ] \
  && ok "a publish that names no URL leaves no entry behind" \
  || no "a publish that names no URL leaves no entry behind" "$(cat "$tmp/nourl.out") $(ls "$TS_STATE")"
"$job_run" --stop no-url >/dev/null 2>&1; wait "$hpid" 2>/dev/null; rm -f "$TS_STATE/no-url"

# A pid recycled after a SIGKILL belongs to someone else: --stop leaves it be.
"$job_run" --serve "$(free_port)" --name recycled -- true >/dev/null 2>&1
rm -f "$jobs_dir/recycled/exit"
sleep 20 & other=$!
echo "$other" > "$jobs_dir/recycled/pid"
"$job_run" --stop recycled >/dev/null 2>&1
kill -0 "$other" 2>/dev/null \
  && ok "--stop signals only its own wrapper" || no "--stop signals only its own wrapper"
kill "$other" 2>/dev/null; wait "$other" 2>/dev/null

# An ss that cannot answer is said, never read as "not listening".
mkdir -p "$tmp/noss"; printf '#!/bin/sh\necho "ss broke" >&2\nexit 1\n' > "$tmp/noss/ss"; chmod +x "$tmp/noss/ss"
out=$(PATH="$tmp/noss:$PATH" "$job_run" --serve "$(free_port)" --name blind -- true 2>&1); rc=$?
[ "$rc" = 1 ] && [[ "$out" == *"cannot ask ss"* ]] \
  && ok "a serve launch with no answer from ss is refused" || no "a serve launch with no answer from ss is refused" "rc=$rc out=$out"
printf '#!/bin/sh\n[ -e "%s" ] && { echo "ss broke" >&2; exit 1; }\n: > "%s"\n' "$tmp/ss-once" "$tmp/ss-once" > "$tmp/noss/ss"
out=$(PATH="$tmp/noss:$PATH" "$job_run" --serve "$(free_port)" --name blind-later -- sleep 1 2>&1)
[[ "$out" == *"cannot ask ss"*"not published"* ]] \
  && ok "a publish with no answer from ss is reported" || no "a publish with no answer from ss is reported" "$out"

[ "$fails" = 0 ] && echo "ALL PASS"
exit "$fails"
